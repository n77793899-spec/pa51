"""StreamProcessor：v0.4 事件流核心处理器（回放与 live 共用）。

每条事件按顺序：
  1. EventStore 去重（dedupe_key 已见 → ignore，0 LLM）
  2. 阈值直判：priority_hint >= deterministic_hint → 直接 notify，0 Token
  3. RuleSet 预过滤（ignore / digest 规则、静默时段 → 直接路由，0 LLM）
  4. 急事（priority_hint>=0.8 或命中紧急词）→ 立即单判，priority=10
  5. 其余进缓冲：攒够 batch_max_events 条，或距首条超过 batch_window_s 秒 → 整批一次 LLM（priority=1）
"""
from __future__ import annotations

import asyncio
import time

from .baseline import Outcome
from .batching import build_batch_messages, parse_batch_output
from .chat import CHAT_PRIORITY, ChatAgent
from .context import ContextStore
from .llm import LLMGateway, build_router_messages, parse_router_output
from .rules import RuleSet
from .schema import Event, parse_ts
from .store import EventStore

ROUTE_URGENCY = {"notify": 0.85, "digest": 0.35, "silent": 0.15, "ignore": 0.05}
URGENT_PRIORITY = 10
BATCH_PRIORITY = 1
DEFAULT_DETERMINISTIC_HINT = 0.9
# 环境背景信号：屏幕截图 / 摄像头摘要 / 普通遥测。它们没有优先级语义，
# 只有阈值告警（priority_hint≥0.9）或急事（priority_hint≥0.8/命中紧急词）才配 notify。
BACKGROUND_KINDS = {"screen_caption", "frame_summary", "telemetry"}
# 非急事提醒类：日历/待办提醒（reminder）、系统通知（notification）。
# 能进批量说明它既不紧急（无紧急词、priority_hint<0.8）也不是阈值报警，
# 路由应是「进汇总」digest，而不是打断用户的 notify。
DIGEST_GUARD_KINDS = {"reminder", "notification"}


def _now_ms() -> float:
    return time.perf_counter() * 1000.0


