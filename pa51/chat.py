"""ChatAgent：对话式规则定制（自然语言 → 规则 ops → 即时生效）+ 最高优先级（非阻塞）。

- CHAT_PRIORITY = 20，高于急事单判（10）和批量判定（1）：批量任务排队时，Chat 请求插到最前；
- 同一个 RuleSet 对象被 ChatAgent 原地修改，管线的后续事件立刻按新规则预过滤；
- 记录 queued/finished/wait/call 毫秒与 token，用于非阻塞验证。
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .chat_rules import CHAT_SYSTEM_PROMPT, apply_ops, parse_chat_output, sanitize_ops
from .llm import LLMGateway
from .rules import RuleSet

CHAT_PRIORITY = 20


@dataclass
class ChatReply:
    user_text: str
    text: str
    ops_applied: list[str]
    ok: bool
    queued_ms: float
    finished_ms: float
    wait_ms: float
    call_ms: float
    prompt_tokens: int
    completion_tokens: int
    priority: int = CHAT_PRIORITY


def _now_ms() -> float:
    return time.perf_counter() * 1000.0


class ChatAgent:
    def __init__(self, gateway: LLMGateway, rules: RuleSet, max_history_turns: int = 6) -> None:
        self.gateway = gateway
        self.rules = rules
        self.max_history_turns = max_history_turns
        self.history: list[dict[str, str]] = []
        self.last_ops: list[dict] = []
        self.last_dropped_ops: list[dict] = []
        self.last_raw: str = ""

    def _messages(self, user_text: str) -> list[dict[str, str]]:
        msgs = [{"role": "system", "content": CHAT_SYSTEM_PROMPT}]
        msgs.extend(self.history[-self.max_history_turns * 2 :])
        msgs.append({"role": "user", "content": user_text})
        return msgs

    async def handle(self, user_text: str, *, priority: int = CHAT_PRIORITY) -> ChatReply:
        t0 = _now_ms()
        queued_ms = t0
        res = await self.gateway.complete(self._messages(user_text), max_tokens=220, priority=priority)
        finished = _now_ms()
        parsed = parse_chat_output(res.text)
        self.last_raw = res.text
        ops, dropped = sanitize_ops(parsed.ops, user_text) if parsed.ok else ([], [])
        self.last_ops = ops
        self.last_dropped_ops = dropped
        applied = apply_ops(self.rules, ops) if parsed.ok else []
        if not parsed.ok:
            text = "没太听懂，可以换个说法吗？（例如：以后群里带「广告」的消息直接忽略）"
        else:
            text = parsed.reply.strip() or "好的"
            if applied:
                text += "（已生效：" + "；".join(applied) + "）"
            if dropped:
                text += "（已丢弃无依据操作：" + ",".join(str(d.get("op")) for d in dropped) + "）"
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": text[:300]})
        return ChatReply(
            user_text=user_text,
            text=text,
            ops_applied=applied,
            ok=parsed.ok,
            queued_ms=round(queued_ms, 2),
            finished_ms=round(finished, 2),
            wait_ms=round(max(0.0, finished - queued_ms - res.latency_ms), 2),
            call_ms=round(res.latency_ms, 2),
            prompt_tokens=res.prompt_tokens,
            completion_tokens=res.completion_tokens,
            priority=priority,
        )
