"""Offline checks for /上次回复 command and visible-reply filtering."""
import asyncio
import atexit
import os as _os
from pathlib import Path
import shutil as _shutil
import sys
import tempfile as _tempfile

_TEST_STATE_DIR = _tempfile.mkdtemp(prefix="qqbot-last-reply-test-")
atexit.register(_shutil.rmtree, _TEST_STATE_DIR, ignore_errors=True)
_os.environ.setdefault("DSH_QQBOT_STATE_DIR", _TEST_STATE_DIR)
sys.path.insert(0, str(Path(__file__).resolve().parent))

from main import (  # noqa: E402
    BRIDGE_NATIVE_HEADS, COMMAND_SPECS, DSHBot, LAST_REPLY_COMMANDS, OWNER_ONLY_COMMANDS,
)

CONV = "c2c:LAST-REPLY-BOT-TEST"


class StubBridge:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def last_reply(self, conv_key):
        self.calls.append(("last_reply", conv_key))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make_bot(result):
    bot = DSHBot.__new__(DSHBot)
    bot.bridge = StubBridge(result)
    bot.sent = []

    async def send_text(conv_key, text, **kwargs):
        bot.sent.append((conv_key, text))

    bot.send_text = send_text
    return bot


async def send_command(bot, text, *, is_owner=True):
    handled = await bot.handle_extra_command(CONV, text, text.lower(), is_owner=is_owner)
    return handled, (bot.sent[-1][1] if bot.sent else "")


async def main():
    failures = []

    def check(name, ok, detail=""):
        print(("ok   " if ok else "FAIL ") + name + (f" {detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    check("registered as an owner-only native bridge command in panels/help",
          "/上次回复" in LAST_REPLY_COMMANDS
          and LAST_REPLY_COMMANDS <= OWNER_ONLY_COMMANDS
          and "/上次回复" in BRIDGE_NATIVE_HEADS
          and any(name == "上次回复" and "/上次回复" in aliases for name, aliases, _desc, _owner in COMMAND_SPECS))

    bot = make_bot({
        "ok": True, "sessionId": "session-1",
        "texts": [
            "[NO_REPLY]",
            "[[join:0]]\n[NO_REPLY]",
            "[[join:3]]\n最新一条 **完整回复**\n第二行",
            "更旧的回复",
        ],
    })
    handled, reply = await send_command(bot, "/上次回复")
    check("canonical command reaches bridge for current chat",
          handled is True and bot.bridge.calls == [("last_reply", CONV)])
    check("skips silent/protocol-only candidates and returns the newest visible reply with formatting",
          reply == "最新一条 **完整回复**\n第二行", repr(reply))

    bot = make_bot({"ok": True, "texts": ["[[join:1]]\n正文中写 [[join:2]] 是字面量"]})
    handled, reply = await send_command(bot, "上次回复")
    check("bare alias works and only the leading protocol marker is stripped",
          handled is True and reply == "正文中写 [[join:2]] 是字面量", repr(reply))

    bot = make_bot({"ok": True, "texts": ["[NO_REPLY]", "[[sticker: 开心]]"]})
    handled, reply = await send_command(bot, "/上次回复")
    check("control-only history reports no visible reply",
          handled is True and reply == "当前会话还没有可显示的助手回复。", repr(reply))

    bot = make_bot({"ok": False, "error": "当前还没有绑定 DSH 会话，先发一条消息。"})
    handled, reply = await send_command(bot, "/上次回复")
    check("bridge error is presented plainly",
          handled is True and reply == "读取上次回复失败：当前还没有绑定 DSH 会话，先发一条消息。", repr(reply))

    bot = make_bot({"ok": True, "texts": ["不应返回"]})
    handled, reply = await send_command(bot, "/上次回复", is_owner=False)
    check("non-owner cannot read the conversation history",
          handled is True and reply == "这条指令只有主人能用。" and bot.bridge.calls == [])

    if failures:
        print("FAILED:", failures)
        raise SystemExit(1)
    print("ALL PASS")


if __name__ == "__main__":
    asyncio.run(main())
