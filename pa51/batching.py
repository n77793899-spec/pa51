"""批量路由判定：把一批「非急事」事件压缩成紧凑文本，一次 LLM 调用完成路由。

压缩手段（对应课题「合并同类」）：
- 批内相同 (source, kind, content) 的事件合并成一行，序号写成 [2,5,9] ... ×3；
- 来源/类型用短标签；正文截断到 40 字；
- 系统提示只发一次；LLM 只报例外，其余默认 silent。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .schema import Event

BATCH_SYSTEM_PROMPT = (
    "你是 Personal Agent 的事件路由器。对这批事件分类："
    "notify=立刻提醒(紧急/风险/找用户)；digest=进汇总；ignore=广告灌水；其余 silent。"
    '只输出JSON：{"notify":[序号],"digest":[序号],"ignore":[序号],"summary":"≤40字"}'
)

MAX_LINE_CONTENT = 40

SRC_SHORT = {
    "im": "im", "mail": "mail", "calendar": "cal", "mic": "mic",
    "camera": "cam", "screen": "scr", "system": "sys",
}
KIND_SHORT = {
    "message": "msg", "notification": "noti", "email": "mail", "reminder": "cal",
    "utterance": "voice", "frame_summary": "cam", "screen_caption": "scr",
    "telemetry": "sys", "threshold_alert": "alert",
}


@dataclass
class BatchDecision:
    notify: set[int] = field(default_factory=set)
    digest: set[int] = field(default_factory=set)
    ignore: set[int] = field(default_factory=set)
    summary: str = ""
    ok: bool = True


def build_batch_messages(batch_no: int, events: list[Event], context_line: str = "") -> list[dict[str, str]]:
    """把一批事件压成紧凑行；相同内容合并为一行（[序号,序号] ... ×N）。"""
    groups: dict[tuple[str, str, str], list[int]] = {}
    for i, ev in enumerate(events, 1):
        content = " ".join((ev.content or "").split())
        if len(content) > MAX_LINE_CONTENT:
            content = content[: MAX_LINE_CONTENT - 1] + "…"
        key = (ev.source, ev.kind, content)
        groups.setdefault(key, []).append(i)

    lines = [f"批次{batch_no}（{events[0].ts[11:16]}–{events[-1].ts[11:16]}，{len(events)}条）"]
    if context_line:
        lines.append("上下文: " + context_line)
    for (source, kind, content), idxs in groups.items():
        idx_str = ",".join(str(i) for i in idxs)
        tag = f"{SRC_SHORT.get(source, source)}/{KIND_SHORT.get(kind, kind)}"
        line = f"[{idx_str}] {tag} {content}"
        if len(idxs) > 1:
            line += f" ×{len(idxs)}"
        lines.append(line)
    return [
        {"role": "system", "content": BATCH_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def _to_index_set(value: object, n_items: int) -> set[int]:
    out: set[int] = set()
    if not isinstance(value, list):
        return out
    for v in value:
        try:
            i = int(v)
        except (TypeError, ValueError):
            continue
        if 1 <= i <= n_items:
            out.add(i)
    return out


def parse_batch_output(text: str, n_items: int) -> BatchDecision:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:].strip()
    s, e = raw.find("{"), raw.rfind("}")
    if s == -1 or e == -1 or e <= s:
        return BatchDecision(ok=False, summary="批量输出无法解析，全部降级 silent")
    try:
        obj = json.loads(raw[s : e + 1])
    except json.JSONDecodeError:
        return BatchDecision(ok=False, summary="批量输出 JSON 非法，全部降级 silent")
    if not isinstance(obj, dict):
        return BatchDecision(ok=False, summary="批量输出不是 JSON 对象，全部降级 silent")
    return BatchDecision(
        notify=_to_index_set(obj.get("notify"), n_items),
        digest=_to_index_set(obj.get("digest"), n_items),
        ignore=_to_index_set(obj.get("ignore"), n_items),
        summary=str(obj.get("summary", ""))[:80],
        ok=True,
    )
