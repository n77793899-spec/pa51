"""screen 适配器：屏幕截图 + 前景窗口标题（设备本机信号）。"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

from ..schema import Event
from .base import BaseAdapter, wait_or_stop


def _default_grab() -> Any:
    from PIL import ImageGrab

    return ImageGrab.grab()


def _default_foreground_title() -> str:
    try:
        import win32gui

        return win32gui.GetWindowText(win32gui.GetForegroundWindow()) or ""
    except Exception:  # noqa: BLE001
        return ""


class ScreenAdapter(BaseAdapter):
    source = "screen"
    modality = "image_caption"
    live_supported = True

    def __init__(
        self, grabber: Callable[[], Any] | None = None, title_fn: Callable[[], str] | None = None
    ) -> None:
        self._grab = grabber or _default_grab
        self._title = title_fn or _default_foreground_title
        self._prev_sig: list[int] | None = None

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        d = super().normalize(raw)
        d.setdefault("kind", "screen_caption")
        d.setdefault("session_id", "screen:local")
        return d

    def capture_once(self) -> Event:
        """截一张屏，生成紧凑摘要事件：前景窗口标题、分辨率、亮度、画面变化百分比。"""
        img = self._grab()
        title = (self._title() or "未知窗口").strip()
        small = img.convert("L").resize((32, 18))
        sig = list(small.tobytes())
        brightness = int(sum(sig) * 100 / (len(sig) * 255)) if sig else 0
        if self._prev_sig is not None and len(self._prev_sig) == len(sig):
            changed = sum(1 for a, b in zip(sig, self._prev_sig) if abs(a - b) > 24)
            changed_pct = int(changed * 100 / len(sig))
        else:
            changed_pct = 100
        self._prev_sig = sig
        w, h = img.size
        content = f"屏幕截图摘要：窗口「{title[:40]}」| {w}x{h} | 亮度 {brightness}% | 画面变化 {changed_pct}%"
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        return Event(
            ts=now,
            source="screen",
            modality="image_caption",
            kind="screen_caption",
            content=content,
            session_id="screen:local",
            dedupe_key=f"screen:live:{now}:{title[:16]}",
            ref="live",
            meta={"window": title, "size": [w, h], "brightness": brightness, "changed_pct": changed_pct},
        )

    def live(
        self, *, stop: threading.Event | None = None, interval_s: float | None = None, max_events: int | None = None
    ) -> Iterator[Event]:
        iv = 2.5 if interval_s is None else interval_s
        n = 0
        while stop is None or not stop.is_set():
            yield self.capture_once()
            n += 1
            if max_events is not None and n >= max_events:
                break
            if wait_or_stop(stop, iv):
                break
