"""交叉表：v0.4 真实结果中 predicted route × gold route（按场景），检查误提醒口径。"""
from __future__ import annotations

import glob
import json
import os
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

ev: dict[str, dict] = {}
for f in glob.glob(os.path.join(DATA, "replay", "*.jsonl")):
    for line in open(f, encoding="utf-8"):
        e = json.loads(line)
        ev[e["event_id"]] = e

for f in sorted(glob.glob(os.path.join(DATA, "runs", "v04_*.events.jsonl"))):
    scn = os.path.basename(f)[4:-13]
    ct: Counter = Counter()
    gold_notify_noncrit = []
    fn_by_goldroute = 0
    fn_by_critical = 0
    for line in open(f, encoding="utf-8"):
        o = json.loads(line)
        e = ev[o["event_id"]]
        g = e["meta"]["gold"]
        ct[(g["route"], o["route"])] += 1
        if o["route"] == "notify" and g["route"] != "notify":
            fn_by_goldroute += 1
        if o["route"] == "notify" and not g["is_critical"]:
            fn_by_critical += 1
        if g["route"] == "notify" and not g["is_critical"]:
            gold_notify_noncrit.append(e["content"][:40])
    print("==", scn)
    for (gr, pr), n in sorted(ct.items(), key=lambda x: (x[0][0], x[0][1])):
        print(f"   gold={gr:7} -> pred={pr:7} : {n}")
    print(f"   误提醒(口径A: pred notify & gold_route!=notify)={fn_by_goldroute}")
    print(f"   误提醒(口径B: pred notify & !is_critical)={fn_by_critical}")
    print(f"   gold notify 但非 critical 的条数={len(gold_notify_noncrit)} {gold_notify_noncrit}")
