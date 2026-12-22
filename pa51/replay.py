"""回放 JSONL 读取器。

回放文件格式：每行一个 Event JSON（ts 为模拟发生时间）。
见 docs/schema-and-replay.md。
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

from .schema import Event, parse_ts


def load_replay(path: str | Path) -> list[Event]:
    p = Path(path)
    events: list[Event] = []
    with p.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"{p.name}:{lineno} 不是合法 JSON: {e}") from e
            try:
                events.append(Event.from_dict(raw))
            except ValueError as e:
                raise ValueError(f"{p.name}:{lineno} 事件非法: {e}") from e
    events.sort(key=lambda ev: (parse_ts(ev.ts), ev.event_id))
    return events


async def iter_replay(path: str | Path, speed: float = 0.0) -> AsyncIterator[Event]:
    """按 ts 顺序回放事件。speed=0 全速；speed=1 实时；speed>1 加速。"""
    import asyncio

    events = load_replay(path)
    prev = None
    for ev in events:
        cur = parse_ts(ev.ts)
        if prev is not None:
            if speed > 0:
                delay = (cur - prev).total_seconds() / speed
                if delay > 0:
                    await asyncio.sleep(delay)
            else:
                # 全速回放时也让出事件循环，让已启动的 LLM / Chat 任务能并发推进
                await asyncio.sleep(0)
        prev = cur
        yield ev
