# -*- coding: utf-8 -*-
"""组装「魔搭数据集」发布目录 dist/modelscope_dataset/（可重复生成，不进入版本库）。

用法：
  python scripts/build_modelscope_dataset.py

产物（全部来自本仓库既有文件，无手改数字）：
  dist/modelscope_dataset/
    README.md                     ← docs/modelscope-dataset-card.md（含 YAML 卡头）
    LICENSE
    data/*.jsonl                  ← data/replay/ 的 4 个场景（229 条）
    schemas/schema-and-replay.md  ← docs/schema-and-replay.md
    results/                      ← 对比表、16 个 summary、Chat 规则测试、prompt A/B
脚本最后做一次隐私扫描：若产物里出现本机用户名 / 邮箱 / 密钥样式 / C 盘用户目录，直接失败。
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "dist" / "modelscope_dataset"

# (目标相对路径, 来源相对路径)
FILES: list[tuple[str, str]] = [
    ("README.md", "docs/modelscope-dataset-card.md"),
    ("LICENSE", "LICENSE"),
    ("data/01_daily_low.jsonl", "data/replay/01_daily_low.jsonl"),
    ("data/02_burst_storm.jsonl", "data/replay/02_burst_storm.jsonl"),
    ("data/03_duplicate.jsonl", "data/replay/03_duplicate.jsonl"),
    ("data/04_urgent_insert.jsonl", "data/replay/04_urgent_insert.jsonl"),
    ("schemas/schema-and-replay.md", "docs/schema-and-replay.md"),
    ("results/compare_b0_vs_v02_v03_v04.md", "data/runs/compare_b0_vs_v02_v03_v04.md"),
    ("results/real_compare_table.md", "data/runs/real_compare_table.md"),
    ("results/compare_3b_vs_7b.md", "data/runs/compare_3b_vs_7b.md"),
    ("results/chat_rules_real_test.json", "data/runs/chat_rules_real_test.json"),
    ("results/chat_rules_generalization.json", "data/runs/chat_rules_generalization.json"),
    ("results/batch_prompt_ab1.json", "data/exp/batch_prompt/ab1.json"),
]
SUMMARY_GLOBS = [
    "data/runs/b0_*.summary.json",
    "data/runs/v02_*.summary.json",
    "data/runs/v03_*.summary.json",
    "data/runs/v04_*.summary.json",
]
PRIVACY_PATTERNS = [
    ("邮箱", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("密钥样式", re.compile(r"sk-[A-Za-z0-9]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|ms-[A-Za-z0-9]{20,}")),
    ("C盘用户目录", re.compile(r"[Cc]:\\(Users|用户)\\", re.I)),
]
# 当前系统用户名从环境变量读取，不写死在仓库里
_local_user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
if _local_user:
    PRIVACY_PATTERNS.append(("本机用户名", re.compile(re.escape(_local_user), re.I)))


def main() -> int:
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)

    planned = list(FILES)
    for pattern in SUMMARY_GLOBS:
        for p in sorted(ROOT.glob(pattern)):
            planned.append((f"results/summaries/{p.name}", str(p.relative_to(ROOT)).replace("\\", "/")))
    for p in sorted(ROOT.glob("data/runs_7b/v04_*.summary.json")):
        planned.append((f"results/summaries_7b/{p.name}", str(p.relative_to(ROOT)).replace("\\", "/")))

    missing = [src for _, src in planned if not (ROOT / src).exists()]
    if missing:
        print("缺少源文件:", missing)
        return 1

    for dst, src in planned:
        target = DEST / dst
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / src, target)

    # 隐私扫描
    hits: list[str] = []
    for f in DEST.rglob("*"):
        if not f.is_file():
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, rx in PRIVACY_PATTERNS:
            for m in rx.finditer(text):
                hits.append(f"{f.relative_to(DEST)} [{label}] …{text[max(0, m.start()-20):m.end()+20]!r}…")
    if hits:
        print("隐私扫描发现问题：")
        for h in hits:
            print("  ", h)
        return 2

    files = sorted(p for p in DEST.rglob("*") if p.is_file())
    total = sum(p.stat().st_size for p in files)
    print(f"已生成: {DEST}")
    for p in files:
        print(f"  {p.stat().st_size:7d} B  {p.relative_to(DEST).as_posix()}")
    print(f"文件数: {len(files)}  总大小: {total / 1024:.1f} KB  隐私扫描: 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
