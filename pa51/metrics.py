"""B0 结果汇总：Token、延迟、路由准确率、关键事件召回、误提醒率。"""
from __future__ import annotations

from collections import Counter
from typing import Iterable

from .baseline import Outcome
from .llm import LLMGateway


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    k = max(0, min(len(v) - 1, int(round((len(v) - 1) * q / 100.0))))
    return float(v[k])


def summarize(outcomes: list[Outcome], gateway: LLMGateway | None = None, concurrency: int | None = None) -> dict:
    n = len(outcomes)
    prompt = sum(o.prompt_tokens for o in outcomes)
    completion = sum(o.completion_tokens for o in outcomes)
    total = prompt + completion
    waits = [o.wait_ms for o in outcomes]
    e2e = [o.wait_ms + o.call_ms for o in outcomes]
    routes = Counter(o.route for o in outcomes)

    gold_known = [o for o in outcomes if o.gold_route]
    route_acc = (sum(1 for o in gold_known if o.route == o.gold_route) / len(gold_known)) if gold_known else 0.0

    critical = [o for o in outcomes if o.gold_critical]
    non_critical = [o for o in outcomes if not o.gold_critical]
    crit_recall = (sum(1 for o in critical if o.route == "notify") / len(critical)) if critical else 0.0
    crit_lat = [o.wait_ms + o.call_ms for o in critical]
    false_notify = (sum(1 for o in non_critical if o.route == "notify") / len(non_critical)) if non_critical else 0.0
    decided = Counter(o.decided_by for o in outcomes)
    urgent_calls = decided.get("llm_urgent", 0)
    batch_events = decided.get("batch", 0)
    error_calls = decided.get("error", 0)
    if gateway is not None:
        total_llm_calls = gateway.total_calls
    else:
        total_llm_calls = decided.get("llm", 0) + urgent_calls + batch_events
    batch_calls = max(0, total_llm_calls - urgent_calls - error_calls) if batch_events else 0

    return {
        "events": n,
        "model": outcomes[0].model if outcomes else "",
        "concurrency": concurrency,
        "peak_in_flight": gateway.peak_in_flight if gateway is not None else None,
        "total_prompt_tokens": prompt,
        "total_completion_tokens": completion,
        "total_tokens": total,
        "avg_tokens_per_event": round(total / n, 1) if n else 0.0,
        "wait_ms_mean": round(sum(waits) / n, 1) if n else 0.0,
        "wait_ms_p50": round(percentile(waits, 50), 1),
        "wait_ms_p95": round(percentile(waits, 95), 1),
        "e2e_ms_p50": round(percentile(e2e, 50), 1),
        "e2e_ms_p95": round(percentile(e2e, 95), 1),
        "route_counts": {k: routes.get(k, 0) for k in ("notify", "digest", "silent", "ignore")},
        "route_accuracy": round(route_acc, 4),
        "critical_count": len(critical),
        "critical_recall": round(crit_recall, 4),
        "critical_latency_p95_ms": round(percentile(crit_lat, 95), 1) if crit_lat else 0.0,
        "false_notify_rate": round(false_notify, 4),
        "parse_failures": sum(1 for o in outcomes if not o.parse_ok),
        "llm_calls": total_llm_calls,
        "urgent_calls": urgent_calls,
        "batch_calls": batch_calls,
        "batch_events": batch_events,
        "rule_bypass": decided.get("rule", 0),
        "dedupe_bypass": decided.get("dedupe", 0),
        "threshold_notify": decided.get("threshold", 0),
        "error_calls": error_calls,
    }


def format_report(s: dict, title: str, label: str = "B0 基线") -> str:
    rc = s["route_counts"]
    return "\n".join(
        [
            f"== {label} · {title} ==",
            f"事件数: {s['events']} | 模型: {s['model']} | 并发: {s['concurrency']} | 峰值并发: {s['peak_in_flight']}",
            f"LLM 调用: {s.get('llm_calls', s['events'])}（急事直判 {s.get('urgent_calls', 0)} | 批量 {s.get('batch_calls', 0)} 批/{s.get('batch_events', 0)} 条 | 规则直判 {s.get('rule_bypass', 0)} | 去重丢弃 {s.get('dedupe_bypass', 0)} | 阈值直判 {s.get('threshold_notify', 0)} | 错误 {s.get('error_calls', 0)}）",
            f"Token: prompt={s['total_prompt_tokens']} completion={s['total_completion_tokens']} 合计={s['total_tokens']} (平均 {s['avg_tokens_per_event']}/事件)",
            f"等待延迟 ms: mean={s['wait_ms_mean']} p50={s['wait_ms_p50']} p95={s['wait_ms_p95']}",
            f"入队→出结果 ms: p50={s['e2e_ms_p50']} p95={s['e2e_ms_p95']}",
            f"路由分布: notify={rc['notify']} digest={rc['digest']} silent={rc['silent']} ignore={rc['ignore']}",
            f"路由准确率(对 gold): {s['route_accuracy'] * 100:.1f}% | 解析失败: {s['parse_failures']}",
            f"关键事件: n={s['critical_count']} 召回(notify)={s['critical_recall'] * 100:.1f}% 端到端延迟 p95={s['critical_latency_p95_ms']} ms",
            f"误提醒率(非关键被判 notify): {s['false_notify_rate'] * 100:.1f}%",
        ]
    )


