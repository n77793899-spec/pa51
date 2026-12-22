"""im 适配器：群聊 / 私信消息（文本，办公消息源）。

邮件（mail）与日历（calendar）文本流共用同一回放格式，后续可按需复制为独立适配器。
"""
from __future__ import annotations

from typing import Any

from .base import BaseAdapter


class ImAdapter(BaseAdapter):
    source = "im"
    modality = "text"
    live_supported = False

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        d = super().normalize(raw)
        d.setdefault("kind", "message")
        d.setdefault("session_id", "im:default")
        return d
