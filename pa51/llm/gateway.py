"""LLM Gateway：并发限制（concurrency=1~2）+ 优先级队列（急事插队）。

- priority 越大越先拿到并发槽位；同优先级按到达先后（FIFO）。
- B0 / v0.2 的单事件调用 priority=0；v0.3 里急事单判 priority=10，批量判定 priority=1。
- 并发槽位不会中途抢占正在进行的调用，但新到的高优任务会排到所有等待中的低优任务前面。
"""
from __future__ import annotations

import asyncio

from .client import ChatClient, ChatResult


class LLMGateway:
    def __init__(self, client: ChatClient, max_concurrency: int = 1) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency 必须 >= 1（课题限定 concurrency=1~2）")
        self.client = client
        self.max_concurrency = max_concurrency
        self._cond = asyncio.Condition()
        self._ticket = 0
        self._waiters: list[tuple[int, int]] = []  # (priority, ticket)
        self._running = 0
        self.in_flight = 0
        self.peak_in_flight = 0
        self.total_calls = 0
        self.order_log: list[int] = []  # 各次调用开始时的 priority，按开始顺序

    def _best(self) -> tuple[int, int]:
        return min(self._waiters, key=lambda x: (-x[0], x[1]))

    async def complete(
        self, messages: list[dict[str, str]], *, max_tokens: int = 160, priority: int = 0
    ) -> ChatResult:
        async with self._cond:
            self._ticket += 1
            me = (priority, self._ticket)
            self._waiters.append(me)
            while True:
                if self._running < self.max_concurrency and self._best() == me:
                    self._waiters.remove(me)
                    self._running += 1
                    self.in_flight += 1
                    self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
                    self.total_calls += 1
                    self.order_log.append(priority)
                    break
                await self._cond.wait()
        try:
            return await asyncio.to_thread(self.client.complete, messages, max_tokens=max_tokens)
        finally:
            async with self._cond:
                self._running -= 1
                self.in_flight -= 1
                self._cond.notify_all()
