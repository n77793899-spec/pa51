"""增量上下文：每个 session 只保留紧凑状态（条数、首末时间、上次汇总），不重发历史事件。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .schema import Event


@dataclass
class SessionState:
    session_id: str
    count: int = 0
    first_ts: str = ""
    last_ts: str = ""
    last_summary: str = ""


class ContextStore:
    def __init__(self) -> None:
        self._sessions: dict[str, SessionState] = {}

    def _get(self, session_id: str) -> SessionState:
        st = self._sessions.get(session_id)
        if st is None:
            st = SessionState(session_id=session_id)
            self._sessions[session_id] = st
        return st

    def observe(self, event: Event) -> None:
        """记录一条已进入管线的事件（在批量判定之后调用，作为下一批的「此前上下文」）。"""
        st = self._get(event.session_id)
        st.count += 1
        st.last_ts = event.ts
        if not st.first_ts:
            st.first_ts = event.ts

    def describe(self, session_ids: Iterable[str]) -> str:
        """生成紧凑上下文行：每个 session 一段，不含历史原文。"""
        parts: list[str] = []
        for sid in dict.fromkeys(session_ids):
            st = self._sessions.get(sid)
            if st is None or st.count == 0:
                continue
            seg = f"{sid}=此前{st.count}条"
            if st.last_summary:
                seg += f"(上次汇总:{st.last_summary[:24]})"
            parts.append(seg)
        return "; ".join(parts)

    def apply_summary(self, session_ids: Iterable[str], summary: str) -> None:
        if not summary:
            return
        for sid in dict.fromkeys(session_ids):
            self._get(sid).last_summary = summary
