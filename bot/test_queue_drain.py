"""Offline check: queued messages are drained and the in-flight counter never leaks."""
import os as _os, tempfile as _tempfile
_os.environ.setdefault("DSH_QQBOT_STATE_DIR", _tempfile.mkdtemp(prefix="qqbot-test-"))
import asyncio, dataclasses, sys
from pathlib import Path
sys.path.insert(0, str(Path('.').resolve()))
from main import DSHBot, QueuedPrompt, load_config


class StubAPI:
    def __init__(self): self.posts = []
    async def post_c2c_message(self, **kw): self.posts.append(kw); return {"id": "m"}
    async def post_group_message(self, **kw): self.posts.append(kw); return {"id": "m"}


class StubBridge:
    def __init__(self): self.calls = []
    async def inbound(self, **kw): self.calls.append(kw); return {"ok": True}
    async def pull(self, cursor, wait): return {"cursor": 0, "events": []}


class SteerBridge(StubBridge):
    async def inbound(self, **kw):
        self.calls.append(kw)
        return {"ok": True, "mode": "steer"}


def make():
    config = dataclasses.replace(load_config(), ack_delay_s=0)
    bot = DSHBot.__new__(DSHBot)
    bot.config = config
    bot.api = StubAPI()
    bot.bridge = StubBridge()
    bot.state = type("S", (), {"owner_openid": "OWNER", "group_owners": {}, "save": lambda self: None})()
    bot.owner_openid = "OWNER"
    bot.targets = {}
    bot.pending_approvals = {}
    bot.pending = {}
    bot.queued = {}
    bot.chatter = {}
    bot.recent_images = {}
    bot.group_state = {}
    bot.chime = {}
    bot._seen_ids = {}
    bot._submitted_at = {}
    bot._inflight = {}
    bot._inflight_at = {}
    bot._rate = {}
    bot._addressed_at = {}
    bot._bot_spoke_at = {}
    bot._last_sent = {}
    bot._last_bot_say = {}
    bot._streams = {}
    bot._suppress_reply = set()
    bot._pending_quotes = {}
    bot._chat_turns = {}
    bot.member_index = {}
    bot._acks = {}
    bot._msg_seq = 0
    bot._pull_task = None
    bot._watchdog_task = None
    bot._urgent_tasks = set()
    bot.rt = None
    bot._in_quiet_hours = lambda: False
    return bot


async def main():
    failures = 0
    conv = "c2c:OWNEROPENID000000000000000000"

    bot = make()
    bot._register(conv, "c2c", conv.split(":", 1)[1], None)
    bot._inflight[conv] = 1
    bot._suppress_reply.add(conv)
    await bot._handle_event({"type": "reply", "convKey": conv, "text": "流式已发过", "tools": []})
    ok = bot._inflight.get(conv, 0) == 0 and conv not in bot._suppress_reply
    print(("ok   " if ok else "FAIL ") + f"流式后抑制耐久回复也归还计数 (inflight={bot._inflight.get(conv, 0)})")
    failures += 0 if ok else 1

    bot = make()
    bot._register(conv, "c2c", conv.split(":", 1)[1], None)
    bot._inflight[conv] = 1
    bot.queued[conv] = QueuedPrompt(parts=["不想动脑", "你怎么死了"], images=[], sender_name="主人", is_owner=True, chime=False, first_at=__import__("time").time())
    await bot._handle_event({"type": "reply", "convKey": conv, "text": "先回答上一句", "tools": []})
    ok2 = bool(bot.bridge.calls) and "不想动脑" in str(bot.bridge.calls[-1])
    print(("ok   " if ok2 else "FAIL ") + f"回合结束后把排队消息发出去 (inbound={len(bot.bridge.calls)})")
    failures += 0 if ok2 else 1

    ok3 = conv not in bot.queued
    print(("ok   " if ok3 else "FAIL ") + "队列已清空")
    failures += 0 if ok3 else 1

    # 私聊运行中：不走本地合并队列，立即交给桥接层 steer；同一 turn 的多次 steer 不叠加 inflight。
    import time
    bot = make()
    bot.bridge = SteerBridge()
    c2c = "c2c:OWNEROPENID000000000000000000"
    bot._register(c2c, "c2c", c2c.split(":", 1)[1], None)
    bot._inflight[c2c] = 1
    bot._inflight_at[c2c] = time.time()
    await bot._submit(c2c, "先别改那个文件，先做 A", "主人", True, chime=True)
    ok6 = (
        len(bot.bridge.calls) == 1
        and "先别改那个文件" in bot.bridge.calls[-1]["text"]
        and c2c not in bot.queued
        and bot._inflight.get(c2c) == 1
    )
    print(("ok   " if ok6 else "FAIL ") + "运行中的私聊立即直达桥接层 steer，不被本地排队吞掉")
    failures += 0 if ok6 else 1

    await bot._submit(c2c, "再补一句", "主人", True, chime=True)
    ok7 = len(bot.bridge.calls) == 2 and bot._inflight.get(c2c) == 1 and c2c not in bot.queued
    print(("ok   " if ok7 else "FAIL ") + "同一回合连续 steer 不重复累加 inflight")
    failures += 0 if ok7 else 1

    await bot._handle_event({"type": "reply", "convKey": c2c, "text": "完成", "tools": []})
    ok8 = bot._inflight.get(c2c, 0) == 0
    print(("ok   " if ok8 else "FAIL ") + "steer 后回合结束能正常清零 inflight")
    failures += 0 if ok8 else 1

    # 群聊仍保持原来的本地攒队列行为。
    bot = make()
    g = "group:GROUPOPENID"
    bot._register(g, "group", "GROUPOPENID", None)
    bot._inflight[g] = 1
    bot._inflight_at[g] = time.time()
    await bot._submit(g, "群友补一句", "群友A", False, chime=True)
    ok9 = len(bot.bridge.calls) == 0 and g in bot.queued
    print(("ok   " if ok9 else "FAIL ") + "群聊运行中仍进入本地队列")
    failures += 0 if ok9 else 1

    class RTOn:
        def get_bool(self, key, default=True): return key == "persona_enabled"
        def get_int(self, key, default=0): return default
        def get_float(self, key, default=0.0): return default
        def get(self, key, default=None):
            return {"persona_group": "群聊人设喵", "persona_c2c": "私聊人设喵"}.get(key, default)

    bot = make(); bot.rt = RTOn()
    gconv = "group:GROUPOPENID"
    bot._register(gconv, "group", "GROUPOPENID", None)
    await bot._submit(gconv, "在吗", "群友A", False)
    ok4 = "persona" not in bot.bridge.calls[-1] and "群聊人设喵" not in str(bot.bridge.calls[-1])
    print(("ok   " if ok4 else "FAIL ") + "群聊不读取旧人设配置")
    failures += 0 if ok4 else 1

    cconv = "c2c:OTHEROPENID"
    bot._register(cconv, "c2c", "OTHEROPENID", None)
    await bot._submit(cconv, "在吗", "主人", True)
    ok5 = "persona" not in bot.bridge.calls[-1] and "私聊人设喵" not in str(bot.bridge.calls[-1]) and bot.bridge.calls[-1].get("text") == "在吗"
    print(("ok   " if ok5 else "FAIL ") + f"私聊不读取旧人设且原文直达 (text={bot.bridge.calls[-1].get('text')!r})")
    failures += 0 if ok5 else 1

    print("ALL PASS" if failures == 0 else f"{failures} FAILED")
    return 0 if failures == 0 else 1


sys.exit(asyncio.run(main()))
