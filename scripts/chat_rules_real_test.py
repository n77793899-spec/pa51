# -*- coding: utf-8 -*-
"""用真实 LLM 验证 Chat 规则定制四类语料：ops 解析是否正确 + 规则是否即时生效。

用法（先设好 PA51_LLM_* 环境变量）：
  python scripts/chat_rules_real_test.py
结果同时写入 data/runs/chat_rules_real_test.json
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
    return Event(ts=ts, source=source, modality=modality, kind=kind, content=content, priority_hint=priority_hint)


def check_quiet(rules: RuleSet) -> list[dict]:
    return [
        {"name": "quiet_hours=22:00–08:00", "ok": rules.quiet_hours == {"start": "22:00", "end": "08:00"},
         "detail": str(rules.quiet_hours)},
        {"name": "23:30 普通消息 → silent", "ok": rules.pre_filter(_ev("群里闲聊两句", ts="2026-01-15T23:30:00+08:00")) == "silent",
         "detail": str(rules.pre_filter(_ev("群里闲聊两句", ts="2026-01-15T23:30:00+08:00")))},
        {"name": "07:30 普通消息 → silent", "ok": rules.pre_filter(_ev("早安", ts="2026-01-16T07:30:00+08:00")) == "silent",
         "detail": str(rules.pre_filter(_ev("早安", ts="2026-01-16T07:30:00+08:00")))},
        {"name": "10:00 普通消息 → 不拦截", "ok": rules.pre_filter(_ev("群里闲聊两句")) is None,
         "detail": str(rules.pre_filter(_ev("群里闲聊两句")))},
        {"name": "23:30 报警（紧急）→ 不静默", "ok": rules.pre_filter(_ev("服务器报警了", ts="2026-01-15T23:30:00+08:00")) is None,
         "detail": str(rules.pre_filter(_ev("服务器报警了", ts="2026-01-15T23:30:00+08:00")))},
    ]


def check_urgent(rules: RuleSet) -> list[dict]:
    return [
        {"name": "「崩溃」进入 urgent_keywords（原配置里没有）", "ok": "崩溃" in rules.urgent_keywords, "detail": str(rules.urgent_keywords)},
        {"name": "is_urgent(支付服务崩溃了)=True", "ok": rules.is_urgent(_ev("支付服务崩溃了")), "detail": ""},
        {"name": "深夜「崩溃」不被静默", "ok": rules.pre_filter(_ev("支付服务崩溃了", ts="2026-01-15T23:30:00+08:00")) is None,
         "detail": str(rules.pre_filter(_ev("支付服务崩溃了", ts="2026-01-15T23:30:00+08:00")))},
        {"name": "对照句 is_urgent=False", "ok": not rules.is_urgent(_ev("今天天气不错")), "detail": ""},
    ]


def check_mail_digest(rules: RuleSet) -> list[dict]:
    mail = _ev("客户询价：Q2 订单交期确认", source="mail", kind="email")
    im = _ev("客户询价：Q2 订单交期确认")
    return [
        {"name": "digest_rules 含 mail 来源", "ok": any(
            (r.get("sources") == ["mail"] and not r.get("contains")) for r in rules.digest_rules),
         "detail": str(rules.digest_rules)},
        {"name": "邮件事件 → digest", "ok": rules.pre_filter(mail) == "digest", "detail": str(rules.pre_filter(mail))},
        {"name": "同内容 im 事件不受影响", "ok": rules.pre_filter(im) is None, "detail": str(rules.pre_filter(im))},
        {"name": "quiet_hours 未被误改（仍 23:00–07:00）",
         "ok": rules.quiet_hours == {"start": "23:00", "end": "07:00"}, "detail": str(rules.quiet_hours)},
    ]


def check_ignore(rules: RuleSet) -> list[dict]:
    return [
        {"name": "im「图片」→ ignore", "ok": rules.pre_filter(_ev("图片")) == "ignore", "detail": str(rules.pre_filter(_ev("图片")))},
        {"name": "im「[表情]」→ ignore", "ok": rules.pre_filter(_ev("[表情]")) == "ignore", "detail": str(rules.pre_filter(_ev("[表情]")))},
        {"name": "对照 im 文本不命中", "ok": rules.pre_filter(_ev("下午的会改到 15:30 了")) is None,
         "detail": str(rules.pre_filter(_ev("下午的会改到 15:30 了")))},
    ]


CASES = [
    {"name": "quiet_hours", "label": "静默时段", "utterance": "晚上 22:00 到早上 8:00 设成静默时段，别打扰我",
     "expect_ops": ["set_quiet_hours"], "checker": check_quiet},
    {"name": "urgent_keywords", "label": "紧急词", "utterance": "把「崩溃」加进紧急关键词，这种事立刻提醒我",
     "expect_ops": ["add_urgent_keywords"], "checker": check_urgent},
    {"name": "mail_digest", "label": "邮件汇总", "utterance": "邮件先别提醒我，都放到汇总里",
     "expect_ops": ["add_digest"], "checker": check_mail_digest},
    {"name": "ignore", "label": "群消息忽略（复测）", "utterance": "以后群里带「图片」「表情」的消息直接忽略",
     "expect_ops": ["add_ignore"], "checker": check_ignore},
]


async def main() -> int:
    model = sys.argv[1] if len(sys.argv) > 1 else None
    client = create_client("openai")
    if model:
        client.model = model
    gateway = LLMGateway(client, max_concurrency=1)
    results = []
    all_ok = True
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
        all_ok = all_ok and case_ok
        results.append(
            {
                "name": case["name"], "label": case["label"], "utterance": case["utterance"],
                "expect_ops": case["expect_ops"], "raw_ops": raw_ops, "parsed_ops": ops,
                "dropped_ops": dropped, "raw": agent.last_raw,
                "reply_text": reply.text, "ops_applied": reply.ops_applied, "ops_ok": ops_ok,
                "checks": checks, "case_pass": case_ok,
                "latency_ms": reply.call_ms, "wait_ms": reply.wait_ms,
                "prompt_tokens": reply.prompt_tokens, "completion_tokens": reply.completion_tokens,
            }
        )
        print(f"\n=== [{case['label']}] {case['utterance']!r}")
        print(f"  模型原始 ops: {raw_ops}")
        if dropped:
            print(f"  守卫丢弃(无依据): {dropped}")
        print(f"  生效 ops: {ops}")
        print(f"  期望 ops: {case['expect_ops']} → {'OK' if ops_ok else 'MISMATCH'}")
        print(f"  reply: {reply.text}")
        print(f"  applied: {reply.ops_applied} | latency={reply.call_ms:.0f}ms "
              f"tokens={reply.prompt_tokens}+{reply.completion_tokens}")
        for c in checks:
            print(f"    [{'OK' if c['ok'] else 'FAIL'}] {c['name']}" + (f"  detail={c['detail']}" if not c["ok"] else ""))
        print(f"  → 用例结果: {'PASS' if case_ok else 'FAIL'}")

    passed = sum(1 for r in results if r["case_pass"])
    print(f"\n汇总: {passed}/{len(results)} 用例通过")
    out = ROOT / "data" / "runs" / "chat_rules_real_test.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    model_name = getattr(gateway.client, "model", "?")
    out.write_text(
        json.dumps({"model": model_name, "results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"结果已写入: {out}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
