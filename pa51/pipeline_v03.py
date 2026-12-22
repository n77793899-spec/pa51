"""v0.3 主线：去重 + 规则预过滤 + 聚合攒批 + 增量上下文 + 批量路由判定 + 急事插队。

处理流程（按 ts 顺序）：
  1. EventStore 去重（dedupe_key 已见 → ignore，0 LLM）
  2. RuleSet 预过滤（ignore 规则 / 静默时段 → 直接路由，0 LLM）
  3. 急事判定（priority_hint>=0.8 或命中紧急词）→ 立即单判，priority=10 抢占队列
  4. 其余事件进聚合缓冲：攒够 batch_max_events 条，或距首条超过 batch_window_s 秒 → 整批一次 LLM（priority=1）
     批量 prompt 里只带「增量上下文」（每 session 的条数 + 上次汇总），不重发历史事件；
     LLM 只需报例外（notify / digest / ignore），其余默认 silent。
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from .baseline import Outcome
from .batching import build_batch_messages, parse_batch_output
from .context import ContextStore
from .llm import LLMGateway, build_router_messages, parse_router_output
from .replay import iter_replay
from .rules import RuleSet
from .schema import Event, parse_ts
from .store import EventStore

ROUTE_URGENCY = {"notify": 0.85, "digest": 0.35, "silent": 0.15, "ignore": 0.05}
URGENT_PRIORITY = 10
BATCH_PRIORITY = 1


def _now_ms() -> float:
    return time.perf_counter() * 1000.0


async def run_pipeline_v03(
    scenario: str | Path,
    gateway: LLMGateway,
    rules: RuleSet,
    store: EventStore,
    *,
    batch_window_s: float = 300.0,
    batch_max_events: int = 25,
    speed: float = 0.0,
) -> list[Outcome]:
    t_origin = _now_ms()
    outcomes: list[Outcome] = []
    pending: list[asyncio.Task] = []
    model_name = str(getattr(gateway.client, "model", "?"))
    ctx = ContextStore()
    arrivals: dict[str, tuple[float, str, bool]] = {}
    buffer: list[Event] = []
    batch_no = 0

    async def handle_urgent(ev: Event, queued: float, gold_route: str, gold_critical: bool) -> None:
        try:
            res = await gateway.complete(build_router_messages(ev), max_tokens=160, priority=URGENT_PRIORITY)
        except Exception as e:  # noqa: BLE001
            finished = _now_ms() - t_origin
            outcomes.append(
                Outcome(
                    event_id=ev.event_id, ts=ev.ts, source=ev.source, kind=ev.kind,
                    gold_route=gold_route, gold_critical=gold_critical, route="silent",
                    urgency=0.0, reason=f"error: {e}"[:80], parse_ok=False,
                    queued_ms=round(queued, 2), finished_ms=round(finished, 2),
                    wait_ms=round(finished - queued, 2), call_ms=0.0,
                    prompt_tokens=0, completion_tokens=0, model=model_name, decided_by="error",
                )
            )
            ctx.observe(ev)
            return
        finished = _now_ms() - t_origin
        route, urgency, reason, ok = parse_router_output(res.text)
        outcomes.append(
            Outcome(
                event_id=ev.event_id, ts=ev.ts, source=ev.source, kind=ev.kind,
                gold_route=gold_route, gold_critical=gold_critical, route=route,
                urgency=round(urgency, 3), reason=reason, parse_ok=ok,
                queued_ms=round(queued, 2), finished_ms=round(finished, 2),
                wait_ms=round(max(0.0, finished - queued - res.latency_ms), 2),
                call_ms=round(res.latency_ms, 2), prompt_tokens=res.prompt_tokens,
                completion_tokens=res.completion_tokens, model=res.model, decided_by="llm_urgent",
            )
        )
        ctx.observe(ev)

    async def flush(batch: list[Event], bn: int) -> None:
        if not batch:
            return
        sessions = list(dict.fromkeys(ev.session_id for ev in batch))
        ctx_line = ctx.describe(sessions)  # 只含此前已见状态（增量）
        msgs = build_batch_messages(bn, batch, ctx_line)
        try:
            res = await gateway.complete(msgs, max_tokens=200, priority=BATCH_PRIORITY)
        except Exception as e:  # noqa: BLE001
            finished = _now_ms() - t_origin
            for ev in batch:
                queued, gr, gc = arrivals.get(ev.event_id, (0.0, "", False))
                outcomes.append(
                    Outcome(
                        event_id=ev.event_id, ts=ev.ts, source=ev.source, kind=ev.kind,
                        gold_route=gr, gold_critical=gc, route="silent", urgency=0.0,
                        reason=f"batch error: {e}"[:80], parse_ok=False,
                        queued_ms=round(queued, 2), finished_ms=round(finished, 2),
                        wait_ms=round(max(0.0, finished - queued), 2), call_ms=0.0,
                        prompt_tokens=0, completion_tokens=0, model=model_name, decided_by="error",
                    )
                )
                ctx.observe(ev)
            return
        finished = _now_ms() - t_origin
        dec = parse_batch_output(res.text, len(batch))
        n = len(batch)
        pp, pr = divmod(res.prompt_tokens, n)
        cp, cr = divmod(res.completion_tokens, n)
        for i, ev in enumerate(batch, 1):
            queued, gr, gc = arrivals.get(ev.event_id, (0.0, "", False))
            if not dec.ok:
                route = "silent"
            elif i in dec.notify:
                route = "notify"
            elif i in dec.digest:
                route = "digest"
            elif i in dec.ignore:
                route = "ignore"
            else:
                route = "silent"
            outcomes.append(
                Outcome(
                    event_id=ev.event_id, ts=ev.ts, source=ev.source, kind=ev.kind,
                    gold_route=gr, gold_critical=gc, route=route,
                    urgency=ROUTE_URGENCY.get(route, 0.15),
                    reason=(f"批量#{bn}: {dec.summary}" if dec.ok else dec.summary)[:60],
                    parse_ok=dec.ok,
                    queued_ms=round(queued, 2), finished_ms=round(finished, 2),
                    wait_ms=round(max(0.0, finished - queued - res.latency_ms), 2),
                    call_ms=round(res.latency_ms, 2),
                    prompt_tokens=pp + (1 if i <= pr else 0),
                    completion_tokens=cp + (1 if i <= cr else 0),
                    model=res.model, decided_by="batch",
                )
            )
            ctx.observe(ev)
        ctx.apply_summary(sessions, dec.summary)

    def spawn_batch() -> None:
        nonlocal buffer, batch_no
        if not buffer:
            return
        batch_no += 1
        b, buffer = buffer, []
        pending.append(asyncio.create_task(flush(b, batch_no)))

    async for ev in iter_replay(scenario, speed=speed):
        queued = _now_ms() - t_origin
        gold = ev.meta.get("gold") or {}
        gr = str(gold.get("route", ""))
        gc = bool(gold.get("is_critical", False))
        arrivals[ev.event_id] = (queued, gr, gc)

        if not store.insert(ev):
            outcomes.append(
                Outcome(
                    event_id=ev.event_id, ts=ev.ts, source=ev.source, kind=ev.kind,
                    gold_route=gr, gold_critical=gc, route="ignore", urgency=0.05,
                    reason="重复事件（dedupe_key 已见过），丢弃", parse_ok=True,
                    queued_ms=round(queued, 2), finished_ms=round(queued, 2),
                    wait_ms=0.0, call_ms=0.0, prompt_tokens=0, completion_tokens=0,
                    model=model_name, decided_by="dedupe",
                )
            )
            continue

        pref = rules.pre_filter(ev)
        if pref is not None:
            outcomes.append(
                Outcome(
                    event_id=ev.event_id, ts=ev.ts, source=ev.source, kind=ev.kind,
                    gold_route=gr, gold_critical=gc, route=pref,
                    urgency=ROUTE_URGENCY.get(pref, 0.0), reason=f"规则预过滤 → {pref}",
                    parse_ok=True,
                    queued_ms=round(queued, 2), finished_ms=round(queued, 2),
                    wait_ms=0.0, call_ms=0.0, prompt_tokens=0, completion_tokens=0,
                    model=model_name, decided_by="rule",
                )
            )
            continue

        if rules.is_urgent(ev):
            pending.append(asyncio.create_task(handle_urgent(ev, queued, gr, gc)))
            continue

        if buffer and (parse_ts(ev.ts) - parse_ts(buffer[0].ts)).total_seconds() >= batch_window_s:
            spawn_batch()
        buffer.append(ev)
        if len(buffer) >= batch_max_events:
            spawn_batch()

    spawn_batch()
    if pending:
        await asyncio.gather(*pending)
    outcomes.sort(key=lambda o: (o.queued_ms, o.event_id))
    return outcomes
