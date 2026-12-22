# -*- coding: utf-8 -*-
"""Chat 自然语言规则定制的「语料改写泛化」测试（真实 LLM）。

四类规则各 3 条没见过的改写说法（共 12 条），验证：
  ops 解析是否正确（含 sanitize_ops 依据守卫）+ 规则是否即时生效（用构造事件检查 pre_filter / is_urgent）。

用法（先设好 PA51_LLM_* 环境变量）：
  python scripts/chat_rules_generalization.py
结果写入 data/runs/chat_rules_generalization.json
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa51.chat import CHAT_PRIORITY, ChatAgent  # noqa: E402
from pa51.chat_rules import parse_chat_output  # noqa: E402
from pa51.llm import LLMGateway, create_client  # noqa: E402
from pa51.rules import RuleSet  # noqa: E402
from pa51.schema import Event  # noqa: E402


def _ev(content: str, *, source: str = "im", modality: str = "text", kind: str = "message",
        ts: str = "2026-01-15T10:00:00+08:00", priority_hint: float = 0.0) -> Event:
    return Event(ts=ts, source=source, modality=modality, kind=kind, content=content,
                 priority_hint=priority_hint)


# ---------- 四类检查器（按期望参数化） ----------

def check_quiet(start: str, end: str, inside_ts: str, outside_ts: str):
    def check(rules: RuleSet) -> list[dict]:
        return [
            {"name": f"quiet_hours={start}–{end}",
             "ok": rules.quiet_hours == {"start": start, "end": end}, "detail": str(rules.quiet_hours)},
            {"name": f"{inside_ts[11:16]} 普通消息 → silent",
             "ok": rules.pre_filter(_ev("群里闲聊两句", ts=inside_ts)) == "silent",
             "detail": str(rules.pre_filter(_ev("群里闲聊两句", ts=inside_ts)))},
            {"name": f"{outside_ts[11:16]} 普通消息 → 不拦截",
             "ok": rules.pre_filter(_ev("群里闲聊两句", ts=outside_ts)) is None,
             "detail": str(rules.pre_filter(_ev("群里闲聊两句", ts=outside_ts)))},
            {"name": "窗口内「报警」→ 不静默（紧急放行）",
             "ok": rules.pre_filter(_ev("服务器报警了", ts=inside_ts)) is None,
             "detail": str(rules.pre_filter(_ev("服务器报警了", ts=inside_ts)))},
        ]
    return check


def check_urgent(kw: str):
    def check(rules: RuleSet) -> list[dict]:
        return [
            {"name": f"「{kw}」进入 urgent_keywords",
             "ok": kw in rules.urgent_keywords, "detail": str(rules.urgent_keywords)},
            {"name": f"is_urgent(今天遇到了{kw})=True",
             "ok": rules.is_urgent(_ev(f"今天遇到了{kw}")), "detail": ""},
            {"name": f"深夜「{kw}」不被静默",
             "ok": rules.pre_filter(_ev(f"今天遇到了{kw}", ts="2026-01-15T23:30:00+08:00")) is None,
             "detail": str(rules.pre_filter(_ev(f"今天遇到了{kw}", ts="2026-01-15T23:30:00+08:00")))},
            {"name": "对照句 is_urgent=False", "ok": not rules.is_urgent(_ev("今天天气不错")), "detail": ""},
        ]
    return check


def check_digest(hit: Event, miss: Event, *, all_mail: bool):
    def check(rules: RuleSet) -> list[dict]:
        if all_mail:
            ok_rule = any((r.get("sources") == ["mail"] and not (r.get("contains") or [])) for r in rules.digest_rules)
            name = "digest_rules 含 mail 全部"
        else:
            ok_rule = any((r.get("sources") == ["mail"] and (r.get("contains") or [])) for r in rules.digest_rules)
            name = "digest_rules 含带关键词的 mail 规则"
        return [
            {"name": name, "ok": ok_rule, "detail": str(rules.digest_rules)},
            {"name": "命中邮件的 pre_filter 结果", "ok": rules.pre_filter(hit) == "digest",
             "detail": str(rules.pre_filter(hit))},
            {"name": "未命中邮件不受影响（非 digest）", "ok": rules.pre_filter(miss) != "digest",
             "detail": str(rules.pre_filter(miss))},
        ]
    return check


def check_ignore(hit: Event, miss: Event, *, source: str = "im"):
    def check(rules: RuleSet) -> list[dict]:
        ok_rule = any((bool(r.get("contains")) and r.get("sources") == [source]) for r in rules.ignore_rules)
        return [
            {"name": "ignore_rules 含新的 im 关键词规则", "ok": ok_rule, "detail": str(rules.ignore_rules)},
            {"name": "命中消息 → ignore", "ok": rules.pre_filter(hit) == "ignore",
             "detail": str(rules.pre_filter(hit))},
            {"name": "对照消息不命中 → 不 ignore", "ok": rules.pre_filter(miss) != "ignore",
             "detail": str(rules.pre_filter(miss))},
        ]
    return check


# ---------- 12 条改写语料（每类 3 条） ----------
CASES = [
    # 静默时段
    {"name": "quiet_1", "label": "静默时段·改写1", "utterance": "晚上 21:30 到早上 6:30 设成免打扰时段",
     "expect_ops": ["set_quiet_hours"], "checker": check_quiet("21:30", "06:30", "2026-01-15T23:00:00+08:00", "2026-01-15T10:00:00+08:00")},
    {"name": "quiet_2", "label": "静默时段·改写2", "utterance": "把静默时间改成 22:00 到 07:00",
     "expect_ops": ["set_quiet_hours"], "checker": check_quiet("22:00", "07:00", "2026-01-15T23:30:00+08:00", "2026-01-15T10:00:00+08:00")},
    {"name": "quiet_3", "label": "静默时段·改写3", "utterance": "以后 20:00 到 06:00 别打扰我",
     "expect_ops": ["set_quiet_hours"], "checker": check_quiet("20:00", "06:00", "2026-01-15T22:00:00+08:00", "2026-01-15T12:00:00+08:00")},
    # 紧急词
    {"name": "urgent_1", "label": "紧急词·改写1", "utterance": "把「断网」加入紧急关键词",
     "expect_ops": ["add_urgent_keywords"], "checker": check_urgent("断网")},
    {"name": "urgent_2", "label": "紧急词·改写2", "utterance": "「支付失败」也算紧急词，记得立刻提醒我",
     "expect_ops": ["add_urgent_keywords"], "checker": check_urgent("支付失败")},
    {"name": "urgent_3", "label": "紧急词·改写3", "utterance": "把「失联」加进紧急关键词，出现就提醒我",
     "expect_ops": ["add_urgent_keywords"], "checker": check_urgent("失联")},
    # 邮件汇总
    {"name": "digest_1", "label": "邮件汇总·改写1", "utterance": "邮件不用提醒我，直接进汇总就行",
     "expect_ops": ["add_digest"], "checker": check_digest(
         _ev("客户询价：Q2 订单交期确认", source="mail", kind="email"),
         _ev("客户询价：Q2 订单交期确认", source="im"), all_mail=True)},
    {"name": "digest_2", "label": "邮件汇总·改写2", "utterance": "把所有邮件都放到摘要里，别提醒",
     "expect_ops": ["add_digest"], "checker": check_digest(
         _ev("客户询价：Q2 订单交期确认", source="mail", kind="email"),
         _ev("客户询价：Q2 订单交期确认", source="im"), all_mail=True)},
    {"name": "digest_3", "label": "邮件汇总·改写3", "utterance": "带「发票」的邮件别提醒我，归到汇总",
     "expect_ops": ["add_digest"], "checker": check_digest(
         _ev("电子发票已开具：订单 20260115-0922，金额 ¥328.00", source="mail", kind="email"),
         _ev("客户询价：Q2 订单交期确认", source="mail", kind="email"), all_mail=False)},
    # 群消息忽略
    {"name": "ignore_1", "label": "群消息忽略·改写1", "utterance": "群里带「接龙」的消息都屏蔽掉",
     "expect_ops": ["add_ignore"], "checker": check_ignore(
         _ev("接龙团购：下午茶报名"), _ev("下午的会改到 15:30 了"))},
    {"name": "ignore_2", "label": "群消息忽略·改写2", "utterance": "聊天里发「砍价」链接的直接忽略",
     "expect_ops": ["add_ignore"], "checker": check_ignore(
         _ev("帮忙砍价一下，谢谢"), _ev("下午的会改到 15:30 了"))},
    {"name": "ignore_3", "label": "群消息忽略·改写3", "utterance": "以后带「问卷」的邮件全部忽略",
     "expect_ops": ["add_ignore"], "checker": check_ignore(
         _ev("帮忙填一下这份问卷，谢谢", source="mail", kind="email"),
         _ev("客户询价：Q2 订单交期确认", source="mail", kind="email"), source="mail")},
]


async def main() -> int:
    client = create_client("openai")
    gateway = LLMGateway(client, max_concurrency=1)
    results = []
    for case in CASES:
        rules = RuleSet.load(ROOT / "config" / "rules.json")
        agent = ChatAgent(gateway, rules)
        reply = await agent.handle(case["utterance"], priority=CHAT_PRIORITY)
        ops = agent.last_ops
        dropped = agent.last_dropped_ops
        raw_ops = parse_chat_output(agent.last_raw).ops
        op_names = [op.get("op") for op in ops]
        checks = case["checker"](rules)
        ops_ok = reply.ok and op_names == case["expect_ops"]
        case_ok = ops_ok and all(c["ok"] for c in checks)
        results.append({
            "name": case["name"], "label": case["label"], "utterance": case["utterance"],
            "expect_ops": case["expect_ops"], "raw_ops": raw_ops, "parsed_ops": ops,
            "dropped_ops": dropped, "raw": agent.last_raw, "reply_text": reply.text,
            "ops_applied": reply.ops_applied, "ops_ok": ops_ok, "checks": checks,
            "case_pass": case_ok, "latency_ms": reply.call_ms, "wait_ms": reply.wait_ms,
            "prompt_tokens": reply.prompt_tokens, "completion_tokens": reply.completion_tokens,
        })
        print(f"\n=== [{case['label']}] {case['utterance']!r}")
        print(f"  原始 ops: {raw_ops} | 守卫丢弃: {dropped}")
        print(f"  生效 ops: {ops} | 期望: {case['expect_ops']} → {'OK' if ops_ok else 'MISMATCH'}")
        print(f"  applied: {reply.ops_applied} | latency={reply.call_ms:.0f}ms tokens={reply.prompt_tokens}+{reply.completion_tokens}")
        for c in checks:
            print(f"    [{'OK' if c['ok'] else 'FAIL'}] {c['name']}" + (f" detail={c['detail']}" if not c["ok"] else ""))
        print(f"  → {'PASS' if case_ok else 'FAIL'}")

    passed = sum(1 for r in results if r["case_pass"])
    print(f"\n汇总: {passed}/{len(results)} 用例通过")
    out = ROOT / "data" / "runs" / "chat_rules_generalization.json"
    out.write_text(
        json.dumps({"model": getattr(gateway.client, "model", "?"), "results": results},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"结果已写入: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
