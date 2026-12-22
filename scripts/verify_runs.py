# -*- coding: utf-8 -*-
"""核对 data/runs 下所有 summary 与 events 明细是否一致。

检查项：
  - events 行数 == summary.events
  - 逐行 prompt_tokens / completion_tokens 之和 == summary 合计；prompt+completion == total
  - decided_by 计数 与 llm_calls / urgent_calls / batch_events / rule_bypass / dedupe_bypass 一致
  - 路由分布、解析失败数、模型名一致
用法：python scripts/verify_runs.py [--only real]
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _arg(name: str, default: str) -> str:
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


RUNS = Path(_arg("--dir", str(ROOT / "data" / "runs")))
ONLY_REAL = "--only" in sys.argv and "real" in sys.argv


def check_one(prefix: str) -> tuple[int, int]:
    passed = failed = 0
    for sp in sorted(RUNS.glob(f"{prefix}_*.summary.json")):
        s = json.loads(sp.read_text(encoding="utf-8"))
        if ONLY_REAL and s.get("model") == "mock-router-v0":
            continue
        stem = sp.name[: -len(".summary.json")]
        ep = RUNS / f"{stem}.events.jsonl"
        errs: list[str] = []
        if not ep.exists():
            print(f"[FAIL] {stem}: 缺少 {ep.name}")
            failed += 1
            continue
        rows = [json.loads(line) for line in ep.read_text(encoding="utf-8").splitlines() if line.strip()]
        decided = Counter(r["decided_by"] for r in rows)
        routes = Counter(r["route"] for r in rows)
        prompt = sum(r["prompt_tokens"] for r in rows)
        comp = sum(r["completion_tokens"] for r in rows)
        models = {r["model"] for r in rows}

        if len(rows) != s["events"]:
            errs.append(f"events {len(rows)} != {s['events']}")
        if prompt != s["total_prompt_tokens"]:
            errs.append(f"prompt {prompt} != {s['total_prompt_tokens']}")
        if comp != s["total_completion_tokens"]:
            errs.append(f"completion {comp} != {s['total_completion_tokens']}")
        if prompt + comp != s["total_tokens"]:
            errs.append(f"prompt+completion {prompt + comp} != total {s['total_tokens']}")
        if models != {s["model"]}:
            errs.append(f"models {models} != {s['model']}")
        # Token 分摊/归属合理性：规则直判/去重/阈值直判的行必须 0 Token；进过 LLM 的行必须有 Token
        bad_bypass = [r for r in rows if r["decided_by"] in ("rule", "dedupe", "threshold") and (r["prompt_tokens"] or r["completion_tokens"])]
        if bad_bypass:
            errs.append(f"bypass 行仍带 token: {len(bad_bypass)}")
        bad_llm = [r for r in rows if r["decided_by"] in ("llm", "llm_urgent", "batch") and r["prompt_tokens"] <= 0]
        if bad_llm:
            errs.append(f"LLM 行 token 缺失: {len(bad_llm)}")
        llm_rows = [r for r in rows if r["decided_by"] in ("llm", "llm_urgent", "batch")]
        bypass_rows = [r for r in rows if r["decided_by"] in ("rule", "dedupe", "threshold")]
        llm_tokens = sum(r["prompt_tokens"] + r["completion_tokens"] for r in llm_rows)
        if sum(1 for r in rows if not r["parse_ok"]) != s["parse_failures"]:
            errs.append("parse_failures 不一致")
        for k in ("notify", "digest", "silent", "ignore"):
            if routes.get(k, 0) != s["route_counts"].get(k, 0):
                errs.append(f"route {k} {routes.get(k, 0)} != {s['route_counts'].get(k, 0)}")

        if prefix == "b0":
            if len(rows) != s["llm_calls"]:
                errs.append(f"b0 llm_calls {len(rows)} != {s['llm_calls']}")
            if decided.get("llm", 0) + decided.get("error", 0) != s["llm_calls"]:
                errs.append(f"b0 decided {dict(decided)} 与 llm_calls={s['llm_calls']} 不一致")
        elif prefix == "v02":
            if decided.get("llm", 0) + decided.get("error", 0) != s["llm_calls"]:
                errs.append(f"v02 decided {dict(decided)} 与 llm_calls={s['llm_calls']} 不一致")
            if decided.get("rule", 0) != s["rule_bypass"]:
                errs.append("rule_bypass 不一致")
            if decided.get("dedupe", 0) != s["dedupe_bypass"]:
                errs.append("dedupe_bypass 不一致")
        else:  # v03 / v04
            urgent = decided.get("llm_urgent", 0)
            batch_events = decided.get("batch", 0)
            threshold = decided.get("threshold", 0)
            if urgent != s["urgent_calls"]:
                errs.append(f"urgent_calls {urgent} != {s['urgent_calls']}")
            if batch_events != s["batch_events"]:
                errs.append(f"batch_events {batch_events} != {s['batch_events']}")
            if threshold != s.get("threshold_notify", 0):
                errs.append(f"threshold_notify {threshold} != {s.get('threshold_notify', 0)}")
            if s["llm_calls"] != s["urgent_calls"] + s["batch_calls"] + s["error_calls"]:
                errs.append(
                    f"llm_calls {s['llm_calls']} != urgent {s['urgent_calls']} + batch_calls {s['batch_calls']} + error {s['error_calls']}"
                )
            if urgent + s["batch_calls"] + decided.get("error", 0) != s["llm_calls"]:
                errs.append("v03 调用数分解不一致")
            if decided.get("rule", 0) != s["rule_bypass"] or decided.get("dedupe", 0) != s["dedupe_bypass"]:
                errs.append("rule/dedupe bypass 不一致")

        if errs:
            failed += 1
            print(f"[FAIL] {stem}: " + "; ".join(errs))
        else:
            passed += 1
            print(
                f"[ OK ] {stem:<28} events={len(rows):<3} calls={s['llm_calls']:<3} "
                f"tokens={s['total_tokens']}({prompt}+{comp}) model={s['model']} "
                f"llm_rows={len(llm_rows)}(tok={llm_tokens}) bypass_rows={len(bypass_rows)}(tok=0)"
            )
    return passed, failed


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    p = f = 0
    for prefix in ("b0", "v02", "v03", "v04"):
        a, b = check_one(prefix)
        p += a
        f += b
    print(f"\n核对完成：PASS={p} FAIL={f}")
    sys.exit(1 if f else 0)