def build_compare_markdown(b0: dict[str, dict], runs: dict[str, dict[str, dict]]) -> str:
    """生成 B0 vs 各版本对比 Markdown 表。

    b0  = {场景名: summary}
    runs = {"v0.2": {场景名: summary}, "v0.3": {...}}（按插入顺序展示）
    """
    labels = list(runs.keys())
    scns = sorted(s for s in b0 if all(s in r for r in runs.values()))
    arrow = "→".join(["B0"] + labels)

    def vals(s: str) -> list[dict]:
        return [b0[s]] + [runs[l][s] for l in labels]

    head = (
        f"| 场景 | 事件 | LLM 调用 ({arrow}) | Token B0 | "
        + " | ".join(f"Token {l}" for l in labels)
        + " | "
        + " | ".join(f"Token 降幅 {l}" for l in labels)
        + f" | 等待 p95 ms ({arrow}) | 关键事件延迟 p95 ms ({arrow}) | 路由准确率 ({arrow}) | 关键召回 ({arrow}) | 误提醒率 ({arrow}) |"
    )
    cols = 9 + 2 * len(labels)
    rows = [head, "|" + "---|" * cols]

    tot: dict[str, float] = {"events": 0, "b0_tok": 0, "b0_llm": 0}
    for l in labels:
        tot[f"{l}_tok"] = 0
        tot[f"{l}_llm"] = 0

    for s in scns:
        vs = vals(s)
        toks_b0 = b0[s]["total_tokens"]
        toks = [runs[l][s]["total_tokens"] for l in labels]
        reds = [((toks_b0 - t) / toks_b0 * 100.0) if toks_b0 else 0.0 for t in toks]
        llm_chain = " → ".join(str(v["llm_calls"]) for v in vs)
        wait_chain = " → ".join(str(v["wait_ms_p95"]) for v in vs)
        clat_chain = " → ".join(str(v["critical_latency_p95_ms"]) for v in vs)
        acc_chain = " → ".join(f"{v['route_accuracy'] * 100:.1f}%" for v in vs)
        rec_chain = " → ".join(f"{v['critical_recall'] * 100:.1f}%" for v in vs)
        fn_chain = " → ".join(f"{v['false_notify_rate'] * 100:.1f}%" for v in vs)
        rows.append(
            f"| {s} | {b0[s]['events']} | {llm_chain} | {toks_b0} | "
            + " | ".join(str(t) for t in toks)
            + " | "
            + " | ".join(f"{r:+.1f}%" for r in reds)
            + f" | {wait_chain} | {clat_chain} | {acc_chain} | {rec_chain} | {fn_chain} |"
        )
        tot["events"] += b0[s]["events"]
        tot["b0_tok"] += toks_b0
        tot["b0_llm"] += b0[s]["llm_calls"]
        for l, t in zip(labels, toks):
            tot[f"{l}_tok"] += t
            tot[f"{l}_llm"] += runs[l][s]["llm_calls"]

    tot_reds = [
        ((tot["b0_tok"] - tot[f"{l}_tok"]) / tot["b0_tok"] * 100.0) if tot["b0_tok"] else 0.0 for l in labels
    ]
    total_llm = " → ".join([str(int(tot["b0_llm"]))] + [str(int(tot[f"{l}_llm"])) for l in labels])
    rows.append(
        f"| **合计** | {int(tot['events'])} | {total_llm} | {int(tot['b0_tok'])} | "
        + " | ".join(str(int(tot[f"{l}_tok"])) for l in labels)
        + " | "
        + " | ".join(f"**{r:+.1f}%**" for r in tot_reds)
        + " | — | — | — | — | — |"
    )
    return "\n".join(rows)
