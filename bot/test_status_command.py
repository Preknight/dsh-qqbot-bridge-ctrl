"""Offline checks for /status rendered from the Host's live control-target view."""
import asyncio
import atexit
import os as _os
from pathlib import Path
import shutil as _shutil
import sys
import tempfile as _tempfile

_TEST_STATE_DIR = _tempfile.mkdtemp(prefix="qqbot-status-test-")
atexit.register(_shutil.rmtree, _TEST_STATE_DIR, ignore_errors=True)
_os.environ.setdefault("DSH_QQBOT_STATE_DIR", _TEST_STATE_DIR)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import main as _main  # noqa: E402

BOT = _main.DSHBot.__new__(_main.DSHBot)
BOT.config = _main.load_config()
BOT._state = {}
failures = []


def check(value, label):
    if not value:
        failures.append(label)
    print(("ok   " if value else "FAIL ") + label)


class Bridge:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    async def session_status(self, conv_key):
        self.calls.append(conv_key)
        if self.error is not None:
            raise self.error
        return self.result


async def main():
    full = {
        "ok": True, "selected": True, "sessionId": "session-12345678", "title": "修状态页",
        "workspace": {"id": "w1", "title": "default-workspace", "path": "C:\\work\\default"},
        "model": {"provider": "deepseek-account", "model": "deepseek-v4.1-flash"}, "reasoningEffort": "high",
        "permission": "read-only", "live": True, "running": True, "contextTokens": 12500, "contextWindow": 128000,
    }
    BOT.bridge = Bridge(full)
    text = await BOT.status_text("c2c:OWNER")
    expected = "\n".join([
        "【控制目标状态】",
        "控制目标：修状态页 (session-1234…)",
        "工作区：default-workspace (C:\\work\\default)",
        "模型：deepseek-account / deepseek-v4.1-flash",
        "思考强度：high",
        "权限档位：只读 (read-only)",
        "运行状态：运行中",
        "上下文用量：~12.5K / 128K (10%)",
    ])
    check(text == expected, "完整状态按归档版式显示标题、工作区、模型、思考、权限、运行与上下文")
    check(BOT.bridge.calls == ["c2c:OWNER"], "每次 /状态 都实时向桥接读取当前 QQ 会话的控制目标")

    for permission, label in [
        ("workspace-write", "编辑 (workspace-write)"),
        ("danger-full-access", "完全 (danger-full-access)"),
        ("custom-mode", "custom-mode"),
        ("", "未知"),
    ]:
        BOT.bridge = Bridge({**full, "permission": permission, "running": False})
        text = await BOT.status_text("c2c:OWNER")
        check(f"权限档位：{label}" in text and "运行状态：空闲" in text, f"权限 {permission or '空'} 映射为 {label}")

    minimal = {
        "ok": True, "selected": True, "sessionId": "session-abcd9999", "title": "",
        "workspace": None, "model": None, "reasoningEffort": "", "permission": "",
        "live": False, "running": False, "contextTokens": 0,
    }
    BOT.bridge = Bridge(minimal)
    text = await BOT.status_text("c2c:OWNER")
    check("控制目标：session-abcd… (session-abcd…)" in text and "工作区：未分组" in text, "无标题/工作组时降级为短 ID 与未分组")
    check("模型：未知" in text and "思考强度：未设置" in text and "权限档位：未知" in text, "冷会话缺省模型/思考/权限时如实显示未知")
    check("上下文用量：0" in text, "冷会话没有 token 用量时显示 0")

    BOT.bridge = Bridge({
        "ok": True, "selected": False,
        "workspaceScope": {"id": "w2", "title": "my-repo", "path": "D:\\work\\my-repo"},
    })
    text = await BOT.status_text("c2c:OWNER")
    expected = "\n".join([
        "【控制目标状态】",
        "控制目标：未选中（请用 /会话 选择会话）",
        "工作区作用域：my-repo (D:\\work\\my-repo)",
    ])
    check(text == expected, "工作区已选但尚未发消息/选会话时显示待选态与工作区作用域")

    BOT.bridge = Bridge({"ok": True, "selected": False, "workspaceScope": None})
    text = await BOT.status_text("c2c:OWNER")
    check(text == "【控制目标状态】\n控制目标：未选中（请用 /会话 选择会话）", "未选作用域时不虚构当前工作区")

    BOT.bridge = Bridge({"ok": False, "error": "DSH 工作区服务不可用"})
    text = await BOT.status_text("c2c:OWNER")
    check(text == "【控制目标状态】\n读取控制目标状态失败：DSH 工作区服务不可用", "桥接拒绝时返回可读失败信息")
    BOT.bridge = Bridge(error=RuntimeError("bridge offline"))
    text = await BOT.status_text("c2c:OWNER")
    check("bridge offline" in text and "【控制目标状态】" in text, "桥接不可达时不抛异常")

    cases = [
        ({"contextTokens": 950, "contextWindow": 128000}, "~950 / 128K (1%)"),
        ({"contextTokens": 999500, "contextWindow": 1000000}, "~1000K / 1M (100%)"),
        ({"contextTokens": 1500000, "contextWindow": 2000000}, "~1.5M / 2M (75%)"),
        ({"contextTokens": "bad", "contextWindow": None}, "0"),
    ]
    for payload, expected in cases:
        actual = BOT._status_usage(payload)
        check(actual == expected, f"上下文用量格式 {payload} -> {expected} (got {actual})")

    # The command is still listed in /帮助 and dispatched by handle_extra_command.
    check(any(spec[0] == "状态" for spec in _main.COMMAND_SPECS), "/帮助 仍包含 /状态")
    class RT:
        async def run_command(self, *args, **kwargs):
            return {"ok": True, "handled": True, "text": "不应转发到 DSH"}
    BOT.rt = RT()
    posts = []
    async def send_text(conv_key, text, *args, **kwargs):
        posts.append((conv_key, text))
    BOT.send_text = send_text
    BOT.bridge = Bridge(full)
    handled = await BOT.handle_extra_command("c2c:OWNER", "/状态", "/状态", is_owner=True)
    check(handled and len(posts) == 1 and posts[0][1].startswith("【控制目标状态】"), "/状态 由机器人本地拦截并回复，不转发给 DSH")

    print("\nALL PASS" if not failures else f"\n{len(failures)} FAILED")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
