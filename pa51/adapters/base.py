"""适配器基类接口。

每个适配器负责：
1. normalize(raw)：把来源原始字段补全成事件 dict；
2. iter_replay(path)：从回放 JSONL 中挑出本源事件，产出统一的 Event；
3. live(stop=…, interval_s=…, max_events=…)：真实设备采集（生成器，可在 stop 事件置位后退出）。
"""
from __future__ import annotations

import abc
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ..schema import Event


def wait_or_stop(stop: threading.Event | None, seconds: float) -> bool:
    """等待指定秒数；stop 被置位则提前返回 True（表示应停止）。"""
    if seconds <= 0:
        return bool(stop is not None and stop.is_set())
    if stop is not None:
        return stop.wait(seconds)
    time.sleep(seconds)
    return False


class BaseAdapter(abc.ABC):
    source: str = ""
    modality: str = ""
    live_supported: bool = False

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        d = dict(raw)
        d.setdefault("source", self.source)
        d.setdefault("modality", self.modality)
        d.setdefault("kind", "message")
        return d

    def make_event(self, raw: dict[str, Any]) -> Event:
        return Event.from_dict(self.normalize(raw))

    def iter_replay(self, path: str | Path) -> Iterator[Event]:
        p = Path(path)
        with p.open("r", encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError as e:
                    raise ValueError(f"{p.name}:{lineno} 不是合法 JSON: {e}") from e
                if raw.get("source") != self.source:
                    continue
                yield self.make_event(raw)

    def live(self, *, stop: threading.Event | None = None, interval_s: float | None = None, max_events: int | None = None) -> Iterator[Event]:
        raise NotImplementedError(f"{self.source} 适配器未实现 live 模式")
