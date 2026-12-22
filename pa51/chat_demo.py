"""v0.4 第二部分演示：Chat 自然语言定制规则（即时生效）+ 非阻塞 Chat 验证。

三组运行（都在 02_burst_storm 上）：
  1) nonblocking_priority：全速回放（批量任务在排队）+ Chat 以最高优先级 20 插入（第 115 条事件后）；
  2) nonblocking_fifo：同回放，Chat 用 priority=1（与批量同一个 FIFO 队列）作对照；
  3) immediate_effect：30 倍速回放，Chat 在第 39 条事件后生效，统计之后「图片/表情」事件是否直接走规则预过滤。
"""
from __future__ import annotations

import tempfile
from collections import Counter
from pathlib import Path

from .chat import CHAT_PRIORITY, ChatAgent, ChatReply
from .llm import LLMGateway, MockChatClient, create_client
from .pipeline_v04 import run_pipeline_v04
from .replay import load_replay
from .rules import RuleSet
from .store import EventStore

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCENARIO = ROOT / "data" / "replay" / "02_burst_storm.jsonl"
CHAT_DEMO_TEXT = "以后群里带「图片」「表情」的消息直接忽略"


async def _run_once(
    *, llm: str, delay_s: float, chat_priority: int, speed: float, chat_trigger: int, chat_sync: bool = False
) -> dict:
    rules = RuleSet.load(ROOT / "config" / "rules.json")
    replay = DEFAULT_SCENARIO
    events = load_replay(replay)
    content_of = {e.event_id: e.content for e in events}
    with tempfile.TemporaryDirectory() as td:
        store = EventStore(Path(td) / "events.sqlite", Path(td) / "raw", commit_interval=1000)
        client = MockChatClient(delay_s=delay_s) if llm == "mock" else create_client("openai")
        gateway = LLMGateway(client, max_concurrency=1)
        agent = ChatAgent(gateway, rules)
        chat_results: list[ChatReply] = []
        outcomes = await run_pipeline_v04(
            replay,
            gateway,
            rules,
            store,
            speed=speed,
            chat_agent=agent,
            chat_script=[(chat_trigger, CHAT_DEMO_TEXT)],
            chat_results=chat_results,
            chat_priority=chat_priority,
            chat_sync=chat_sync,
        )
        store.close()
    hits = [
        o.event_id
        for o in outcomes
        if o.decided_by == "rule" and any(w in content_of.get(o.event_id, "") for w in ("图片", "表情"))
    ]
    return {
        "gateway": gateway,
        "rules": rules,
        "outcomes": outcomes,
        "chats": chat_results,
        "rule_hits": hits,
    }


def _pack(r: dict) -> dict:
    gw = r["gateway"]
    outcomes = r["outcomes"]
    chats = r["chats"]
    decided = Counter(o.decided_by for o in outcomes)
    chat = chats[0] if chats else None
    return {
        "order_log": gw.order_log,
        "gateway_calls": gw.total_calls,
        "event_tokens": sum(o.prompt_tokens + o.completion_tokens for o in outcomes),
        "decided_by": dict(decided),
        "rule_hits_after_chat": len(r["rule_hits"]),
        "chat": None
        if chat is None
        else {
            "text": chat.text,
            "ops_applied": chat.ops_applied,
            "priority": chat.priority,
            "wait_ms": chat.wait_ms,
            "call_ms": chat.call_ms,
            "total_ms": round(chat.finished_ms - chat.queued_ms, 2),
            "tokens": chat.prompt_tokens + chat.completion_tokens,
            "ok": chat.ok,
        },
    }


async def run_chat_demo(*, llm: str = "mock", delay_s: float = 0.15, effect_speed: float = 30.0) -> dict:
    prio = await _run_once(llm=llm, delay_s=delay_s, chat_priority=CHAT_PRIORITY, speed=0.0, chat_trigger=115)
    fifo = await _run_once(llm=llm, delay_s=delay_s, chat_priority=1, speed=0.0, chat_trigger=115)
    # 规则即时生效：第 39 条事件后同步等待 Chat 返回（chat_sync=True），再喂后面的 78 条事件
    effect = await _run_once(
        llm=llm, delay_s=delay_s, chat_priority=CHAT_PRIORITY, speed=0.0, chat_trigger=39, chat_sync=True
    )
    return {
        "chat_text": CHAT_DEMO_TEXT,
        "llm": llm,
        "nonblocking_priority": _pack(prio),
        "nonblocking_fifo": _pack(fifo),
        "immediate_effect": _pack(effect),
    }


def format_demo_report(res: dict) -> str:
    p, f, e = res["nonblocking_priority"], res["nonblocking_fifo"], res["immediate_effect"]

    def chat_line(r: dict) -> str:
        c = r["chat"]
        if not c:
            return "（未执行 Chat）"
        return (
            f"total={c['total_ms']:.0f} ms（wait={c['wait_ms']:.0f} + call={c['call_ms']:.0f}） "
            f"priority={c['priority']} | 回复: {c['text']}"
        )

    lines = [
        f"== Chat 定制 + 非阻塞验证（llm={res['llm']}，并发=1，场景=02_burst_storm）==",
        f"Chat 内容: 「{res['chat_text']}」",
        "",
        "[1] 优先级抢占（Chat priority=20，急事=10，批量=1）",
        f"  Chat: {chat_line(p)}",
        f"  调用优先级序列: {p['order_log']}  （1=批量，20=Chat）",
        f"  已生效规则: {p['chat']['ops_applied'] if p['chat'] else []}",
        f"  事件侧 Token: {p['event_tokens']} | 决策分布: {p['decided_by']}",
        "",
        "[2] 对照组 FIFO（Chat 与批量同为 priority=1）",
        f"  Chat: {chat_line(f)}",
        f"  调用优先级序列: {f['order_log']}",
        "",
        "[3] 规则即时生效（第 39 条事件后同步等 Chat 返回再继续喂事件）",
        f"  Chat: {chat_line(e)}",
        f"  已生效规则: {e['chat']['ops_applied'] if e['chat'] else []}",
        f"  Chat 后走新规则直接忽略的「图片/表情」事件数: {e['rule_hits_after_chat']}",
        f"  决策分布: {e['decided_by']} | 事件侧 Token: {e['event_tokens']}",
    ]
    return "\n".join(lines)
