"""Chat 自然语言 → 规则操作（ops）的 prompt、解析、校验与应用。

LLM 只输出一个 JSON：{"reply": "...", "ops": [...]}；ops 只允许 4 种：
  add_ignore / add_digest / add_urgent_keywords / set_quiet_hours
校验失败的操作会被丢弃；apply_ops 直接修改同一个 RuleSet 对象 → 对后续事件即时生效。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .rules import RuleSet
from .schema import SOURCES

CHAT_SYSTEM_PROMPT = """你是 Personal Agent 的规则助手。用户会用自然语言要求调整消息处理规则。
请把用户的话解析成规则操作 ops，并给出简短中文回复 reply。只输出一个 JSON 对象，不要解释或代码块：
{"reply":"好的，…","ops":[
  {"op":"add_ignore","sources":["im"],"contains":["广告","优惠券"]},
  {"op":"add_digest","sources":["mail"],"contains":[]},
  {"op":"add_urgent_keywords","keywords":["宕机"]},
  {"op":"set_quiet_hours","start":"22:00","end":"08:00"}
]}
说明：
- add_ignore：匹配的事件直接忽略（永不提醒）；add_digest：匹配的事件不立刻提醒、放进汇总；
- 「别提醒 / 不要提醒」出现在「放进汇总 / 摘要 / 归到汇总」的句子里时 → 用 add_digest，不要用 add_ignore；
- 「带「X」的邮件 / 群里带「X」的消息」→ sources 是 邮件→mail、群→im，contains 只放 ["X"]，不要把 contains 留空；
- sources 只能取 im/mail/calendar/mic/camera/screen/system，空数组表示不限来源；
- contains 为关键词列表，空数组表示该来源的全部事件；
- add_urgent_keywords：追加紧急词（命中即立刻提醒）；set_quiet_hours：设置静默时段（紧急事件与阈值报警除外）；
- **只输出用户明确要求修改的规则操作；用户没有提到的操作不要输出**；
- 上面示例中的 22:00、08:00、广告、宕机 等只是格式示意，不代表用户要设置它们；
- 不需要修改规则时 ops 用空数组 []。只输出 JSON。"""

TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
VALID_SOURCES = set(SOURCES)


@dataclass
class ParsedChat:
    reply: str = ""
    ops: list[dict] = field(default_factory=list)
    ok: bool = True
    errors: list[str] = field(default_factory=list)


def _norm_hhmm(value: object) -> str | None:
    m = TIME_RE.match(str(value).strip()) if value is not None else None
    if not m:
        return None
    return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"


def validate_ops(ops_raw: object) -> tuple[list[dict], list[str]]:
    valid: list[dict] = []
    errors: list[str] = []
    if not isinstance(ops_raw, list):
        return [], ["ops 不是数组"]
    for i, op in enumerate(ops_raw):
        if not isinstance(op, dict):
            errors.append(f"op[{i}] 不是对象")
            continue
        kind = op.get("op")
        if kind in ("add_ignore", "add_digest"):
            sources = op.get("sources") or []
            contains = op.get("contains") or []
            if not isinstance(sources, list) or not isinstance(contains, list):
                errors.append(f"op[{i}] sources/contains 必须是数组")
                continue
            src = [str(s) for s in sources if str(s) in VALID_SOURCES]
            words = []
            for w in contains:
                if isinstance(w, (str, int, float)):
                    w = str(w).strip()
                    if w and len(w) <= 20:
                        words.append(w)
            if not src and not words:
                errors.append(f"op[{i}] sources 与 contains 不能同时为空")
                continue
            valid.append({"op": kind, "sources": sorted(set(src)), "contains": list(dict.fromkeys(words))})
        elif kind == "add_urgent_keywords":
            kws = op.get("keywords") or []
            if not isinstance(kws, list):
                errors.append(f"op[{i}] keywords 必须是数组")
                continue
            words = [str(k).strip() for k in kws if str(k).strip() and len(str(k).strip()) <= 12]
            if not words:
                errors.append(f"op[{i}] keywords 为空")
                continue
            valid.append({"op": kind, "keywords": list(dict.fromkeys(words))})
        elif kind == "set_quiet_hours":
            start, end = _norm_hhmm(op.get("start")), _norm_hhmm(op.get("end"))
            if not start or not end:
                errors.append(f"op[{i}] 时间格式应为 HH:MM")
                continue
            valid.append({"op": kind, "start": start, "end": end})
        else:
            errors.append(f"op[{i}] 未知操作: {kind!r}")
    return valid, errors


def parse_chat_output(text: str) -> ParsedChat:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:].strip()
    s, e = raw.find("{"), raw.rfind("}")
    if s == -1 or e == -1 or e <= s:
        return ParsedChat(ok=False, errors=["Chat 输出无法解析为 JSON"])
    try:
        obj = json.loads(raw[s : e + 1])
    except json.JSONDecodeError:
        return ParsedChat(ok=False, errors=["Chat 输出 JSON 非法"])
    if not isinstance(obj, dict):
        return ParsedChat(ok=False, errors=["Chat 输出不是 JSON 对象"])
    ops, errors = validate_ops(obj.get("ops", []))
    return ParsedChat(reply=str(obj.get("reply", ""))[:160], ops=ops, ok=True, errors=errors)


_TIME_IN_TEXT = re.compile(r"\d{1,2}[:：]\d{2}|\d{1,2}\s*点")
_INTENT_WORDS = {
    "add_ignore": ("忽略", "别提醒", "不用提醒", "不要提醒", "屏蔽", "静音", "免打扰"),
    "add_digest": ("汇总", "摘要", "总结", "别提醒", "不用提醒", "不提醒"),
}
# 通用意图词：模型有时把「别提醒」这类意图词本身当成 contains 关键词（如 add_ignore contains ["别提醒"]），
# 它们不是被匹配的内容主题，不能作为关键词依据。
_GENERIC_KEYWORDS = {
    "别提醒", "不要提醒", "不用提醒", "不提醒", "提醒", "提醒我",
    "忽略", "屏蔽", "静音", "免打扰", "汇总", "摘要", "总结",
}
# 来源别名：sources 里的来源需至少在用户原话里出现一个对应词（只在 sources 非空时检查）
SOURCE_ALIASES = {
    "im": ("群", "聊天", "消息", "私信", "im"),
    "mail": ("邮件", "邮箱", "email", "mail"),
    "calendar": ("日历", "日程", "calendar"),
    "mic": ("语音", "麦克风", "说话", "mic"),
    "camera": ("摄像头", "相机", "拍照", "camera"),
    "screen": ("屏幕", "截屏", "页面", "screen"),
    "system": ("系统", "电量", "cpu", "内存", "system"),
}


def sanitize_ops(ops: list[dict], user_text: str) -> tuple[list[dict], list[dict]]:
    """确定性守卫：每个 op 必须能在用户原话里找到依据，否则丢弃（防小模型照抄示例产生幻觉 op）。

    - set_quiet_hours：原话里必须出现时间（HH:MM 或 N 点）；
    - add_urgent_keywords：每个关键词必须原样出现在原话里；
    - add_ignore / add_digest：必须有对应意图词；contains 非空时至少一个「非通用意图词」出现在原话里；
      sources 非空时至少一个来源别名出现在原话里。
    """
    keep: list[dict] = []
    dropped: list[dict] = []
    text = user_text or ""
    low = text.lower()
    for op in ops:
        kind = op.get("op")
        ok = True
        if kind == "set_quiet_hours":
            ok = bool(_TIME_IN_TEXT.search(text))
        elif kind == "add_urgent_keywords":
            ok = bool(op.get("keywords")) and all(k in text for k in op["keywords"])
        elif kind in ("add_ignore", "add_digest"):
            words = op.get("contains") or []
            sources = op.get("sources") or []
            intent = any(w in text for w in _INTENT_WORDS[kind])
            grounded_words = (not words) or any(
                (w in text and w.strip() not in _GENERIC_KEYWORDS) for w in words
            )
            grounded_src = (not sources) or any(
                any(alias in low for alias in SOURCE_ALIASES.get(s, (s,))) for s in sources
            )
            ok = intent and grounded_words and grounded_src
        if ok:
            keep.append(op)
        else:
            dropped.append(op)
    return keep, dropped


def _rule_key(rule: dict) -> tuple[tuple[str, ...], tuple[str, ...]]:
    return (tuple(sorted(rule.get("sources") or [])), tuple(rule.get("contains") or []))


def _fmt_rule(rule: dict) -> str:
    src = ",".join(rule.get("sources") or []) or "全部来源"
    words = rule.get("contains") or []
    return f"{src} 含[{','.join(words)}]" if words else f"{src} 全部"


def apply_ops(rules: RuleSet, ops: list[dict]) -> list[str]:
    """把校验过的 ops 应用到 RuleSet（原地修改），返回已生效变更的中文摘要列表。"""
    applied: list[str] = []
    for op in ops:
        kind = op.get("op")
        if kind in ("add_ignore", "add_digest"):
            bucket = rules.ignore_rules if kind == "add_ignore" else rules.digest_rules
            rule = {"sources": op.get("sources", []), "contains": op.get("contains", [])}
            if any(_rule_key(r) == _rule_key(rule) for r in bucket):
                continue
            bucket.append(rule)
            verb = "忽略" if kind == "add_ignore" else "改为汇总"
            applied.append(f"{_fmt_rule(rule)} → {verb}")
        elif kind == "add_urgent_keywords":
            new = [k for k in op.get("keywords", []) if k not in rules.urgent_keywords]
            if new:
                rules.urgent_keywords.extend(new)
                applied.append("紧急词追加: " + ",".join(new))
        elif kind == "set_quiet_hours":
            qh = {"start": op["start"], "end": op["end"]}
            if rules.quiet_hours != qh:
                rules.quiet_hours = qh
                applied.append(f"静默时段: {op['start']}–{op['end']}")
    return applied
