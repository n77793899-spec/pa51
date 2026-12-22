"""B0 基线：来一条事件就立即调一次模型（“直接推送”）。

B0 不使用任何规则、聚合或增量上下文；只是把每条事件都塞给 LLM 让路由。
因 LLM Gateway 并发限制为 1~2，风暴雨时会自然形成排队，这就是后续调度器要超越的基线。
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .llm import LLMGateway, build_router_messages, parse_router_output
from .replay import iter_replay
from .schema import Event


@dataclass
class Outcome:
    event_id: str
    ts: str
    source: str
    kind: str
    gold_route: str
    gold_critical: bool
    route: str
    urgency: float
    reason: str
    parse_ok: bool
    queued_ms: float
    finished_ms: float
    wait_ms: float
    call_ms: float
    prompt_tokens: int
    completion_tokens: int
    model: str
    decided_by: str = "llm"  # llm | rule | dedupe | error


def _now_ms() -> float:
    return time.perf_counter() * 1000.0


async def run_baseline_b0(scenario: str | Path, gateway: LLMGateway, speed: float = 0.0) -> list[Outcome]:
    t_origin = _now_ms()
    outcomes: list[Outcome] = []
    pending: list[asyncio.Task] = []

    async def handle(ev: Event) -> None:
        queued = _now_ms() - t_origin
        gold = ev.meta.get("gold") or {}
        gold_route = str(gold.get("route", ""))
        gold_critical = bool(gold.get("is_critical", False))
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
                    prompt_tokens=0, completion_tokens=0, model=str(getattr(gateway.client, "model", "?")),
                    decided_by="error",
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
                completion_tokens=res.completion_tokens, model=res.model,
            )
        )

    async for ev in iter_replay(scenario, speed=speed):
        pending.append(asyncio.create_task(handle(ev)))
    if pending:
        await asyncio.gather(*pending)
    outcomes.sort(key=lambda o: (o.queued_ms, o.event_id))
    return outcomes


def save_outcomes(outcomes: list[Outcome], path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as f:
        for o in outcomes:
            f.write(json.dumps(asdict(o), ensure_ascii=False) + "\n")
