"""camera 适配器：摄像头抓帧 + 帧差摘要（外部硬件信号）。"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

from ..schema import Event
from .base import BaseAdapter, wait_or_stop


class CameraAdapter(BaseAdapter):
    source = "camera"
    modality = "image_caption"
    live_supported = True

    def __init__(
        self,
        frame_provider: Callable[[], Any] | None = None,
        camera_index: int = 0,
        change_threshold: float = 6.0,
    ) -> None:
        self._provider = frame_provider
        self.camera_index = camera_index
        self.change_threshold = change_threshold
        self._prev_sig: list[int] | None = None

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        d = super().normalize(raw)
        d.setdefault("kind", "frame_summary")
        d.setdefault("session_id", "camera:default")
        return d

    def _open(self):
        import cv2

        cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"未检测到可用摄像头（index={self.camera_index}）")
        return cap

    def _next_frame(self, cap=None):
        if cap is not None:
            ok, frame = cap.read()
            if not ok or frame is None:
                raise RuntimeError("摄像头读取失败")
            return frame
        if self._provider is not None:
            frame = self._provider()
            if frame is None:
                raise RuntimeError("摄像头帧为空")
            return frame
        cap = self._open()
        try:
            ok, frame = cap.read()
        finally:
            cap.release()
        if not ok or frame is None:
            raise RuntimeError("摄像头读取失败")
        return frame

    def capture_once(self, frame: Any = None) -> Event:
        """对一帧做灰度小图 + 与上一帧比较，生成「无明显变化 / 有明显变化」摘要。"""
        import cv2

        if frame is None:
            frame = self._next_frame()
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (32, 18), interpolation=cv2.INTER_AREA)
        sig = [int(v) for v in small.flatten().tolist()]
        brightness = int(sum(sig) * 100 / (len(sig) * 255)) if sig else 0
        first = self._prev_sig is None or len(self._prev_sig) != len(sig)
        if first:
            changed_pct = 100.0
        else:
            changed = sum(1 for a, b in zip(sig, self._prev_sig) if abs(a - b) > 24)
            changed_pct = changed * 100.0 / len(sig)
        self._prev_sig = sig
        if first:
            desc = f"首次采样，亮度 {brightness}%"
        elif changed_pct >= self.change_threshold:
            desc = f"画面有明显变化（变化 {changed_pct:.0f}%），可能有人移动或环境改变，亮度 {brightness}%"
        else:
            desc = f"画面基本静止（变化 {changed_pct:.0f}%），亮度 {brightness}%"
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        return Event(
            ts=now,
            source="camera",
            modality="image_caption",
            kind="frame_summary",
            content="摄像头画面摘要：" + desc,
            session_id="camera:default",
            dedupe_key=f"camera:live:{now}",
            ref="live",
            meta={"brightness": brightness, "changed_pct": round(changed_pct, 1), "first": first},
        )

    def live(
        self, *, stop: threading.Event | None = None, interval_s: float | None = None, max_events: int | None = None
    ) -> Iterator[Event]:
        iv = 2.0 if interval_s is None else interval_s
        cap = None
        if self._provider is None:
            cap = self._open()
        try:
            n = 0
            while stop is None or not stop.is_set():
                frame = self._next_frame(cap) if cap is not None else self._next_frame()
                yield self.capture_once(frame=frame)
                n += 1
                if max_events is not None and n >= max_events:
                    break
                if wait_or_stop(stop, iv):
                    break
        finally:
            if cap is not None:
                cap.release()
