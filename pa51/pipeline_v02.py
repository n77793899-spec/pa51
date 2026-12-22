"""v0.2 主线：EventStore 去重 + RuleSet 预过滤，只有未命中事件才进 LLMGateway。

处理顺序（每条事件，按 ts 顺序）：
  1. store.insert(event) → dedupe_key 已见过：路由 "ignore"，0 Token、0 LLM 调用（decided_by=dedupe）
  2. rules.pre_filter(event) → 命中 ignore / silent：直接采用，0 Token、0 LLM 调用（decided_by=rule）
  3. 其余事件仍按 B0 的方式：立即调一次 LLM 做路由（decided_by=llm）
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from .baseline import Outcome
from .llm import LLMGateway, build_router_messages, parse_router_output
from .replay import iter_replay
from .rules import RuleSet
from .store import EventStore

RULE_URGENCY = {"ignore": 0.05, "silent": 0.15, "digest": 0.35, "notify": 0.9}


def _now_ms() -> float:
    return time.perf_counter() * 1000.0


async def run_pipeline_v02(
    scenario: str | Path,
    gateway: LLMGateway,
    rules: RuleSet,
    store: EventStore,
    speed: float = 0.0,
    dup_route: str = "ignore",
) -> list[Outcome]:
    t_origin = _now_ms()
    outcomes: list[Outcome] = []
    pending: list[asyncio.Task] = []
    model_name = str(getattr(gateway.client, "model", "?"))

    async def handle_llm(ev, queued: float, gold_route: str, gold_critical: bool) -> None:
        try:
            res = await gateway.complete(build_router_messages(ev), max_tokens=160)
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
                completion_tokens=res.completion_tokens, model=res.model, decided_by="llm",
            )
        )

    async for ev in iter_replay(scenario, speed=speed):
        queued = _now_ms() - t_origin
        gold = ev.meta.get("gold") or {}
        gold_route = str(gold.get("route", ""))
        gold_critical = bool(gold.get("is_critical", False))

        if not store.insert(ev):
            outcomes.append(
                Outcome(
                    event_id=ev.event_id, ts=ev.ts, source=ev.source, kind=ev.kind,
                    gold_route=gold_route, gold_critical=gold_critical, route=dup_route,
                    urgency=0.05, reason="重复事件（dedupe_key 已见过），丢弃", parse_ok=True,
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
                    gold_route=gold_route, gold_critical=gold_critical, route=pref,
                    urgency=RULE_URGENCY.get(pref, 0.0), reason=f"规则预过滤 → {pref}", parse_ok=True,
                    queued_ms=round(queued, 2), finished_ms=round(queued, 2),
                    wait_ms=0.0, call_ms=0.0, prompt_tokens=0, completion_tokens=0,
                    model=model_name, decided_by="rule",
                )
            )
            continue

        pending.append(asyncio.create_task(handle_llm(ev, queued, gold_route, gold_critical)))

    if pending:
        await asyncio.gather(*pending)
    outcomes.sort(key=lambda o: (o.queued_ms, o.event_id))
    return outcomes
