# -*- coding: utf-8 -*-
"""生成真实模型下 B0 / v0.2 / v0.3 × 四场景的 12 行明细对比表（Markdown）。

列：场景 | 版本 | 调用数 | prompt | completion | total Token | 较 B0 降幅 | 核对（PASS/FAIL，来自 verify_runs.py）
输出：data/runs/real_compare_table.md
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def verify_map() -> dict[str, str]:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_runs.py")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = ANSI_RE.sub("", res.stdout + "\n" + res.stderr)
    m: dict[str, str] = {}
    for line in out.splitlines():
        line = line.strip()
        mm = re.match(r"\[ OK \]\s+(\S+)", line)
        if mm:
            m[mm.group(1)] = "PASS"
            continue
        mm = re.match(r"\[FAIL\]\s+([^:\s]+):", line)
        if mm:
            m[mm.group(1)] = "FAIL"
    return m


def main() -> None:
    prefixes = [("B0", "b0"), ("v0.2", "v02"), ("v0.3", "v03"), ("v0.4", "v04")]
    vmap = verify_map()
    scns = sorted(
        json.loads(p.read_text(encoding="utf-8"))["scenario"]
        for p in RUNS.glob("b0_*.summary.json")
    )
    rows = [
        "| 场景 | 版本 | 调用数 | prompt | completion | total Token | 较 B0 降幅 | 核对 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    tot: dict[str, dict[str, int]] = {}
    for sc in scns:
        b0 = json.loads((RUNS / f"b0_{sc}.summary.json").read_text(encoding="utf-8"))
        for label, prefix in prefixes:
            s = json.loads((RUNS / f"{prefix}_{sc}.summary.json").read_text(encoding="utf-8"))
            stem = f"{prefix}_{sc}"
            red = "—" if label == "B0" else f"{(b0['total_tokens'] - s['total_tokens']) / b0['total_tokens'] * 100:+.1f}%"
            rows.append(
                f"| {sc} | {label} | {s['llm_calls']} | {s['total_prompt_tokens']} | "
                f"{s['total_completion_tokens']} | {s['total_tokens']} | {red} | {vmap.get(stem, '?')} |"
            )
            t = tot.setdefault(label, {"calls": 0, "prompt": 0, "comp": 0, "total": 0})
            t["calls"] += s["llm_calls"]
            t["prompt"] += s["total_prompt_tokens"]
            t["comp"] += s["total_completion_tokens"]
            t["total"] += s["total_tokens"]
    b0_total = tot["B0"]["total"]
    for label, _ in prefixes:
        t = tot[label]
        red = "—" if label == "B0" else f"{(b0_total - t['total']) / b0_total * 100:+.1f}%"
        rows.append(
            f"| **合计** | **{label}** | **{t['calls']}** | **{t['prompt']}** | **{t['comp']}** | "
            f"**{t['total']}** | **{red}** | — |"
        )
    md = "\n".join(rows)
    out = RUNS / "real_compare_table.md"
    out.write_text(md + "\n", encoding="utf-8")
    print(md)
    print(f"\n已写入: {out}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    main()
