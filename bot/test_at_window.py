"""@-anchored small context window for group chats."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from main import AtWindow, Chatter, IMG_TOKEN, _history_line, _number_image_lines  # noqa: E402
from test_image_history import CONV, check, make_bot  # noqa: E402


def img(data: str) -> dict:
    return {"mediaType": "image/png", "data": data}


async def main() -> int:
    failures = 0

    # No adjacent chatter: preserve the raw inbound shape, don't add an envelope.
    bot = make_bot(at_context_before=2, at_context_after=2)
    bare_window = AtWindow(
        conv_key=CONV, anchor_sender="群友A", anchor_is_owner=True,
        anchor_line=_history_line("19:00", "群友A", "帮我看", [""]),
        anchor_text="帮我看", anchor_images=[img("A")],
    )
    text, images = bot._render_at_window(bare_window)
    failures += check(
        "没有相邻聊天时 @ 消息保持原文和原图片",
        text == "帮我看" and [x["data"] for x in images] == ["A"],
        repr(text),
    )

    # Immediate pre/post context is numbered in reading order and capped at four images.
    before = [
        _history_line("19:00", "群友甲", "前面在聊", []),
        _history_line("19:00", "群友乙", "", ["主人"]),
    ]
    after = [_history_line("19:01", "群友丙", "我补充一句", ["", "", ""])]
    window = AtWindow(
        conv_key=CONV, anchor_sender="群友A", anchor_is_owner=True,
        anchor_line=_history_line("19:01", "群友A", "帮我看 @前半句", [""]),
        anchor_text="帮我看", anchor_images=[img("A")],
        before_lines=before, before_images=[[], [img("B")]],
        after_lines=after, after_images=[[img("C"), img("D"), img("E")]],
    )
    text, images = bot._render_at_window(window)
    failures += check(
        "渲染 @ 前、@ 消息、@ 后并保留角色标签与顺序",
        all(label in text for label in ("【@之前】", "【@你的消息】", "【@之后】"))
        and text.index("前面在聊") < text.index("帮我看") < text.index("我补充一句"),
        text,
    )
    failures += check(
        "跨 @ 前后整体编号并最多携带四张图",
        "[图片1（主人发）]" in text and "[图片2]" in text and "[图片3]" in text
        and "[图片4]" in text and "[图片5]" not in text
        and [x["data"] for x in images] == ["B", "A", "C", "D"],
        f"{text} | {[x['data'] for x in images]}",
    )
    rendered = _number_image_lines([*before, window.anchor_line, *after])
    failures += check("@ 上下文渲染不残留内部图片占位符", IMG_TOKEN not in text and len(rendered) == 4, text[:120])

    # Chatter older than the configured pre-window is dropped, and the buffer is consumed.
    bot = make_bot(at_context_before=2, at_context_after=2)
    old = Chatter(lines=["L1", "L2", "L3"], images=[[img("1")], [], [img("3")]])
    bot.chatter[CONV] = old
    lines, groups = bot._take_at_before(CONV)
    failures += check(
        "只取紧邻 @ 之前最近两条，旧闲聊不进入上下文",
        lines == ["L2", "L3"] and groups == [[], [img("3")]] and CONV not in bot.chatter,
        str((lines, groups)),
    )

    # After-window: only immediate ordinary messages are captured; second one flushes once.
    bot = make_bot(at_context_before=2, at_context_after=2)
    submitted = []

    async def fake_submit(conv_key, text, sender, is_owner, images, *, chat=False):
        submitted.append({"conv_key": conv_key, "text": text, "sender": sender, "images": images, "chat": chat})

    bot._submit = fake_submit
    window = AtWindow(
        conv_key=CONV, anchor_sender="群友A", anchor_is_owner=True,
        anchor_line=_history_line("19:00", "群友A", "这个如何", [""]),
        anchor_text="这个如何", anchor_images=[img("A")],
        before_lines=[_history_line("18:59", "群友甲", "前情", [])], before_images=[[]],
    )
    bot._at_windows[CONV] = window
    first = await bot._capture_at_followup(window, None, "M2", "补充两句")
    failures += check(
        "窗口期内第一条后续普通消息只暂存不立即提交",
        first and len(window.after_lines) == 1 and "补充两句" in window.after_lines[0] and not submitted,
        str(window.after_lines),
    )
    second = await bot._capture_at_followup(window, None, "M3", "还有一点")
    failures += check(
        "攒满后续两条才提交一次，并携带前后文与锚点正文",
        second and len(submitted) == 1 and CONV not in bot._at_windows
        and "前情" in submitted[0]["text"] and "这个如何" in submitted[0]["text"]
        and "补充两句" in submitted[0]["text"] and "还有一点" in submitted[0]["text"]
        and [x["data"] for x in submitted[0]["images"]] == ["A"],
        str(submitted)[:240],
    )
    third = await bot._capture_at_followup(window, None, "M4", "迟到的第三条")
    failures += check("窗口关闭后的普通消息不再被吞进旧 @ 窗口", not third and len(submitted) == 1, str(third))

    # A bare @ waits for the follow-up; with no follow-up it gets the reminder instead of an empty turn.
    bot = make_bot(at_context_before=2, at_context_after=1)
    sent = []

    async def fake_send(conv_key, text):
        sent.append(text)

    bot.send_text = fake_send
    empty_window = AtWindow(
        conv_key=CONV, anchor_sender="群友A", anchor_is_owner=True,
        anchor_line=_history_line("19:00", "群友A", "（@了你，没有补充文字）", []),
        anchor_text="", anchor_has_content=False,
    )
    bot._at_windows[CONV] = empty_window
    await bot._finish_at_window(CONV, empty_window)
    failures += check("只有 @ 且超时无后续时仍回原提醒", len(sent) == 1 and "@我并说出" in sent[0], str(sent))

    bot = make_bot(at_context_before=0, at_context_after=1)
    submitted.clear()
    bot._submit = fake_submit
    empty_window = AtWindow(
        conv_key=CONV, anchor_sender="群友A", anchor_is_owner=True,
        anchor_line=_history_line("19:00", "群友A", "（@了你，没有补充文字）", []),
        anchor_text="", anchor_has_content=False,
    )
    bot._at_windows[CONV] = empty_window
    await bot._capture_at_followup(empty_window, None, "M2", "想问这个文件")
    failures += check(
        "只有 @ 后紧跟正文时带占位说明与正文一起提交",
        len(submitted) == 1 and "（@了你，没有补充文字）" in submitted[0]["text"]
        and "想问这个文件" in submitted[0]["text"],
        str(submitted)[:200],
    )

    print("ALL PASS" if failures == 0 else f"{failures} FAILED")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
