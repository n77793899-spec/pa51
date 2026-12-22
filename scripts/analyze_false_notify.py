"""诊断误提醒：汇总各版本真实结果指标，并列出 v0.4 误提醒（非关键事件被判 notify）的样本。"""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")


def load_events() -> dict[str, dict]:
    ev: dict[str, dict] = {}
    for f in glob.glob(os.path.join(DATA, "replay", "*.jsonl")):
        for line in open(f, encoding="utf-8"):
            e = json.loads(line)
            ev[e["event_id"]] = e
    return ev


def main() -> None:
    ev = load_events()
    for tag in ("b0", "v02", "v03", "v04"):
        for f in sorted(glob.glob(os.path.join(DATA, "runs", f"{tag}_*.summary.json"))):
            scn = os.path.basename(f).split("_", 1)[1][:-13]
            s = json.load(open(f, encoding="utf-8"))
            print(
                f"{tag:4} {scn:22} acc={s['route_accuracy'] * 100:5.1f}% rec={s['critical_recall'] * 100:5.1f}% "
                f"fn={s['false_notify_rate'] * 100:5.1f}% notify={s['route_counts']['notify']} "
                f"digest={s['route_counts']['digest']} silent={s['route_counts']['silent']} ignore={s['route_counts']['ignore']}"
            )
        print()

    show = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    for f in sorted(glob.glob(os.path.join(DATA, "runs", "v04_*.events.jsonl"))):
        scn = os.path.basename(f)[4:-13]
        n = 0
        c: Counter = Counter()
        print("==", scn)
        for line in open(f, encoding="utf-8"):
            o = json.loads(line)
            if o.get("route") == "notify" and not o.get("gold_critical"):
                n += 1
                e = ev[o["event_id"]]
                c[(e["source"], e["kind"], o.get("gold_route"), o.get("decided_by"))] += 1
                if n <= show:
                    print(
                        f"  gold={o.get('gold_route'):7} by={o.get('decided_by'):9} {e['source']:6} "
                        f"{e['kind']:14} | {e['content'][:70]}"
                    )
        print("  TOTAL false notify:", n, dict(c))


if __name__ == "__main__":
    main()
