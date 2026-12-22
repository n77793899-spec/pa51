# -*- coding: utf-8 -*-
"""跨模型对照表：同版本（v0.4/v0.5 最终）在 qwen2.5-3b 与 qwen2.5-7b 上的四场景指标。

读取：
  data/runs/v04_*.summary.json        （3B，179... 默认目录）
  data/runs_7b/v04_*.summary.json     （7B）
输出：data/runs/compare_3b_vs_7b.md
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data" / "runs"
BIG = ROOT / "data" / "runs_7b"
SCNS = ["01_daily_low", "02_burst_storm", "03_duplicate", "04_urgent_insert"]


def load(d: Path) -> dict[str, dict]:
    out = {}
    for s in SCNS:
        p = d / f"v04_{s}.summary.json"
        if p.exists():
            out[s] = json.loads(p.read_text(encoding="utf-8"))
    return out


def fn_abs(d: Path, s: str, summary: dict) -> int:
    ep = d / f"v04_{s}.events.jsonl"
    if ep.exists():
        rows = [json.loads(l) for l in ep.read_text(encoding="utf-8").splitlines() if l.strip()]
        return sum(1 for r in rows if r["route"] == "notify" and not r.get("gold_critical"))
    noncrit = summary["events"] - summary["critical_count"]
    return round(summary["false_notify_rate"] * noncrit)


def main() -> None:
    a, b = load(BASE), load(BIG)
    if not b:
        print("缺少 7B 结果（data/runs_7b/v04_*.summary.json）")
        return
    lines = [
        "| 场景 | 模型 | LLM 调用 | 总 Token | 路由准确率 | 关键召回 | 误提醒率 | 误提醒条数* | 等待 p95 ms | 关键延迟 p95 ms |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    tot = {"3b": [0, 0, 0, 0, 0], "7b": [0, 0, 0, 0, 0]}  # tokens, calls, crit_ok, crit_n, noncrit_notify, noncrit_n
    for s in SCNS:
        for label, data_dir, d in (("qwen2.5-3b", BASE, a), ("qwen2.5-7b", BIG, b)):
            r = d.get(s)
            if not r:
                continue
            # 误提醒条数*：非关键被判 notify 的绝对值（优先从 events 明细精确计数）
            n = fn_abs(data_dir, s, r)
            lines.append(
                f"| {s} | {label} | {r['llm_calls']} | {r['total_tokens']} | {r['route_accuracy'] * 100:.1f}% | "
                f"{r['critical_recall'] * 100:.0f}% | {r['false_notify_rate'] * 100:.1f}% | {n} | "
                f"{r['wait_ms_p95']:.0f} | {r['critical_latency_p95_ms']:.0f} |"
            )
            key = "3b" if label.endswith("3b") else "7b"
            tot[key][0] += r["total_tokens"]
            tot[key][1] += r["llm_calls"]
            tot[key][2] += round(r["critical_recall"] * r["critical_count"])
            tot[key][3] += r["critical_count"]
            tot[key][4] += n
    for label, key in (("qwen2.5-3b", "3b"), ("qwen2.5-7b", "7b")):
        t = tot[key]
        n_events = sum(x["events"] for x in (a if key == "3b" else b).values())
        noncrit = n_events - t[3]
        lines.append(
            f"| **合计** | **{label}** | **{t[1]}** | **{t[0]}** | — | **{t[2]}/{t[3]}** | "
            f"**{t[4] / noncrit * 100:.1f}%** | **{t[4]}** | — | — |"
        )
    md = "\n".join(lines)
    print(md)
    out = BASE / "compare_3b_vs_7b.md"
    out.write_text(md + "\n", encoding="utf-8")
    print(f"\n已写入: {out}")


if __name__ == "__main__":
    main()
