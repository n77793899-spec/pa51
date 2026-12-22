# -*- coding: utf-8 -*-
"""生成合成回放数据集：python scripts/gen_synthetic_replay.py"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa51.synth import generate_all  # noqa: E402


if __name__ == "__main__":
    out = ROOT / "data" / "replay"
    counts = generate_all(out)
    for name, n in counts.items():
        print(f"{name}: {n}")
    print("total:", sum(counts.values()))
