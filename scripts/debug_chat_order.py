# -*- coding: utf-8 -*-
"""临时调试：追踪 Chat 与批量任务的入队/出队顺序。"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa51.chat_demo import _run_once  # noqa: E402
from pa51.llm import LLMGateway  # noqa: E402

T0 = time.perf_counter()
orig = LLMGateway.complete


async def traced(self, messages, *, max_tokens=160, priority=0):
    sysname = messages[0]["content"][:14]
    print(f"[{time.perf_counter()-T0:7.3f}] enter prio={priority:<2} {sysname!r}")
    r = await orig(self, messages, max_tokens=max_tokens, priority=priority)
    print(f"[{time.perf_counter()-T0:7.3f}] leave prio={priority:<2} {sysname!r}")
    return r


LLMGateway.complete = traced

r = asyncio.run(_run_once(llm="mock", delay_s=0.12, chat_priority=20, speed=0.0, chat_trigger=115))
print("order_log:", r["gateway"].order_log)
c = r["chats"][0]
print(f"chat queued={c.queued_ms} finished={c.finished_ms} wait={c.wait_ms} call={c.call_ms}")
