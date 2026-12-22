"""适配器包：5 个信号适配器（mic / camera / screen / system / im）。"""
from __future__ import annotations

from .base import BaseAdapter
from .camera import CameraAdapter
from .im import ImAdapter
from .mic import MicAdapter
from .screen import ScreenAdapter
from .system import SystemAdapter

ADAPTERS: dict[str, type[BaseAdapter]] = {
    "mic": MicAdapter,
    "camera": CameraAdapter,
    "screen": ScreenAdapter,
    "system": SystemAdapter,
    "im": ImAdapter,
}


def get_adapter(source: str) -> BaseAdapter:
    if source not in ADAPTERS:
        raise KeyError(f"未注册的适配器: {source!r}（已注册: {sorted(ADAPTERS)}）")
    return ADAPTERS[source]()


def all_adapters() -> list[BaseAdapter]:
    return [cls() for cls in ADAPTERS.values()]


__all__ = ["ADAPTERS", "BaseAdapter", "CameraAdapter", "ImAdapter", "MicAdapter", "ScreenAdapter", "SystemAdapter", "all_adapters", "get_adapter"]
