"""Offline checks for QQ Markdown, pagination and inbound voice/video/file attachments."""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_in  # noqa: E402
import main  # noqa: E402


def ok(value, message):
    if not value:
        raise AssertionError(message)


def test_markdown_and_paging():
    text = main.format_qq_markdown("#标题\n##二级 ✂测试\x00\ud800")
    ok(text.startswith("# 标题\n## 二级 ✂测试") and "\x00" not in text and "\ufffd" in text, "markdown normalization")
    fake = main.DSHBot.__new__(main.DSHBot)
    page1 = main.DSHBot._paged_text(fake, "c1", "**列表**", [f"{i}. row" for i in range(1, 24)])
    ok("第 1/3 页" in page1 and "1. row" in page1 and "11. row" not in page1 and "/下一页" in page1, "pagination first page")
    page2 = main.DSHBot._flip_page(fake, "c1", 1)
    ok("第 2/3 页" in page2 and "11. row" in page2 and "20. row" in page2, "pagination next preserves numbering")
    last = main.DSHBot._flip_page(fake, "c1", 1)
    ok("第 3/3 页" in last and "21. row" in last, "pagination last partial page")
    again = main.DSHBot._flip_page(fake, "c1", 1)
    ok("已经是最后一页" in again, "pagination boundary is non-destructive")


def test_classification_and_ssrf():
    ok(media_in.classify_attachment({"content_type": "image/png"}) == "image", "image classification")
    ok(media_in.classify_attachment({"content_type": "voice"}) == "voice", "voice classification")
    ok(media_in.classify_attachment({"content_type": "video/mp4"}) == "video", "video classification")
    ok(media_in.classify_attachment({"content_type": "file"}) == "file", "file classification")
    ok(media_in.classify_attachment({}) == "image", "legacy missing content_type stays image")
    for bad in ("http://127.0.0.1/a", "http://10.0.0.1/a", "http://192.168.1.4/a", "http://169.254.169.254/latest", "file:///C:/Windows/win.ini", "http://[::1]/a"):
        ok(not media_in.validate_url_syntax(bad)[0], f"must reject {bad}")
    ok(media_in.validate_url_syntax("https://multimedia.nt.qq.com.cn/download?appid=1")[0], "public HTTPS allowed")
    plans = media_in.prepare_notes([
        {"content_type": "image/png", "url": "https://x/img"},
        {"content_type": "voice", "url": "https://x/a.amr", "voice_wav_url": "https://x/a.wav", "filename": "../../evil.wav"},
        {"content_type": "file", "url": "https://x/get?fileid=1", "filename": "..\\..\\a<b>:c?.pdf"},
    ])
    ok(len(plans) == 2 and plans[0][0] == "voice" and plans[0][1] == "https://x/a.wav", "voice prefers wav rendition")
    ok("/" not in plans[1][2] and "\\" not in plans[1][2] and ":".join(plans[1][2].split(":")[:2]) != "C:" and "<" not in plans[1][2], "filename sanitization")


