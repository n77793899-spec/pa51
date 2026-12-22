"""v0.4 主线：回放驱动 —— 把回放事件喂给 StreamProcessor，并支持按事件序号注入 Chat。

处理逻辑都在 pa51/processor.py（与 live 共用）：
  去重 → 阈值直判（priority_hint ≥ 0.9 → notify）→ 规则预过滤 → 急事单判 → 攒批批量判定。
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from .baseline import Outcome
from .chat import CHAT_PRIORITY, ChatAgent
from .llm import LLMGateway
from .processor import (  # noqa: F401  (re-export 兼容旧引用)
    BATCH_PRIORITY,
    DEFAULT_DETERMINISTIC_HINT,
    ROUTE_URGENCY,
    URGENT_PRIORITY,
    StreamProcessor,
)
from .replay import iter_replay
from .rules import RuleSet
from .store import EventStore


async def run_pipeline_v04(
    scenario: str | Path,
    gateway: LLMGateway,
    rules: RuleSet,
    store: EventStore,
    *,
    batch_window_s: float = 300.0,
    batch_max_events: int = 25,
    speed: float = 0.0,
    deterministic_hint: float = DEFAULT_DETERMINISTIC_HINT,
    chat_agent: ChatAgent | None = None,
    chat_script: list[tuple[int, str]] | None = None,
    chat_results: list | None = None,
    chat_priority: int = CHAT_PRIORITY,
    chat_sync: bool = False,
) -> list[Outcome]:
    proc = StreamProcessor(
        gateway, rules, store,
        batch_window_s=batch_window_s,
        batch_max_events=batch_max_events,
        deterministic_hint=deterministic_hint,
        chat_agent=chat_agent,
        chat_results=chat_results,
        chat_priority=chat_priority,
    )
    chat_triggers: list[tuple[int, str]] = sorted(chat_script or [])
    processed = 0
    async for ev in iter_replay(scenario, speed=speed):
        while chat_triggers and processed >= chat_triggers[0][0]:
            _, chat_text = chat_triggers.pop(0)
            if chat_agent is not None:
                if chat_sync:
                    await proc.run_chat(chat_text)
                else:
                    proc.submit_chat(chat_text)
        processed += 1
        await proc.feed(ev)
    return await proc.close()
