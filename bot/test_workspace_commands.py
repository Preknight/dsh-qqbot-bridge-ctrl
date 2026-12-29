"""Offline checks for the DSH 0.3 workspace/session command layer."""
import asyncio
import atexit
import os as _os
from pathlib import Path
import shutil as _shutil
import sys
import tempfile as _tempfile

_TEST_STATE_DIR = _tempfile.mkdtemp(prefix="qqbot-ws-test-")
atexit.register(_shutil.rmtree, _TEST_STATE_DIR, ignore_errors=True)
_os.environ.setdefault(
    "DSH_QQBOT_STATE_DIR",
    _TEST_STATE_DIR,
)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from main import BRIDGE_NATIVE_HEADS, DSHBot, GROUP_COMMANDS, WORKSPACE_COMMANDS  # noqa: E402

CONV = "c2c:WS-COMMAND-TEST"
ALPHA = {
    "index": 1, "id": "ws-a", "title": "工作区甲", "path": "C:/work/alpha",
    "sessionCount": 3, "current": True,
}
BETA = {
    "index": 2, "id": "ws-b", "title": "工作区乙", "path": "C:/work/beta",
    "sessionCount": 1, "current": False,
}


class StubBridge:
    def __init__(self):
        self.calls = []
        self.switch_workspace_result = {
            "ok": True, "already": False, "pending": True, "sessionId": "",
            "workspace": {"id": "ws-b", "title": "工作区乙", "path": "C:/work/beta"},
            "previous": "s-alpha-old",
        }

    async def workspaces(self, conv_key):
        self.calls.append(("workspaces", conv_key))
        return {"ok": True, "current": {"id": "ws-a"}, "workspaces": [ALPHA, BETA]}

    async def workspace_sessions(self, conv_key):
        self.calls.append(("workspace_sessions", conv_key))
        return {
            "ok": True,
            "workspace": {"id": "ws-a", "title": "工作区甲", "path": "C:/work/alpha"},
            "sessions": [
                {"index": 1, "id": "s-a1", "title": "旧任务", "updatedAt": 1766000000000,
                 "running": False, "current": False},
                {"index": 2, "id": "s-a2", "title": "当前任务", "updatedAt": 1766000100000,
                 "running": True, "current": True},
            ],
        }

    async def switch_workspace(self, conv_key, target):
        self.calls.append(("switch_workspace", conv_key, target))
        return self.switch_workspace_result

    async def switch_session(self, conv_key, session_id="", *, target=""):
        self.calls.append(("switch_session", conv_key, session_id, target))
        if session_id == "" and target == "":
            return {"ok": True, "sessionId": "s-alpha-old",
                    "workspace": {"title": "工作区甲"}}
        return {"ok": True, "sessionId": "s-a2", "workspace": {"title": "工作区甲"}}


def make_bot():
    bot = DSHBot.__new__(DSHBot)
    bot.bridge = StubBridge()
    bot.sent = []

    async def send_text(conv_key, text, **kwargs):
        bot.sent.append((conv_key, text))

    bot.send_text = send_text
    return bot


async def run_command(bot, text, *, is_owner=True):
    handled = await bot.handle_extra_command(CONV, text, text.lower(), is_owner=is_owner)
    assert handled is True
    return bot.sent[-1][1]


