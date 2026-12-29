"""Offline checks for owner-facing /模型 /思考 /权限 QQ command formatting."""
import asyncio
import os as _os
from pathlib import Path
import sys
import tempfile as _tempfile

_os.environ.setdefault("DSH_QQBOT_STATE_DIR", _tempfile.mkdtemp(prefix="qqbot-mp-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from main import (  # noqa: E402
    BRIDGE_NATIVE_HEADS, DSHBot, MODEL_COMMANDS, PERMISSION_COMMANDS, REASONING_COMMANDS,
)

CONV = "c2c:MP-COMMAND-TEST"


class StubBridge:
    def __init__(self):
        self.calls = []
        self.model_result = {}
        self.reasoning_result = {}
        self.permission_result = {}

    async def model(self, conv_key, query=""):
        self.calls.append(("model", conv_key, query))
        return self.model_result

    async def reasoning(self, conv_key, query=""):
        self.calls.append(("reasoning", conv_key, query))
        return self.reasoning_result

    async def permission(self, conv_key, preset=None):
        self.calls.append(("permission", conv_key, preset))
        return self.permission_result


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

    native = {"/模型", "/思考", "/reasoning", "/权限", "/permission", "/perm", "/pr"}
    check("new command families have slash/Chinese aliases and are native bridge heads",
          native <= MODEL_COMMANDS | REASONING_COMMANDS | PERMISSION_COMMANDS and native <= BRIDGE_NATIVE_HEADS)
    check("bare native words dispatch too", {"模型", "思考", "权限"} <= MODEL_COMMANDS | REASONING_COMMANDS | PERMISSION_COMMANDS)

    bot = make_bot()
    bot.bridge.model_result = {
        "ok": True, "kind": "list", "override": False,
        "current": {"provider": "deepseek-account", "model": "deepseek-flash", "reasoningEffort": "high"},
        "auto": {"provider": "deepseek-account", "model": "deepseek-pro", "reasoningEffort": "high"},
        "default": {"provider": "deepseek-account", "model": "deepseek-flash"},
        "groups": [
            {"id": "deepseek-account", "name": "DeepSeek", "models": [
                {"index": 1, "provider": "deepseek-account", "id": "deepseek-flash", "name": "DeepSeek Flash"},
                {"index": 2, "provider": "deepseek-account", "id": "deepseek-pro", "name": "DeepSeek Pro"},
            ]},
            {"id": "other", "name": "Other", "models": [
                {"index": 3, "provider": "other", "id": "plain", "name": "Plain Model"},
            ]},
        ],
    }
    reply = await run_command(bot, "/模型")
    check("bare /模型 lists live catalog, current effort and auto route",
          bot.bridge.calls == [("model", CONV, "")]
          and "**当前模型**" in reply and "deepseek-account/deepseek-flash" in reply
          and "思考 high" in reply and "来源：DSH 当前会话状态" in reply
          and "通道路由" in reply and "deepseek-pro" in reply
          and "1. 【DeepSeek】DeepSeek Flash" in reply and "2. 【DeepSeek】DeepSeek Pro" in reply
          and "3. 【Other】Plain Model" in reply and "← 当前" in reply and "/模型 自动" in reply)

    bot = make_bot()
    bot.bridge.model_result = {
        "ok": True, "kind": "switched",
        "current": {"provider": "deepseek-account", "model": "deepseek-flash", "reasoningEffort": "low"},
        "model": {"provider": "deepseek-account", "id": "deepseek-flash", "name": "DeepSeek Flash"},
    }
    reply = await run_command(bot, "/模型 deepseek-flash")
    check("/模型 target switches and reports default thinking level",
          bot.bridge.calls == [("model", CONV, "deepseek-flash")]
          and "已切换模型：**DeepSeek Flash**" in reply and "思考档位：low" in reply and "只影响当前会话" in reply)

    bot = make_bot()
    bot.bridge.model_result = {
        "ok": True, "kind": "reset", "auto": {"provider": "deepseek-account", "model": "deepseek-pro"},
        "current": {"provider": "deepseek-account", "model": "deepseek-pro", "reasoningEffort": "high"},
    }
    reply = await run_command(bot, "/model 自动")
    check("/model 自动 reports channel route restored",
          bot.bridge.calls == [("model", CONV, "自动")] and "恢复自动路由" in reply and "通道/配置路由" in reply)

    bot = make_bot()
    bot.bridge.model_result = {
        "ok": False, "error": "找到多个模型，请用编号或完整 id",
        "candidates": [
            {"provider": "deepseek-account", "id": "deepseek-flash", "name": "DeepSeek Flash"},
            {"provider": "deepseek-account", "id": "deepseek-pro", "name": "DeepSeek Pro"},
        ],
    }
    reply = await run_command(bot, "/模型 DeepSeek")
    check("ambiguous model reply includes candidates, not a guess",
          "找到多个模型" in reply and "1. DeepSeek Flash" in reply and "2. DeepSeek Pro" in reply)

    bot = make_bot()
    bot.bridge.reasoning_result = {
        "ok": True, "kind": "list",
        "current": {"provider": "deepseek-account", "model": "deepseek-flash", "reasoningEffort": "low"},
        "defaultEffort": "low",
        "model": {"provider": "deepseek-account", "id": "deepseek-flash", "name": "DeepSeek Flash"},
        "efforts": [{"id": "low", "name": "低"}, {"id": "medium", "name": "中"}, {"id": "high", "name": "高"}],
    }
    reply = await run_command(bot, "/思考")
    check("bare /思考 lists only advertised efforts with current and default markers",
          bot.bridge.calls == [("reasoning", CONV, "")]
          and "1. **低** `low`　← 当前 · 默认" in reply and "2. **中** `medium`" in reply
          and "3. **高** `high`" in reply and "模型：DeepSeek Flash" in reply)

    bot = make_bot()
    bot.bridge.reasoning_result = {
        "ok": True, "kind": "switched", "effortName": "高", "effortId": "high",
        "current": {"provider": "deepseek-account", "model": "deepseek-flash", "reasoningEffort": "high"},
        "model": {"provider": "deepseek-account", "id": "deepseek-flash", "name": "DeepSeek Flash"},
    }
    reply = await run_command(bot, "/思考 高")
    check("/思考 高 switches and reports effective level",
          bot.bridge.calls == [("reasoning", CONV, "高")] and "已切换思考档位：**高**" in reply and "只影响当前会话" in reply)

    bot = make_bot()
    bot.bridge.reasoning_result = {"ok": False, "error": "该模型没有“超高”这个思考档位", "model": {"name": "Plain Model"}, "efforts": []}
    reply = await run_command(bot, "/思考 超高")
    check("unsupported effort error is reported and nothing claims success", "思考档位操作失败" in reply and "没有“超高”" in reply and "已切换" not in reply)

    bot = make_bot()
    bot.bridge.permission_result = {
        "ok": True, "current": "workspace-write", "defaultPreset": "workspace-write",
        "names": ["read-only", "workspace-write", "danger-full-access"],
    }
    reply = await run_command(bot, "/权限")
    check("bare /权限 shows real presets in Chinese with current/default markers",
          bot.bridge.calls == [("permission", CONV, None)]
          and "**工作区可写**" in reply and "1. **只读** `read-only`" in reply
          and "2. **工作区可写** `workspace-write`　← 当前 · 默认" in reply
          and "3. **完全访问** `danger-full-access`" in reply and "/pr" in reply)

    bot = make_bot()
    bot.bridge.permission_result = {"ok": True, "switched": "read-only", "current": "read-only"}
    reply = await run_command(bot, "/pr 只读")
    check("/pr alias reports the effective permission",
          bot.bridge.calls == [("permission", CONV, "只读")] and "已切换权限：**只读**" in reply and "`read-only`" in reply)

    bot = make_bot()
    bot.bridge.permission_result = {"ok": False, "error": "未知权限预设", "names": ["read-only", "workspace-write"]}
    reply = await run_command(bot, "/权限 不存在")
    check("unknown permission lists actual presets", "权限操作失败" in reply and "只读（read-only）" in reply)

    bot = make_bot()
    for command in ("/模型", "/思考", "/权限", "/pr 只读"):
        await run_command(bot, command, is_owner=False)
    check("non-owner cannot query or switch model/effort/permission",
          bot.bridge.calls == [] and len(bot.sent) == 4 and all("只有主人" in text for _, text in bot.sent))

    print("ALL PASS" if not failures else f"{len(failures)} FAILED")
    return 0 if not failures else 1


sys.exit(asyncio.run(main()))