class StreamProcessor:
    def __init__(
        self,
        gateway: LLMGateway,
        rules: RuleSet,
        store: EventStore,
        *,
        batch_window_s: float = 300.0,
        batch_max_events: int = 25,
        deterministic_hint: float = DEFAULT_DETERMINISTIC_HINT,
        chat_agent: ChatAgent | None = None,
        chat_results: list | None = None,
        chat_priority: int = CHAT_PRIORITY,
        t_origin: float | None = None,
    ) -> None:
        self.gateway = gateway
        self.rules = rules
        self.store = store
        self.batch_window_s = batch_window_s
        self.batch_max_events = batch_max_events
        self.deterministic_hint = deterministic_hint
        self.chat_agent = chat_agent
        self.chat_results = chat_results
        self.chat_priority = chat_priority
        self.t_origin = t_origin if t_origin is not None else _now_ms()
        self.model_name = str(getattr(gateway.client, "model", "?"))
        self.outcomes: list[Outcome] = []
        self.pending: list[asyncio.Task] = []
        self.ctx = ContextStore()
        self.arrivals: dict[str, tuple[float, str, bool]] = {}
        self.buffer: list[Event] = []
        self.batch_no = 0

    # ---------- 基础 ----------
    def elapsed_ms(self) -> float:
        return _now_ms() - self.t_origin

    def _emit(
        self,
        ev: Event,
        queued: float,
        gold_route: str,
        gold_critical: bool,
        *,
        route: str,
        urgency: float,
        reason: str,
        parse_ok: bool,
        decided_by: str,
        finished: float,
        wait: float = 0.0,
        call: float = 0.0,
        prompt: int = 0,
        completion: int = 0,
        model: str | None = None,
    ) -> None:
        self.outcomes.append(
            Outcome(
                event_id=ev.event_id, ts=ev.ts, source=ev.source, kind=ev.kind,
                gold_route=gold_route, gold_critical=gold_critical, route=route,
                urgency=urgency, reason=reason, parse_ok=parse_ok,
                queued_ms=round(queued, 2), finished_ms=round(finished, 2),
                wait_ms=wait, call_ms=call, prompt_tokens=prompt, completion_tokens=completion,
                model=model or self.model_name, decided_by=decided_by,
            )
        )

    # ---------- Chat ----------
    def submit_chat(self, text: str) -> None:
        if self.chat_agent is not None:
            self.pending.append(asyncio.create_task(self.run_chat(text)))

    async def run_chat(self, text: str) -> None:
        if self.chat_agent is None:
            return
        reply = await self.chat_agent.handle(text, priority=self.chat_priority)
        if self.chat_results is not None:
            self.chat_results.append(reply)

    # ---------- 急事单判 ----------
    async def _handle_urgent(self, ev: Event, queued: float, gold_route: str, gold_critical: bool) -> None:
        try:
            res = await self.gateway.complete(build_router_messages(ev), max_tokens=160, priority=URGENT_PRIORITY)
        except Exception as e:  # noqa: BLE001
            finished = self.elapsed_ms()
            self._emit(
                ev, queued, gold_route, gold_critical, route="silent", urgency=0.0,
                reason=f"error: {e}"[:80], parse_ok=False, decided_by="error", finished=finished,
                wait=round(finished - queued, 2), call=0.0,
            )
            self.ctx.observe(ev)
            return
        finished = self.elapsed_ms()
        route, urgency, reason, ok = parse_router_output(res.text)
        self._emit(
            ev, queued, gold_route, gold_critical, route=route, urgency=round(urgency, 3),
            reason=reason, parse_ok=ok, decided_by="llm_urgent", finished=finished,
            wait=round(max(0.0, finished - queued - res.latency_ms), 2),
            call=round(res.latency_ms, 2), prompt=res.prompt_tokens,
            completion=res.completion_tokens, model=res.model,
        )
        self.ctx.observe(ev)

    # ---------- 批量判定 ----------
    async def _flush(self, batch: list[Event], bn: int) -> None:
        if not batch:
            return
        sessions = list(dict.fromkeys(ev.session_id for ev in batch))
        ctx_line = self.ctx.describe(sessions)
        msgs = build_batch_messages(bn, batch, ctx_line)
        try:
            res = await self.gateway.complete(msgs, max_tokens=200, priority=BATCH_PRIORITY)
        except Exception as e:  # noqa: BLE001
            finished = self.elapsed_ms()
            for ev in batch:
                queued, gr, gc = self.arrivals.get(ev.event_id, (0.0, "", False))
                self._emit(
                    ev, queued, gr, gc, route="silent", urgency=0.0,
                    reason=f"batch error: {e}"[:80], parse_ok=False, decided_by="error",
                    finished=finished, wait=round(max(0.0, finished - queued), 2), call=0.0,
                )
                self.ctx.observe(ev)
            return
        finished = self.elapsed_ms()
        dec = parse_batch_output(res.text, len(batch))
        n = len(batch)
        pp, pr = divmod(res.prompt_tokens, n)
        cp, cr = divmod(res.completion_tokens, n)
        for i, ev in enumerate(batch, 1):
            queued, gr, gc = self.arrivals.get(ev.event_id, (0.0, "", False))
            guard_hit = ""
            if not dec.ok:
                route = "silent"
            elif i in dec.notify and ev.kind in BACKGROUND_KINDS:
                # 背景信号守卫：能进批量说明它既没过阈值也不是急事，模型判 notify 不允许
                route = "silent"
                guard_hit = "背景信号守卫: notify→silent"
            elif i in dec.notify and ev.kind in DIGEST_GUARD_KINDS:
                # 非急事提醒守卫：能进批量的日历提醒/系统通知应进汇总，不该打断用户
                route = "digest"
                guard_hit = "非急事提醒守卫: notify→digest"
            elif i in dec.notify:
                route = "notify"
            elif i in dec.digest:
                route = "digest"
            elif i in dec.ignore:
                route = "ignore"
            else:
                route = "silent"
            reason = (f"批量#{bn}: {dec.summary}" if dec.ok else dec.summary)
            if guard_hit:
                reason += f"（{guard_hit}）"
            self._emit(
                ev, queued, gr, gc, route=route, urgency=ROUTE_URGENCY.get(route, 0.15),
                reason=reason[:80],
                parse_ok=dec.ok, decided_by="batch", finished=finished,
                wait=round(max(0.0, finished - queued - res.latency_ms), 2),
                call=round(res.latency_ms, 2), prompt=pp + (1 if i <= pr else 0),
                completion=cp + (1 if i <= cr else 0), model=res.model,
            )
            self.ctx.observe(ev)
        self.ctx.apply_summary(sessions, dec.summary)

    def spawn_batch(self) -> None:
        if not self.buffer:
            return
        self.batch_no += 1
        b, self.buffer = self.buffer, []
        self.pending.append(asyncio.create_task(self._flush(b, self.batch_no)))

    # ---------- 事件入口 ----------
    async def feed(self, ev: Event) -> None:
        queued = self.elapsed_ms()
        gold = ev.meta.get("gold") or {}
        gr = str(gold.get("route", ""))
        gc = bool(gold.get("is_critical", False))
        self.arrivals[ev.event_id] = (queued, gr, gc)

        if not self.store.insert(ev):
            self._emit(
                ev, queued, gr, gc, route="ignore", urgency=0.05,
                reason="重复事件（dedupe_key 已见过），丢弃", parse_ok=True, decided_by="dedupe",
                finished=queued,
            )
            return

        if ev.priority_hint >= self.deterministic_hint:
            self._emit(
                ev, queued, gr, gc, route="notify", urgency=0.95,
                reason=f"阈值直判: priority_hint={ev.priority_hint:.2f}≥{self.deterministic_hint}",
                parse_ok=True, decided_by="threshold", finished=queued,
            )
            self.ctx.observe(ev)
            return

        pref = self.rules.pre_filter(ev)
        if pref is not None:
            self._emit(
                ev, queued, gr, gc, route=pref, urgency=ROUTE_URGENCY.get(pref, 0.0),
                reason=f"规则预过滤 → {pref}", parse_ok=True, decided_by="rule", finished=queued,
            )
            return

        if self.rules.is_urgent(ev):
            self.pending.append(asyncio.create_task(self._handle_urgent(ev, queued, gr, gc)))
            return

        if self.buffer and (parse_ts(ev.ts) - parse_ts(self.buffer[0].ts)).total_seconds() >= self.batch_window_s:
            self.spawn_batch()
        self.buffer.append(ev)
        if len(self.buffer) >= self.batch_max_events:
            self.spawn_batch()

    # ---------- 收尾 ----------
    async def close(self) -> list[Outcome]:
        self.spawn_batch()
        if self.pending:
            await asyncio.gather(*self.pending)
        self.outcomes.sort(key=lambda o: (o.queued_ms, o.event_id))
        return self.outcomes