async def main():
    failures = []

    def check(name, ok, detail=""):
        print(("ok   " if ok else "FAIL ") + name + (f" {detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    check("native heads include workspace aliases and not the legacy group alias",
          {"/切换", "/工作区", "/workspace", "/ws"} <= WORKSPACE_COMMANDS
          and {"/切换", "/工作区", "/workspace", "/ws"} <= BRIDGE_NATIVE_HEADS
          and "/分组" not in WORKSPACE_COMMANDS
          and GROUP_COMMANDS == {"/分组"} and "/分组" in BRIDGE_NATIVE_HEADS)

    bot = make_bot()
    reply = await run_command(bot, "/切换")
    check("bare /切换 lists real workspaces without creating a session",
          bot.bridge.calls == [("workspaces", CONV)]
          and "DSH 工作区" in reply and "1. **工作区甲**" in reply and "← 当前" in reply
          and "2. **工作区乙**" in reply and "C:/work/beta" in reply)

    bot = make_bot()
    reply = await run_command(bot, "/切换 2")
    check("/切换 <n> forwards target and reports a lazy selection with return path",
          bot.bridge.calls == [("switch_workspace", CONV, "2")]
          and "已选择工作区 **工作区乙**" in reply and "没有提前新建会话" in reply
          and "s-beta-new" not in reply and "/切回" in reply)

    bot = make_bot()
    bot.bridge.switch_workspace_result = {
        "ok": True, "already": True, "pending": True, "sessionId": "",
        "workspace": {"title": "工作区乙", "path": "C:/work/beta"},
    }
    reply = await run_command(bot, "/切换 2")
    check("re-selecting the pending workspace stays lazy",
          "仍选定工作区 **工作区乙**" in reply and "没有提前新建会话" in reply
          and "/切回" not in reply)

    bot = make_bot()
    bot.bridge.switch_workspace_result = {
        "ok": True, "already": True, "sessionId": "s-beta-live",
        "workspace": {"title": "工作区乙", "path": "C:/work/beta"},
    }
    reply = await run_command(bot, "/切换 工作区乙")
    check("choosing the active workspace reuses its session instead of reporting a new one",
          bot.bridge.calls == [("switch_workspace", CONV, "工作区乙")]
          and "已经在工作区 **工作区乙** 了" in reply and "s-beta-live" in reply
          and "不带旧会话上下文" not in reply)
    # Native keyword aliases are dispatched on the lowercase head.
    bot = make_bot()
    reply = await run_command(bot, "/工作区 2")
    check("/工作区 is an alias", bot.bridge.calls == [("switch_workspace", CONV, "2")])

    bot = make_bot()
    bot.bridge.switch_workspace_result = {"ok": False, "error": "没有标题为「不存在」的工作区"}
    reply = await run_command(bot, "/ws 不存在")
    check("failed workspace switch is shown to the user with recovery hint",
          "切换工作区失败" in reply and "没有标题为「不存在」的工作区" in reply and "/切换" in reply)

    bot = make_bot()
    reply = await run_command(bot, "/会话")
    check("bare /会话 lists only the checked workspace",
          bot.bridge.calls == [("workspace_sessions", CONV)]
          and "**工作区甲** 里的会话" in reply and "1. 旧任务" in reply
          and "2. 当前任务　← 当前" in reply and "处理中" in reply
          and "换工作区：`/切换`" in reply)

    bot = make_bot()
    reply = await run_command(bot, "/会话 2")
    check("/会话 <n> switches inside the workspace",
          bot.bridge.calls == [("switch_session", CONV, "", "2")]
          and "已切到会话 `s-a2`" in reply and "工作区：工作区甲" in reply)

    bot = make_bot()
    await run_command(bot, "/切会话 sess-9")
    check("/切会话 <id> remains a direct cross-workspace bypass",
          bot.bridge.calls == [("switch_session", CONV, "", "sess-9")])

    bot = make_bot()
    reply = await run_command(bot, "/切回")
    check("/切回 keeps using the back target and reports restored workspace",
          bot.bridge.calls == [("switch_session", CONV, "", "")]
          and "已切回 `s-alpha-old`" in reply and "工作区：工作区甲" in reply)

    bot = make_bot()
    reply = await run_command(bot, "/切换", is_owner=False)
    check("non-owner cannot list or switch workspaces",
          bot.bridge.calls == [] and "只有主人能用" in reply)

    print("ALL PASS" if not failures else f"{len(failures)} FAILED")
    return 0 if not failures else 1


sys.exit(asyncio.run(main()))
