"""统一事件 schema（Events）与校验。

所有适配器（mic / camera / screen / system / im ...）都产出同一种 Event；
回放 JSONL 的每一行就是一个 Event JSON。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

SOURCES = ("im", "mail", "calendar", "mic", "camera", "screen", "system")
MODALITIES = ("text", "audio_transcript", "image_caption", "metric")
KINDS = (
    "message",
    "notification",
    "email",
    "reminder",
    "utterance",
    "frame_summary",
    "screen_caption",
    "telemetry",
    "threshold_alert",
)
ROUTES = ("notify", "digest", "silent", "ignore")

MAX_CONTENT_CHARS = 4000
MAX_EVENT_ID_LEN = 64


def estimate_tokens(text: str) -> int:
    """粗略 token 估算：中文约 1.5 字/token，其他约 4 字符/token。"""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(cjk / 1.5 + other / 4))


def parse_ts(ts: str) -> datetime:
    """解析 ISO-8601 时间，必须带时区（如 +08:00 或 Z）。"""
    if not isinstance(ts, str) or not ts:
        raise ValueError("ts 必须是非空 ISO-8601 字符串")
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError(f"ts 不是合法的 ISO-8601: {ts!r}") from e
    if dt.tzinfo is None:
        raise ValueError(f"ts 必须带时区（例如 +08:00）: {ts!r}")
    return dt


def _make_event_id(source: str, dedupe_key: str, ts: str) -> str:
    raw = f"{source}::{dedupe_key}::{ts}".encode("utf-8")
    return "evt_" + hashlib.sha1(raw).hexdigest()[:16]


@dataclass
class Event:
    ts: str
    source: str
    modality: str
    kind: str
    content: str
    session_id: str = ""
    dedupe_key: str = ""
    priority_hint: float = 0.0
    ref: str = ""
    tokens_est: int = 0
    event_id: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        dt = parse_ts(self.ts)
        self.ts = dt.isoformat(timespec="seconds")
        if self.source not in SOURCES:
            raise ValueError(f"source 非法: {self.source!r}，应为 {SOURCES}")
        if self.modality not in MODALITIES:
            raise ValueError(f"modality 非法: {self.modality!r}，应为 {MODALITIES}")
        if self.kind not in KINDS:
            raise ValueError(f"kind 非法: {self.kind!r}，应为 {KINDS}")
        if not isinstance(self.content, str) or not self.content.strip():
            raise ValueError("content 不能为空")
        if len(self.content) > MAX_CONTENT_CHARS:
            raise ValueError(f"content 超长（>{MAX_CONTENT_CHARS} 字符）")
        if not isinstance(self.priority_hint, (int, float)) or not (0.0 <= float(self.priority_hint) <= 1.0):
            raise ValueError(f"priority_hint 须在 [0,1]: {self.priority_hint!r}")
        self.priority_hint = float(self.priority_hint)
        if not isinstance(self.meta, dict):
            raise ValueError("meta 必须是对象")
        if not self.session_id:
            self.session_id = f"{self.source}:default"
        if not self.dedupe_key:
            # 默认去重键带上 ts：不同时刻的同文本（如摄像头快照、重复的“收到”）不会被误判为重复；
            # 真正需要跨时刻去重的通知应由适配器在 dedupe_key 里写来源侧的消息 ID。
            basis = json.dumps(
                {"source": self.source, "session_id": self.session_id, "kind": self.kind, "ts": self.ts, "content": self.content},
                ensure_ascii=False,
                sort_keys=True,
            )
            self.dedupe_key = f"{self.source}:" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]
        if not self.event_id:
            self.event_id = _make_event_id(self.source, self.dedupe_key, self.ts)
        if len(self.event_id) > MAX_EVENT_ID_LEN:
            raise ValueError(f"event_id 超长: {self.event_id!r}")
        if not self.tokens_est:
            self.tokens_est = estimate_tokens(self.content)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "ts": self.ts,
            "source": self.source,
            "modality": self.modality,
            "kind": self.kind,
            "session_id": self.session_id,
            "dedupe_key": self.dedupe_key,
            "priority_hint": self.priority_hint,
            "content": self.content,
            "ref": self.ref,
            "tokens_est": self.tokens_est,
            "meta": self.meta,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Event":
        if not isinstance(d, dict):
            raise ValueError("事件必须是 JSON 对象")
        allowed = {
            "ts", "source", "modality", "kind", "content", "session_id",
            "dedupe_key", "priority_hint", "ref", "tokens_est", "event_id", "meta",
        }
        unknown = set(d) - allowed
        if unknown:
            raise ValueError(f"事件含未知字段: {sorted(unknown)}")
        for key in ("ts", "source", "modality", "kind", "content"):
            if key not in d:
                raise ValueError(f"事件缺少必填字段: {key}")
        return cls(
            ts=d["ts"],
            source=d["source"],
            modality=d["modality"],
            kind=d["kind"],
            content=d["content"],
            session_id=d.get("session_id") or "",
            dedupe_key=d.get("dedupe_key") or "",
            priority_hint=d.get("priority_hint") or 0.0,
            ref=d.get("ref") or "",
            tokens_est=d.get("tokens_est") or 0,
            event_id=d.get("event_id") or "",
            meta=d.get("meta") or {},
        )


def validate_event_dict(d: dict[str, Any]) -> list[str]:
    """校验一条事件 dict，返回错误列表（空列表表示通过）。"""
    try:
        Event.from_dict(d)
    except ValueError as e:
        return [str(e)]
    return []
