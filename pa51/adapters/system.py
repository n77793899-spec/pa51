"""system 适配器：CPU / 内存 / 电量等运行指标（设备本机信号），超过阈值自动升级为 alarm。"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

from ..schema import Event
from .base import BaseAdapter, wait_or_stop


class SystemAdapter(BaseAdapter):
    source = "system"
    modality = "metric"
    live_supported = True

    def __init__(
        self,
        sampler: Callable[[], dict] | None = None,
        cpu_alert: float = 90.0,
        battery_alert: float = 15.0,
        interval_s: float = 2.0,
    ) -> None:
        self._sampler = sampler or self._default_sampler
        self.cpu_alert = cpu_alert
        self.battery_alert = battery_alert
        self.interval_s = interval_s

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        d = super().normalize(raw)
        d.setdefault("kind", "telemetry")
        d.setdefault("session_id", "system:local")
        return d

    @staticmethod
    def _default_sampler() -> dict:
        import psutil

        cpu = float(psutil.cpu_percent(interval=0.2))
        mem = float(psutil.virtual_memory().percent)
        battery = None
        try:
            b = psutil.sensors_battery()
            if b is not None:
                battery = float(b.percent)
        except Exception:  # noqa: BLE001
            battery = None
        return {"cpu": cpu, "mem": mem, "battery": battery}

    def capture_once(self) -> Event:
        s = self._sampler()
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        cpu = float(s.get("cpu", 0.0))
        mem = float(s.get("mem", 0.0))
        battery = s.get("battery")
        parts = [f"CPU {cpu:.0f}%", f"内存 {mem:.0f}%"]
        if battery is not None:
            parts.append(f"电量 {float(battery):.0f}%")
        alerts: list[str] = []
        kind, priority = "telemetry", 0.0
        if cpu >= self.cpu_alert:
            alerts.append(f"阈值报警：CPU {cpu:.0f}% 超过 {self.cpu_alert:.0f}%")
            kind, priority = "threshold_alert", 0.9
        if battery is not None and float(battery) <= self.battery_alert:
            alerts.append(f"阈值报警：电量 {float(battery):.0f}% 低于 {self.battery_alert:.0f}%")
            kind, priority = "threshold_alert", 0.9
        content = " | ".join(alerts + [" | ".join(parts)])
        return Event(
            ts=now,
            source="system",
            modality="metric",
            kind=kind,
            content=content,
            session_id="system:local",
            dedupe_key=f"system:live:{now}",
            priority_hint=priority,
            ref="live",
            meta={"cpu": cpu, "mem": mem, "battery": battery},
        )

    def live(
        self, *, stop: threading.Event | None = None, interval_s: float | None = None, max_events: int | None = None
    ) -> Iterator[Event]:
        iv = self.interval_s if interval_s is None else interval_s
        n = 0
        while stop is None or not stop.is_set():
            yield self.capture_once()
            n += 1
            if max_events is not None and n >= max_events:
                break
            if wait_or_stop(stop, iv):
                break
