"""Protocol-position rules for markers and inbound slash escaping."""
import atexit
import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

STATE_DIR = tempfile.mkdtemp(prefix="qqbot-protocol-test-")
atexit.register(shutil.rmtree, STATE_DIR, ignore_errors=True)
os.environ.setdefault("DSH_QQBOT_STATE_DIR", STATE_DIR)
sys.path.insert(0, str(Path(__file__).resolve().parent))

import main as M  # noqa: E402
import test_streaming as T  # noqa: E402


failures = 0


def check(condition, label):
    global failures
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        failures += 1


def test_text_rules():
    inline = "说明：整轮只写 [NO_REPLY] 才表示静默。"
    check(not M.is_no_reply_only(inline), "正文提到的 NO_REPLY 不触发静默")
    check(M.clean_marks(inline) == inline, "正文中 NO_REPLY 字面量原样保留")
    check(M.is_no_reply_only("  [NO_REPLY]\n"), "整条只有 NO_REPLY 仍是静默协议")
    check(M.clean_marks(" [NO_REPLY] ") == "", "整条 NO_REPLY 才被清空")

    inline_join = "教程里的 [[join:2]] 只是字面示例，不是接话指令。"
    score, body, malformed = M.extract_protocol_join(inline_join)
    check(score is None and body == inline_join and not malformed, "正文中间的 join 不解析")
    check(M.clean_marks(inline_join) == inline_join, "正文中间的 join 原样保留")
    score, body, malformed = M.extract_protocol_join("  [[join:2]]\n真正要说的正文")
    check(score == 2 and body == "真正要说的正文" and not malformed, "开头协议位置的 join 仍生效")
    check(M.clean_marks("[[join:2]]\n真正要说的正文") == "真正要说的正文", "开头协议 join 会被清理")

    inline_media = r"示例 [[send_file: C:\tmp\demo.txt]] 和 [[sticker: 开心]] 都只是文字"
    check(M.extract_media_directives(inline_media) == ([], []), "正文中的媒体标记不触发发送")
    check(M.clean_marks(inline_media) == inline_media, "正文中的媒体标记原样保留")
    actual = "前面的话\n[[sticker: 开心]] [[send_file: C:\\tmp\\real.txt]]\n后面的字"
    stickers, paths = M.extract_media_directives(actual)
    check(stickers == ["开心"] and paths == [r"C:\tmp\real.txt"], "独立协议行上的媒体标记仍生效")
    check(M.clean_marks(actual) == "前面的话\n后面的字", "独立媒体协议行仍被清理")

    fenced = "```markdown\n[[send_file: C:\\tmp\\demo.txt]]\n[[sticker: 开心]]\n[[join:2]]\n```"
    check(M.extract_media_directives(fenced) == ([], []), "代码块中的媒体标记不执行")
    check(M.clean_marks(fenced) == fenced, "代码块中的协议字面量完整保留")
    mixed = "```text\n[[send_file: C:\\tmp\\same.txt]]\n```\n[[send_file: C:\\tmp\\same.txt]]"
    stickers, paths = M.extract_media_directives(mixed)
    check(paths == [r"C:\tmp\same.txt"] and stickers == [], "代码块内外同路径只执行块外协议行")
    cleaned = M.clean_marks(mixed)
    check(cleaned == "```text\n[[send_file: C:\\tmp\\same.txt]]\n```", "清理协议行不会误删代码块里的同名字面量")


def test_slash_escape():
    body, escaped = M.decode_inbound_slash_escape("\\/状态 帮我看看")
    check(body == "/状态 帮我看看" and escaped, "反斜杠+斜杠解码成字面半角斜杠并标记为已转义")
    body, escaped = M.decode_inbound_slash_escape("//状态")
    check(body == "//状态" and not escaped, "双斜杠不是转义")
    body, escaped = M.decode_inbound_slash_escape("/状态")
    check(body == "/状态" and not escaped, "普通斜杠指令不受影响")
    body, escaped = M.decode_inbound_slash_escape("正文里的 \\/状态")
    check(body == "正文里的 \\/状态" and not escaped, "只解码消息开头的转义组合")
    body, escaped = M.decode_inbound_slash_escape("\\//状态")
    check(body == "//状态" and escaped, "解码后以双斜杠开头也不会再次进入命令路由")


async def test_reply_delivery():
    bot = T.make_bot()
    conv = T.target(bot)
    async def no_decorate(_conv):
        return None
    bot._maybe_decorate = no_decorate
    bot._inflight[conv] = 1
    text = "说明里提到 [NO_REPLY]，也提到 [[join:2]]。\n下一行还有 [[send_file: C:\\tmp\\demo.txt]]。"
    await bot._handle_event({"type": "reply", "convKey": conv, "text": text, "tools": []})
    sent = "\n".join(str(value) for value in bot.api.streams[0].values()) if bot.api.streams else ""
    check(len(bot.api.streams) == 1 and "[NO_REPLY]" in sent and "[[join:2]]" in sent, "含字面控制标记的最终回复完整送达")

    silent_bot = T.make_bot()
    silent_conv = T.target(silent_bot)
    silent_bot._inflight[silent_conv] = 1
    await silent_bot._handle_event({"type": "reply", "convKey": silent_conv, "text": "  [NO_REPLY]\n", "tools": []})
    fallback = str(silent_bot.api.streams[0]) if silent_bot.api.streams else ""
    check(len(silent_bot.api.streams) == 1 and "在的，你说。" in fallback, "整条只有 NO_REPLY 时：私聊仍回防护兜底话术，不静默掉线")


async def main():
    test_text_rules()
    test_slash_escape()
    await test_reply_delivery()
    print("ALL PASS" if failures == 0 else f"{failures} FAILED")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
