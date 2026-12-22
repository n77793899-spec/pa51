"""用户规则（config/rules.json）、确定性预过滤，以及 Chat 运行时动态修改。

RuleSet 字段：
- quiet_hours: {"start": "HH:MM", "end": "HH:MM"}（跨午夜自动处理）
- urgent_keywords: list[str]（命中即视为急事，静默时段也放行）
- ignore_rules: [{"sources": [...], "contains": [...], "route": "ignore"}]（匹配即忽略）
- digest_rules: [{"sources": [...], "contains": [...], "route": "digest"}]（匹配即不提醒、进汇总）
  sources 缺省或空数组 = 不限来源；contains 缺省或空数组 = 该来源全部事件都匹配
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path

from .schema import Event


def _parse_hhmm(s: str) -> time:
    hh, mm = s.split(":")
    return time(int(hh), int(mm))


@dataclass
class RuleSet:
    quiet_hours: dict[str, str] = field(default_factory=lambda: {"start": "23:00", "end": "07:00"})
    urgent_keywords: list[str] = field(default_factory=list)
    ignore_rules: list[dict] = field(default_factory=list)
    digest_rules: list[dict] = field(default_factory=list)
    digest_every_min: int = 120

    @classmethod
    def load(cls, path: str | Path) -> "RuleSet":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            quiet_hours=raw.get("quiet_hours", {"start": "23:00", "end": "07:00"}),
            urgent_keywords=list(raw.get("urgent_keywords", [])),
            ignore_rules=list(raw.get("ignore", raw.get("ignore_rules", []))),
            digest_rules=list(raw.get("digest", raw.get("digest_rules", []))),
            digest_every_min=int(raw.get("digest_every_min", 120)),
        )

    def to_dict(self) -> dict:
        return {
            "quiet_hours": dict(self.quiet_hours),
            "urgent_keywords": list(self.urgent_keywords),
            "ignore": list(self.ignore_rules),
            "digest": list(self.digest_rules),
            "digest_every_min": self.digest_every_min,
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def in_quiet_hours(self, ts: str) -> bool:
        t = datetime.fromisoformat(ts).time()
        start, end = _parse_hhmm(self.quiet_hours["start"]), _parse_hhmm(self.quiet_hours["end"])
        if start <= end:
            return start <= t < end
        return t >= start or t < end  # 跨午夜

    def is_urgent(self, event: Event) -> bool:
        if event.priority_hint >= 0.8:
            return True
        return any(k in event.content for k in self.urgent_keywords)

    @staticmethod
    def _match(rule: dict, event: Event) -> bool:
        sources = rule.get("sources")
        if sources and event.source not in sources:
            return False
        contains = rule.get("contains") or []
        if contains and not any(w in event.content for w in contains):
            return False
        return True

    def pre_filter(self, event: Event) -> str | None:
        """确定性预过滤：命中返回路由（ignore / digest / silent 等），否则 None（交给调度器）。"""
        for rule in self.ignore_rules:
            if self._match(rule, event):
                return rule.get("route", "ignore")
        for rule in self.digest_rules:
            if self._match(rule, event):
                return rule.get("route", "digest")
        if self.in_quiet_hours(event.ts) and not self.is_urgent(event):
            return "silent"
        return None
