"""批量判定 prompt 变体 A/B 实验（真实 qwen2.5-3b）。

只跑「批次」这一层：先按确定性逻辑（去重/阈值/预过滤/急事）把事件分流，
其余事件按 v0.4 相同规则攒批，再用不同 prompt 变体调真实模型，统计批次内事件的
路由准确率与误提醒数。确定性分流的事件各变体完全一致，不参与差异。

用法：
  python scripts/exp_batch_prompt.py --dry                 # 只看批次构成，不调模型
  python scripts/exp_batch_prompt.py --variants current,p1,p2
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pa51.batching import BATCH_SYSTEM_PROMPT, build_batch_messages, parse_batch_output  # noqa: E402
from pa51.context import ContextStore  # noqa: E402
from pa51.llm import LLMGateway, create_client  # noqa: E402
from pa51.replay import load_replay  # noqa: E402
from pa51.rules import RuleSet  # noqa: E402
from pa51.schema import parse_ts  # noqa: E402
from pa51.store import EventStore  # noqa: E402

DATA = ROOT / "data"
EXP_ROOT = DATA / "exp" / "batch_prompt"

# ---------------- prompt 变体 ----------------
PROMPT_P1 = (
    "你是 Personal Agent 的事件路由器。对这批事件逐条分类，拿不准就 silent："
    "notify=正在发生的紧急/风险事件，需要用户立刻知道（事故报警、宕机/崩溃/故障、安全风险、钱财损失、紧急通知、会议马上开始）；"
    "digest=不打断、可汇总（群公告/群通知、会议改期、审批/请假/待办提醒、客户询价、发票、订阅汇总、『帮我记一下/提醒我』类记录请求）；"
    "ignore=广告/营销/优惠券/拼单/秒杀/退订；"
    "silent=闲聊、表情、单字回复（收到/+1/哈哈哈）、普通系统遥测（CPU/内存/电量正常）、屏幕截图与摄像头画面摘要（除非出现明确风险）。"
    "只输出JSON：{\"notify\":[序号],\"digest\":[序号],\"ignore\":[序号],\"summary\":\"≤40字\"}"
)

PROMPT_P2 = (
    PROMPT_P1.replace("只输出JSON", "示例：\n[1] im/msg 群通知：明天上午停水 → digest\n[2] im/msg 哈哈哈哈 → silent\n"
                     "[3] sys/sys CPU 24% | 内存 48% → silent\n[4] im/noti 阈值报警：电量 12% → notify\n"
                     "[5] mail/mail 【广告】双十一优惠券 → ignore\n[6] mic/voice 提醒我下午 4 点提交周报 → digest\n"
                     "只输出JSON")
)

VARIANTS: dict[str, str] = {
    "current": BATCH_SYSTEM_PROMPT,
    "p1": PROMPT_P1,
    "p2": PROMPT_P2,
}


def build_batches(scn_path: Path, rules: RuleSet, work_dir: Path, batch_window_s: float, batch_max_events: int):
    """按 v0.4 processor 的确定性逻辑分流，返回 (batches, fixed)。fixed: [(ev, route, by)]"""
    events = load_replay(scn_path)
    store_dir = work_dir / scn_path.stem
    if store_dir.exists():
        shutil.rmtree(store_dir, ignore_errors=True)
    store = EventStore(store_dir / "events.sqlite", store_dir / "raw")
    batches: list[list] = []
    fixed: list[tuple] = []
    buf: list = []
    try:
        for ev in events:
            if not store.insert(ev):
                fixed.append((ev, "ignore", "dedupe"))
                continue
            if ev.priority_hint >= 0.9:
                fixed.append((ev, "notify", "threshold"))
                continue
            pref = rules.pre_filter(ev)
            if pref is not None:
                fixed.append((ev, pref, "rule"))
                continue
            if rules.is_urgent(ev):
                fixed.append((ev, "notify", "urgent"))
                continue
            if buf and (parse_ts(ev.ts) - parse_ts(buf[0].ts)).total_seconds() >= batch_window_s:
                batches.append(buf)
                buf = []
            buf.append(ev)
            if len(buf) >= batch_max_events:
                batches.append(buf)
                buf = []
    finally:
        store.close()
    if buf:
        batches.append(buf)
    return batches, fixed


async def run_variant(name: str, prompt: str, batches, gateway: LLMGateway) -> dict:
    ctx = ContextStore()
    rows: list[dict] = []
    for bn, batch in enumerate(batches, 1):
        sessions = list(dict.fromkeys(ev.session_id for ev in batch))
        msgs = build_batch_messages(bn, batch, ctx.describe(sessions))
        msgs[0] = {"role": "system", "content": prompt}
        res = await gateway.complete(msgs, max_tokens=200, priority=1)
        dec = parse_batch_output(res.text, len(batch))
        for i, ev in enumerate(batch, 1):
            gold = ev.meta.get("gold") or {}
            if not dec.ok:
                route = "silent"
            elif i in dec.notify:
                route = "notify"
            elif i in dec.digest:
                route = "digest"
            elif i in dec.ignore:
                route = "ignore"
            else:
                route = "silent"
            rows.append({
                "event_id": ev.event_id, "source": ev.source, "kind": ev.kind,
                "content": ev.content[:60], "gold_route": gold.get("route", ""),
                "gold_critical": bool(gold.get("is_critical", False)),
                "route": route, "decided_by": "batch", "parse_ok": dec.ok,
                "tokens": round((res.prompt_tokens + res.completion_tokens) / len(batch), 1),
            })
            ctx.observe(ev)
        ctx.apply_summary(sessions, dec.summary)
    return {"rows": rows, "calls": gateway.total_calls}


def stats(rows: list[dict]) -> dict:
    # 急事单判走另一个 prompt（ROUTER），各变体一致，这里不计入对比
    rows = [r for r in rows if r.get("decided_by") != "urgent"]
    known = [r for r in rows if r["gold_route"]]
    acc = sum(1 for r in known if r["route"] == r["gold_route"]) / len(known) if known else 0.0
    crit = [r for r in rows if r["gold_critical"]]
    rec = sum(1 for r in crit if r["route"] == "notify") / len(crit) if crit else 0.0
    noncrit = [r for r in rows if not r["gold_critical"]]
    fn = sum(1 for r in noncrit if r["route"] == "notify") / len(noncrit) if noncrit else 0.0
    fn_gold = sum(1 for r in rows if r["route"] == "notify" and r["gold_route"] != "notify")
    return {
        "n": len(rows),
        "acc": round(acc, 4),
        "critical_recall": round(rec, 4),
        "false_notify_rate": round(fn, 4),
        "false_notify_n": fn_gold,
        "parse_fail": sum(1 for r in rows if not r["parse_ok"]),
        "tokens": sum(r["tokens"] for r in rows),
    }


async def main_async(args: argparse.Namespace) -> None:
    rules = RuleSet.load(Path(args.rules))
    scns = sorted((DATA / "replay").glob("*.jsonl"))
    all_batches: dict[str, list] = {}
    fixed_all: dict[str, list] = {}
    work = DATA / "exp" / "batch_prompt" / "store"
    for sc in scns:
        batches, fixed = build_batches(sc, rules, work, args.batch_window_s, args.batch_max_events)
        all_batches[sc.stem] = batches
        fixed_all[sc.stem] = fixed
        print(f"[{sc.stem}] 批次={len(batches)}（{sum(len(b) for b in batches)} 条） 确定性分流={len(fixed)} 条")
        for i, b in enumerate(batches, 1):
            if args.dry:
                print(f"   batch#{i}: n={len(b)} ts={b[0].ts[11:16]}–{b[-1].ts[11:16]}")
    if args.dry:
        return

    variants = [v.strip() for v in args.variants.split(",") if v.strip()]
    result: dict[str, dict] = {}
    for vname in variants:
        prompt = VARIANTS[vname]
        client = create_client("openai")
        gateway = LLMGateway(client, max_concurrency=1)
        out: dict[str, dict] = {}
        for sc in scns:
            r = await run_variant(vname, prompt, all_batches[sc.stem], gateway)
            out[sc.stem] = {"stats": stats(r["rows"]), "rows": r["rows"]}
        calls = gateway.total_calls
        # 汇总：把确定性分流的事件也按固定路由并入，得到整体指标
        tot_rows: list[dict] = []
        for sc in scns:
            for ev, route, by in fixed_all[sc.stem]:
                gold = ev.meta.get("gold") or {}
                tot_rows.append({
                    "event_id": ev.event_id, "source": ev.source, "kind": ev.kind,
                    "content": ev.content[:60], "gold_route": gold.get("route", ""),
                    "gold_critical": bool(gold.get("is_critical", False)),
                    "route": route, "decided_by": by, "parse_ok": True, "tokens": 0,
                })
            tot_rows.extend(out[sc.stem]["rows"])
        overall = stats(tot_rows)
        result[vname] = {"per_scenario": {k: v["stats"] for k, v in out.items()}, "overall": overall, "calls": calls}
        print(f"\n== 变体 {vname} == calls={calls} overall={overall}")
        for sc in scns:
            s = out[sc.stem]["stats"]
            print(f"   {sc.stem:20} batch事件={s['n']:3} acc={s['acc'] * 100:5.1f}% "
                  f"误提醒={s['false_notify_n']:2} ({s['false_notify_rate'] * 100:4.1f}%) 解析失败={s['parse_fail']}")
        if args.show_fn:
            print("   误提醒明细:")
            for r in out[sc.stem]["rows"]:
                pass
            for sc in scns:
                for r in out[sc.stem]["rows"]:
                    if r["route"] == "notify" and r["gold_route"] != "notify":
                        print(f"     [{sc.stem}] {r['source']}/{r['kind']} gold={r['gold_route']} | {r['content']}")

    EXP_ROOT.mkdir(parents=True, exist_ok=True)
    out_file = EXP_ROOT / (args.tag or "result") .replace(" ", "_")
    out_file = out_file.with_suffix(".json")
    out_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已写入: {out_file}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default="current")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--show-fn", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument("--rules", default=str(ROOT / "config" / "rules.json"))
    ap.add_argument("--batch-window-s", type=float, default=300.0)
    ap.add_argument("--batch-max-events", type=int, default=25)
    args = ap.parse_args()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