async def test_download_and_integration():
    payloads = {"/voice.wav": b"RIFFfake-wave-data", "/movie.mp4": b"\x00\x00\x00\x18ftypmp42", "/report.pdf": b"%PDF-1.7 fake report"}
    app = web.Application()

    async def serve(request):
        name = request.path
        if name == "/big":
            return web.Response(body=b"x" * 4096, content_type="application/octet-stream")
        if name == "/redirect":
            raise web.HTTPFound("/voice.wav")
        body = payloads.get(name, b"missing")
        ctype = {"voice.wav": "audio/wav", "movie.mp4": "video/mp4", "report.pdf": "application/pdf"}.get(name.lstrip("/"), "application/octet-stream")
        return web.Response(body=body, content_type=ctype)

    app.router.add_get("/{tail:.*}", serve)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        with tempfile.TemporaryDirectory(prefix="qqbot-media-test-") as tmp:
            for kind, path, declared in (("voice", "voice.wav", "voice"), ("video", "movie.mp4", "video/mp4"), ("file", "report.pdf", "file")):
                note = await media_in.download_attachment(f"http://127.0.0.1:{port}/{path}", kind=kind, filename=path, declared_type=declared, max_bytes=10000, dest_dir=tmp, allow_loopback=True)
                ok(Path(note["path"]).is_file() and note["size"] == len(payloads["/" + path]), f"{kind} saved body")
                ok(Path(note["path"]).read_bytes() == payloads["/" + path], f"{kind} bytes match")
                ok("\\" in note["path"] or "/" in note["path"], "absolute local path")
            redirected = await media_in.download_attachment(f"http://127.0.0.1:{port}/redirect", kind="voice", filename="r.wav", declared_type="voice", max_bytes=10000, dest_dir=tmp, allow_loopback=True)
            ok(Path(redirected["path"]).read_bytes() == payloads["/voice.wav"], "redirect revalidated and followed")
            try:
                await media_in.download_attachment(f"http://127.0.0.1:{port}/big", kind="file", filename="big.bin", declared_type="file", max_bytes=1024, dest_dir=tmp, allow_loopback=True)
                raise AssertionError("oversized download must fail")
            except ValueError as error:
                ok("太大" in str(error) or "上限" in str(error), "oversized error mentions limit")
            # Production default rejects loopback/private destinations before any HTTP request.
            try:
                await media_in.download_attachment(f"http://127.0.0.1:{port}/report.pdf", kind="file", filename="r.pdf", declared_type="file", max_bytes=10000, dest_dir=tmp)
                raise AssertionError("loopback must be blocked in production mode")
            except ValueError as error:
                ok("内网" in str(error) or "本机" in str(error), "loopback blocked in production mode")
            fake = SimpleNamespace(rt_float=lambda key, default: default, _bump=lambda *args: None)
            called = []

            async def fake_download(url, **kwargs):
                called.append((url, kwargs))
                target = Path(tmp) / "已下载.wav"
                target.write_bytes(b"wave")
                return {"kind": kwargs["kind"], "path": str(target), "name": kwargs["filename"], "content_type": "audio/wav", "size": 4}

            attachments = [
                {"content_type": "image/png", "url": "https://cdn/image"},
                {"content_type": "voice", "url": "https://cdn/v.amr", "voice_wav_url": "https://cdn/v.wav", "filename": "语音.amr", "asr_refer_text": "帮我看看工作区"},
            ]
            with patch.object(main, "download_attachment", new=fake_download):
                context = await main.DSHBot._collect_media_notes(fake, attachments)
            ok(len(called) == 1 and called[0][0] == "https://cdn/v.wav", "main skips images and prefers wav voice")
            ok("【对方发来语音】" in context and "本地路径：" in context and "语音转写：帮我看看工作区" in context and str(Path(tmp) / "已下载.wav") in context, "voice context carries local path and transcription")
    finally:
        await runner.cleanup()


async def test_pool_and_usage_paging():
    fake = main.DSHBot.__new__(main.DSHBot)
    now = time.time()
    fake.pool = {}
    for number in range(23):
        item = SimpleNamespace(
            message_id=f"m{number}", conv_key="c1", kind="c2c", openid="u",
            author="A", text=f"消息{number + 1}", outbound=False, idx="", at=now,
        )
        fake.pool[item.message_id] = item
    fake._pool_ttl = lambda: 600
    first = fake._pool_text("c1")
    ok("第 1/3 页" in first and "1. [" in first and "11. [" not in first, "message pool first page has ten rows")
    second = fake._flip_page("c1", 1)
    ok("第 2/3 页" in second and "11. [" in second and "21. [" not in second, "message pool keeps original recall numbers on later pages")

    sessions = [
        {
            "sessionId": f"session-{number}", "title": f"S{number}", "messages": 1,
            "totalTokens": 1000 - number, "inputTokens": 0, "cacheReadTokens": 0, "outputTokens": 0,
        }
        for number in range(23)
    ]
    fake._session_usage = AsyncMock(return_value={"ok": True, "sessions": sessions})
    first = await fake.usage_all_text("c1", {"bound": []})
    ok("第 1/3 页" in first and " S0 |" in first and " S10 |" not in first and "共 23 个会话" in first, "usage list starts with first ten sessions")
    second = fake._flip_page("c1", 1)
    ok("第 2/3 页" in second and " S10 |" in second and " S20 |" not in second, "usage list continues rather than truncating at ten")
    last = fake._flip_page("c1", 1)
    ok("第 3/3 页" in last and " S20 |" in last and " S22 |" in last, "usage list exposes the final partial page")


def main_test():
    test_markdown_and_paging()
    test_classification_and_ssrf()
    asyncio.run(test_download_and_integration())
    asyncio.run(test_pool_and_usage_paging())
    print("ALL PASS (markdown, pagination incl. pool/usage, SSRF, media inbound)")


if __name__ == "__main__":
    main_test()
