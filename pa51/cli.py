"""命令行入口：

  python -m pa51.cli gen-replay [--out data/replay]
  python -m pa51.cli validate data/replay/02_burst_storm.jsonl [...]
  python -m pa51.cli run-b0 --scenario data/replay/02_burst_storm.jsonl --llm mock --concurrency 1
  python -m pa51.cli run-b0 --all --llm mock --concurrency 1
  python -m pa51.cli run-v02 --all --llm mock --concurrency 1
  python -m pa51.cli compare
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

from .baseline import run_baseline_b0, save_outcomes
from .llm import LLMGateway, create_client
from .metrics import build_compare_markdown, format_report, summarize
from .pipeline_v02 import run_pipeline_v02
from .pipeline_v03 import run_pipeline_v03
from .pipeline_v04 import run_pipeline_v04
from .replay import load_replay
from .rules import RuleSet
from .schema import validate_event_dict
from .store import EventStore
from .synth import generate_all

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPLAY_DIR = PROJECT_ROOT / "data" / "replay"
DEFAULT_RUNS_DIR = PROJECT_ROOT / "data" / "runs"


def cmd_gen_replay(args: argparse.Namespace) -> None:
    counts = generate_all(args.out)
    for name, n in counts.items():
        print(f"生成 {Path(args.out) / (name + '.jsonl')}: {n} 条")
    print(f"合计 {sum(counts.values())} 条")


def cmd_validate(args: argparse.Namespace) -> None:
    total = 0
    bad = 0
    for raw_path in args.paths:
        path = Path(raw_path)
        sources: Counter[str] = Counter()
        gold: Counter[str] = Counter()
        errors: list[str] = []
        with path.open("r", encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                total += 1
                try:
                    d = json.loads(line)
                except json.JSONDecodeError as e:
                    errors.append(f"{path.name}:{lineno} JSON 错误: {e}")
                    bad += 1
                    continue
                errs = validate_event_dict(d)
                if errs:
                    errors.append(f"{path.name}:{lineno} {errs[0]}")
                    bad += 1
                    continue
                sources[d["source"]] += 1
                gold[(d.get("meta") or {}).get("gold", {}).get("route", "?")] += 1
        print(f"[validate] {path.name}: sources={dict(sources)} gold={dict(gold)} errors={len(errors)}")
        for e in errors[:5]:
            print("  -", e)
    print(f"[validate] 合计 {total} 条，非法 {bad} 条")
    if bad:
        sys.exit(1)


def cmd_run_b0(args: argparse.Namespace) -> None:
    if args.all:
        scenarios = sorted(Path(args.replay_dir).glob("*.jsonl"))
    else:
        scenarios = [Path(p) for p in args.scenario]
    if not scenarios:
        print("没有可运行的场景：用 --scenario <文件> 或 --all", file=sys.stderr)
        sys.exit(2)
    out_dir = Path(args.out) if args.out else DEFAULT_RUNS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    for sc in scenarios:
        client = create_client(args.llm)
        gateway = LLMGateway(client, max_concurrency=args.concurrency)
        outcomes = asyncio.run(run_baseline_b0(sc, gateway, speed=args.speed))
        summary = summarize(outcomes, gateway=gateway, concurrency=args.concurrency)
        summary["scenario"] = sc.stem
        print(format_report(summary, sc.stem))
        print()
        save_outcomes(outcomes, out_dir / f"b0_{sc.stem}.events.jsonl")
        (out_dir / f"b0_{sc.stem}.summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(f"明细与汇总已写入: {out_dir}")


def cmd_run_v02(args: argparse.Namespace) -> None:
    if args.all:
        scenarios = sorted(Path(args.replay_dir).glob("*.jsonl"))
    else:
        scenarios = [Path(p) for p in args.scenario]
    if not scenarios:
        print("没有可运行的场景：用 --scenario <文件> 或 --all", file=sys.stderr)
        sys.exit(2)
    out_dir = Path(args.out) if args.out else DEFAULT_RUNS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    rules = RuleSet.load(args.rules)
    for sc in scenarios:
        # 每个场景用全新的 EventStore，保证对比可复现
        store_dir = out_dir / f"v02_{sc.stem}_store"
        if store_dir.exists():
            shutil.rmtree(store_dir, ignore_errors=True)
        store = EventStore(store_dir / "events.sqlite", store_dir / "raw")
        client = create_client(args.llm)
        gateway = LLMGateway(client, max_concurrency=args.concurrency)
        try:
            outcomes = asyncio.run(run_pipeline_v02(sc, gateway, rules, store, speed=args.speed))
            dup_counts = store.duplicate_counts()
        finally:
            store.close()
        summary = summarize(outcomes, gateway=gateway, concurrency=args.concurrency)
        summary["scenario"] = sc.stem
        summary["duplicate_events"] = sum(dup_counts.values())
        print(format_report(summary, sc.stem, label="v0.2 去重+规则预过滤"))
        print()
        save_outcomes(outcomes, out_dir / f"v02_{sc.stem}.events.jsonl")
        (out_dir / f"v02_{sc.stem}.summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(f"明细与汇总已写入: {out_dir}")


def cmd_run_v03(args: argparse.Namespace) -> None:
    if args.all:
        scenarios = sorted(Path(args.replay_dir).glob("*.jsonl"))
    else:
        scenarios = [Path(p) for p in args.scenario]
    if not scenarios:
        print("没有可运行的场景：用 --scenario <文件> 或 --all", file=sys.stderr)
        sys.exit(2)
    out_dir = Path(args.out) if args.out else DEFAULT_RUNS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    rules = RuleSet.load(args.rules)
    for sc in scenarios:
        store_dir = out_dir / f"v03_{sc.stem}_store"
        if store_dir.exists():
            shutil.rmtree(store_dir, ignore_errors=True)
        store = EventStore(store_dir / "events.sqlite", store_dir / "raw")
        client = create_client(args.llm)
        gateway = LLMGateway(client, max_concurrency=args.concurrency)
        try:
            outcomes = asyncio.run(
                run_pipeline_v03(
                    sc, gateway, rules, store,
                    batch_window_s=args.batch_window_s,
                    batch_max_events=args.batch_max_events,
                    speed=args.speed,
                )
            )
            dup_counts = store.duplicate_counts()
        finally:
            store.close()
        summary = summarize(outcomes, gateway=gateway, concurrency=args.concurrency)
        summary["scenario"] = sc.stem
        summary["duplicate_events"] = sum(dup_counts.values())
        summary["batch_window_s"] = args.batch_window_s
        summary["batch_max_events"] = args.batch_max_events
        print(format_report(summary, sc.stem, label="v0.3 聚合+增量上下文+批量+插队"))
        print()
        save_outcomes(outcomes, out_dir / f"v03_{sc.stem}.events.jsonl")
        (out_dir / f"v03_{sc.stem}.summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(f"明细与汇总已写入: {out_dir}")


def cmd_run_v04(args: argparse.Namespace) -> None:
    if args.all:
        scenarios = sorted(Path(args.replay_dir).glob("*.jsonl"))
    else:
        scenarios = [Path(p) for p in args.scenario]
    if not scenarios:
        print("没有可运行的场景：用 --scenario <文件> 或 --all", file=sys.stderr)
        sys.exit(2)
    out_dir = Path(args.out) if args.out else DEFAULT_RUNS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    rules = RuleSet.load(args.rules)
    for sc in scenarios:
        store_dir = out_dir / f"v04_{sc.stem}_store"
        if store_dir.exists():
            shutil.rmtree(store_dir, ignore_errors=True)
        store = EventStore(store_dir / "events.sqlite", store_dir / "raw")
        client = create_client(args.llm)
        gateway = LLMGateway(client, max_concurrency=args.concurrency)
        try:
            outcomes = asyncio.run(
                run_pipeline_v04(
                    sc, gateway, rules, store,
                    batch_window_s=args.batch_window_s,
                    batch_max_events=args.batch_max_events,
                    speed=args.speed,
                    deterministic_hint=args.threshold_hint,
                )
            )
            dup_counts = store.duplicate_counts()
        finally:
            store.close()
        summary = summarize(outcomes, gateway=gateway, concurrency=args.concurrency)
        summary["scenario"] = sc.stem
        summary["duplicate_events"] = sum(dup_counts.values())
        summary["batch_window_s"] = args.batch_window_s
        summary["batch_max_events"] = args.batch_max_events
        summary["threshold_hint"] = args.threshold_hint
        print(format_report(summary, sc.stem, label="v0.4 阈值直判+聚合+批量+插队"))
        print()
        save_outcomes(outcomes, out_dir / f"v04_{sc.stem}.events.jsonl")
        (out_dir / f"v04_{sc.stem}.summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(f"明细与汇总已写入: {out_dir}")


def cmd_demo_chat(args: argparse.Namespace) -> None:
    from .chat_demo import format_demo_report, run_chat_demo

    res = asyncio.run(run_chat_demo(llm=args.llm, delay_s=args.delay, effect_speed=args.effect_speed))
    print(format_demo_report(res))
    out = Path(args.out) if args.out else (DEFAULT_RUNS_DIR / f"chat_demo_{args.llm}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已写入: {out}")


def cmd_demo_live(args: argparse.Namespace) -> None:
    from .live import format_live_report, run_live_demo

    sources = tuple(s.strip() for s in args.sources.split(",") if s.strip())
    chat_schedule = [(args.chat_at, args.chat_text)] if args.chat_at is not None and args.chat_text else None
    res = asyncio.run(
        run_live_demo(
            seconds=args.seconds,
            sources=sources,
            llm=args.llm,
            chat_schedule=chat_schedule,
            batch_window_s=args.batch_window_s,
            batch_max_events=args.batch_max_events,
            out_dir=args.out_dir,
        )
    )
    print(format_live_report(res))


def _load_summaries(directory: str | Path, prefix: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in sorted(Path(directory).glob(f"{prefix}_*.summary.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        out[str(d.get("scenario", p.stem))] = d
    return out


def cmd_compare(args: argparse.Namespace) -> None:
    b0 = _load_summaries(args.b0_dir, "b0")
    runs: dict[str, dict[str, dict]] = {}
    for label, prefix in (("v0.2", "v02"), ("v0.3", "v03"), ("v0.4", "v04")):
        d = _load_summaries(args.runs_dir, prefix)
        if d:
            runs[label] = d
    if not b0 or not runs:
        print(f"缺少汇总文件：b0={len(b0)} runs={list(runs)}（先跑 run-b0 / run-v02 / run-v03 / run-v04）", file=sys.stderr)
        sys.exit(2)
    md = build_compare_markdown(b0, runs)
    print(md)
    out = Path(args.out) if args.out else (DEFAULT_RUNS_DIR / "compare_b0_vs_v02_v03_v04.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md + "\n", encoding="utf-8")
    print(f"\n对比表已写入: {out}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pa51", description="PA-51 事件驱动 Personal Agent · B0 基线骨架")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gen-replay", help="生成合成回放数据集")
    g.add_argument("--out", default=str(DEFAULT_REPLAY_DIR))
    g.set_defaults(func=cmd_gen_replay)

    v = sub.add_parser("validate", help="校验回放 JSONL 事件合法性")
    v.add_argument("paths", nargs="+")
    v.set_defaults(func=cmd_validate)

    r = sub.add_parser("run-b0", help="运行 B0 基线（每条事件直调一次 LLM）")
    r.add_argument("--scenario", nargs="*", default=[], help="一个或多个回放 JSONL")
    r.add_argument("--all", action="store_true", help="运行 data/replay 下全部场景")
    r.add_argument("--replay-dir", default=str(DEFAULT_REPLAY_DIR))
    r.add_argument("--llm", default="mock", choices=["mock", "openai"])
    r.add_argument("--concurrency", type=int, default=1, help="LLM 并发上限（课题限定 1~2）")
    r.add_argument("--speed", type=float, default=0.0, help="回放倍速：0=全速，1=实时")
    r.add_argument("--out", default=None, help="结果输出目录（默认 data/runs）")
    r.set_defaults(func=cmd_run_b0)

    w = sub.add_parser("run-v02", help="运行 v0.2 主线（EventStore 去重 + RuleSet 预过滤 + LLM 兜底）")
    w.add_argument("--scenario", nargs="*", default=[], help="一个或多个回放 JSONL")
    w.add_argument("--all", action="store_true", help="运行 data/replay 下全部场景")
    w.add_argument("--replay-dir", default=str(DEFAULT_REPLAY_DIR))
    w.add_argument("--rules", default=str(PROJECT_ROOT / "config" / "rules.json"))
    w.add_argument("--llm", default="mock", choices=["mock", "openai"])
    w.add_argument("--concurrency", type=int, default=1)
    w.add_argument("--speed", type=float, default=0.0)
    w.add_argument("--out", default=None)
    w.set_defaults(func=cmd_run_v02)

    w3 = sub.add_parser("run-v03", help="运行 v0.3 主线（去重 + 规则预过滤 + 聚合攒批 + 增量上下文 + 批量判定 + 急事插队）")
    w3.add_argument("--scenario", nargs="*", default=[])
    w3.add_argument("--all", action="store_true")
    w3.add_argument("--replay-dir", default=str(DEFAULT_REPLAY_DIR))
    w3.add_argument("--rules", default=str(PROJECT_ROOT / "config" / "rules.json"))
    w3.add_argument("--llm", default="mock", choices=["mock", "openai"])
    w3.add_argument("--concurrency", type=int, default=1)
    w3.add_argument("--speed", type=float, default=0.0)
    w3.add_argument("--batch-window-s", type=float, default=300.0, help="批量窗口（模拟秒）：距批首超过该时长即冲刷")
    w3.add_argument("--batch-max-events", type=int, default=25, help="单批最多事件数")
    w3.add_argument("--out", default=None)
    w3.set_defaults(func=cmd_run_v03)

    w4 = sub.add_parser("run-v04", help="运行 v0.4 主线（v0.3 + priority_hint≥阈值的阈值报警确定性 notify）")
    w4.add_argument("--scenario", nargs="*", default=[])
    w4.add_argument("--all", action="store_true")
    w4.add_argument("--replay-dir", default=str(DEFAULT_REPLAY_DIR))
    w4.add_argument("--rules", default=str(PROJECT_ROOT / "config" / "rules.json"))
    w4.add_argument("--llm", default="mock", choices=["mock", "openai"])
    w4.add_argument("--concurrency", type=int, default=1)
    w4.add_argument("--speed", type=float, default=0.0)
    w4.add_argument("--batch-window-s", type=float, default=300.0)
    w4.add_argument("--batch-max-events", type=int, default=25)
    w4.add_argument("--threshold-hint", type=float, default=0.9, help="priority_hint≥该值直接确定性 notify（默认 0.9）")
    w4.add_argument("--out", default=None)
    w4.set_defaults(func=cmd_run_v04)

    d = sub.add_parser("demo-chat", help="Chat 自然语言定制规则 + 非阻塞 Chat 验证 demo")
    d.add_argument("--llm", default="mock", choices=["mock", "openai"])
    d.add_argument("--delay", type=float, default=0.15, help="mock 模式单次 LLM 延迟（秒），默认 0.15")
    d.add_argument("--effect-speed", type=float, default=30.0, help="规则即时生效验证的回放倍速，默认 30")
    d.add_argument("--out", default=None)
    d.set_defaults(func=cmd_demo_chat)

    lv = sub.add_parser("demo-live", help="真机 live 演示：屏幕/系统/摄像头/麦克风 → v0.4 处理器")
    lv.add_argument("--seconds", type=float, default=20.0)
    lv.add_argument("--sources", default="screen,system,camera,mic")
    lv.add_argument("--llm", default="openai", choices=["mock", "openai"])
    lv.add_argument("--batch-window-s", type=float, default=12.0)
    lv.add_argument("--batch-max-events", type=int, default=8)
    lv.add_argument("--chat-at", type=float, default=None, help="第几秒注入一条 Chat")
    lv.add_argument("--chat-text", default=None)
    lv.add_argument("--out-dir", default=None)
    lv.set_defaults(func=cmd_demo_live)

    c = sub.add_parser("compare", help="生成 B0 vs v0.2 / v0.3 / v0.4 对比表（Markdown）")
    c.add_argument("--b0-dir", default=str(DEFAULT_RUNS_DIR))
    c.add_argument("--runs-dir", default=str(DEFAULT_RUNS_DIR))
    c.add_argument("--out", default=None)
    c.set_defaults(func=cmd_compare)
    return p


def main(argv: list[str] | None = None) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
