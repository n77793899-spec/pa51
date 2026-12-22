"""EventStore：SQLite 索引 + raw JSONL 落盘 + 去重。

commit_interval：每 N 次写入提交一次（默认 1 = 每次提交）。
高频风暴场景可设大一些（如 1000），避免逐条 fsync 拖慢事件入队；close() 时统一落盘。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from .schema import Event

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    source TEXT NOT NULL,
    modality TEXT NOT NULL,
    kind TEXT NOT NULL,
    session_id TEXT,
    dedupe_key TEXT,
    priority_hint REAL,
    content TEXT NOT NULL,
    ref TEXT,
    tokens_est INTEGER,
    meta_json TEXT
);
CREATE TABLE IF NOT EXISTS dedupe (
    dedupe_key TEXT PRIMARY KEY,
    first_event_id TEXT NOT NULL,
    first_ts TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
"""


class EventStore:
    def __init__(self, db_path: str | Path, raw_dir: str | Path, commit_interval: int = 1) -> None:
        self.db_path = Path(db_path)
        self.raw_dir = Path(raw_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.commit_interval = max(1, int(commit_interval))
        self._pending = 0
        self._raw_buf: dict[Path, list[str]] = {}
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def _flush_raw(self) -> None:
        for path, lines in self._raw_buf.items():
            if lines:
                with path.open("a", encoding="utf-8", newline="\n") as f:
                    f.write("".join(lines))
        self._raw_buf.clear()

    def _commit(self) -> None:
        self._conn.commit()
        self._flush_raw()
        self._pending = 0

    def _maybe_commit(self) -> None:
        self._pending += 1
        if self._pending >= self.commit_interval:
            self._commit()

    def close(self) -> None:
        try:
            self._commit()
        finally:
            self._conn.close()

    def insert(self, event: Event) -> bool:
        """写入事件；若 dedupe_key 已见过则只计数并返回 False。"""
        cur = self._conn.execute("SELECT count FROM dedupe WHERE dedupe_key = ?", (event.dedupe_key,))
        row = cur.fetchone()
        if row is not None:
            self._conn.execute("UPDATE dedupe SET count = count + 1 WHERE dedupe_key = ?", (event.dedupe_key,))
            self._maybe_commit()
            return False
        try:
            self._conn.execute(
                "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event.event_id,
                    event.ts,
                    event.source,
                    event.modality,
                    event.kind,
                    event.session_id,
                    event.dedupe_key,
                    event.priority_hint,
                    event.content,
                    event.ref,
                    event.tokens_est,
                    json.dumps(event.meta, ensure_ascii=False),
                ),
            )
        except sqlite3.IntegrityError:
            return False
        self._conn.execute(
            "INSERT OR IGNORE INTO dedupe(dedupe_key, first_event_id, first_ts, count) VALUES (?,?,?,1)",
            (event.dedupe_key, event.event_id, event.ts),
        )
        day = datetime.fromisoformat(event.ts).strftime("%Y%m%d")
        path = self.raw_dir / f"raw_{day}.jsonl"
        self._raw_buf.setdefault(path, []).append(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
        self._maybe_commit()
        return True

    def count_events(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])

    def list_events(self) -> list[Event]:
        cur = self._conn.execute("SELECT ts, source, modality, kind, content, session_id, dedupe_key, priority_hint, ref, tokens_est, event_id, meta_json FROM events ORDER BY ts, event_id")
        out: list[Event] = []
        for row in cur.fetchall():
            out.append(
                Event(
                    ts=row[0], source=row[1], modality=row[2], kind=row[3], content=row[4],
                    session_id=row[5] or "", dedupe_key=row[6] or "", priority_hint=row[7] or 0.0,
                    ref=row[8] or "", tokens_est=row[9] or 0, event_id=row[10] or "",
                    meta=json.loads(row[11] or "{}"),
                )
            )
        return out

    def duplicate_counts(self) -> dict[str, int]:
        cur = self._conn.execute("SELECT dedupe_key, count FROM dedupe WHERE count > 1")
        return {k: int(v) for k, v in cur.fetchall()}
