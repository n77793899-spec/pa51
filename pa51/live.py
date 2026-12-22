"""真机 live 演示：屏幕 / 系统 / 摄像头 / 麦克风 四路适配器 → v0.4 StreamProcessor。"""
from __future__ import annotations

import asyncio
import json
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path

from .adapters import get_adapter
from .chat import CHAT_PRIORITY, ChatAgent
from .llm import LLMGateway, MockChatClient, create_client
from .processor import StreamProcessor
from .rules import RuleSet
from .schema import Event
from .store import EventStore

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCES = ("screen", "system", "camera", "mic")


async def run_live_demo(
    *,
    seconds: float = 20.0,
    sources: tuple[str, ...] | list[str] = DEFAULT_SOURCES,
    llm: str = "openai",
    rules_path: str | Path | None = None,
    chat_schedule: list[tuple[float, str]] | None = None,
    batch_window_s: float = 12.0,
    batch_max_events: int = 8,
    out_dir: str | Path | None = None,
) -> dict:
    rules = RuleSet.load(rules_path or (ROOT / "config" / "rules.json"))
    run_dir = Path(out_dir) if out_dir else (ROOT / "data" / "live" / datetime.now().strftime("%Y%m%d_%H%M%S"))
    run_dir.mkdir(parents=True, exist_ok=True)
    store = EventStore(run_dir / "events.sqlite", run_dir / "raw", commit_interval=50)
    client = MockChatClient() if llm == "mock" else create_client("openai")
    gateway = LLMGateway(client, max_concurrency=1)
    chat_results: list = []
    agent = ChatAgent(gateway, rules)
    proc = StreamProcessor(
        gateway, rules, store,
        batch_window_s=batch_window_s,
        batch_max_events=batch_max_events,
        chat_agent=agent,
        chat_results=chat_results,
        chat_priority=CHAT_PRIORITY,
    )
    loop = asyncio.get_running_loop()
    q: asyncio.Queue[Event] = asyncio.Queue()
    stop_evt = threading.Event()
    source_errors: dict[str, str] = {}
    threads: list[threading.Thread] = []

    def pump(adapter) -> None:
        try:
            for ev in adapter.live(stop=stop_evt):
                loop.call_soon_threadsafe(q.put_nowait, ev)
        except Exception as e:  # noqa: BLE001
            source_errors[adapter.source] = f"{type(e).__name__}: {e}"

    for src in sources:
        try:
            adapter = get_adapter(src)
        except KeyError as e:
            source_errors[src] = str(e)
            continue
        t = threading.Thread(target=pump, args=(adapter,), daemon=True, name=f"live-{src}")
        threads.append(t)
        t.start()

    chats = sorted(chat_schedule or [])
    counts: Counter[str] = Counter()
    start = loop.time()
    while True:
        elapsed = loop.time() - start
        if elapsed >= seconds:
            break
        while chats and elapsed >= chats[0][0]:
            _, text = chats.pop(0)
            proc.submit_chat(text)
        try:
            ev = await asyncio.wait_for(q.get(), timeout=min(0.25, max(0.01, seconds - elapsed)))
        except asyncio.TimeoutError:
            continue
        counts[ev.source] += 1
        await proc.feed(ev)

    stop_evt.set()
    for t in threads:
        t.join(timeout=2.0)
    outcomes = await proc.close()
    store.close()

    decided = Counter(o.decided_by for o in outcomes)
    routes = Counter(o.route for o in outcomes)
    chat_pack = [
        {"text": c.text, "ops_applied": c.ops_applied, "wait_ms": c.wait_ms, "call_ms": c.call_ms, "priority": c.priority}
        for c in chat_results
    ]
    result = {
        "llm": llm,
        "seconds": seconds,
        "sources": list(sources),
        "source_event_counts": dict(counts),
        "source_errors": source_errors,
        "events": len(outcomes),
        "gateway_calls": gateway.total_calls,
        "event_tokens": sum(o.prompt_tokens + o.completion_tokens for o in outcomes),
        "decided_by": dict(decided),
        "routes": dict(routes),
        "chats": chat_pack,
        "run_dir": str(run_dir),
        "outcomes": [
            {
                "ts": o.ts, "source": o.source, "kind": o.kind, "route": o.route,
                "decided_by": o.decided_by, "wait_ms": o.wait_ms, "call_ms": o.call_ms, "reason": o.reason,
            }
            for o in outcomes
        ],
    }
    (run_dir / "live_summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


def format_live_report(res: dict) -> str:
    lines = [
        f"== 真机 live Demo（llm={res['llm']}，{res['seconds']:.0f} 秒，并发 1）==",
        f"数据源事件数: {res['source_event_counts']} | 源错误: {res['source_errors'] or '无'}",
        f"事件总数: {res['events']} | LLM 调用: {res['gateway_calls']} | 事件侧 Token: {res['event_tokens']}",
        f"决策分布: {res['decided_by']} | 路由分布: {res['routes']}",
    ]
    for c in res["chats"]:
        lines.append(f"Chat: {c['text']} | wait={c['wait_ms']:.0f}ms call={c['call_ms']:.0f}ms prio={c['priority']}")
    lines.append("事件明细:")
    for o in res["outcomes"][:30]:
        lines.append(
            f"  [{o['ts'][11:19]}] {o['source']}/{o['kind']} → {o['route']} ({o['decided_by']}) {o['reason'][:44]}"
        )
    if len(res["outcomes"]) > 30:
        lines.append(f"  ... 其余 {len(res['outcomes']) - 30} 条见 live_summary.json")
    lines.append(f"结果目录: {res['run_dir']}")
    return "\n".join(lines)
