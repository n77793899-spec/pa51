"""合成回放数据集生成器（确定性、可复现、全部脱敏/虚构）。

生成 4 个场景：
  01_daily_low.jsonl     日常低频（约 30 分钟）
  02_burst_storm.jsonl   消息风暴（2 分钟内大量事件 + 关键事件混入）
  03_duplicate.jsonl     重复通知（同一 dedupe_key 反复出现）
  04_urgent_insert.jsonl 急事插队（噪音中混入 2 条关键事件）

事件 meta.gold = {"route": ..., "is_critical": bool} 仅用于评测对照。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .schema import Event

TZ = timezone(timedelta(hours=8))
REF = "synthetic"


def _ts(base: datetime, sec: float) -> str:
    return (base + timedelta(seconds=sec)).isoformat(timespec="seconds")


def _mk(
    base: datetime,
    sec: float,
    *,
    source: str,
    modality: str,
    kind: str,
    content: str,
    session_id: str,
    dedupe_key: str = "",
    priority_hint: float = 0.0,
    gold_route: str,
    critical: bool = False,
) -> dict:
    ev = Event(
        ts=_ts(base, sec),
        source=source,
        modality=modality,
        kind=kind,
        content=content,
        session_id=session_id,
        dedupe_key=dedupe_key,
        priority_hint=priority_hint,
        ref=REF,
        meta={"gold": {"route": gold_route, "is_critical": critical}, "synthetic": True},
    )
    return ev.to_dict()


def build_daily_low() -> list[dict]:
    base = datetime(2026, 1, 15, 9, 0, 0, tzinfo=TZ)
    evs: list[dict] = []
    im_pool = [
        (120, "中午吃啥？有人一起点外卖吗", "silent"),
        (260, "这周的卫生值日谁啊", "silent"),
        (380, "哈哈哈太离谱了", "silent"),
        (520, "+1", "silent"),
        (640, "下午的会改到 15:30 了，大家注意", "digest"),
        (820, "收到", "silent"),
        (980, "有谁看到我的充电器了吗", "silent"),
        (1120, "食堂今天排队好长", "silent"),
        (1280, "明天记得带电脑，别又忘了", "digest"),
        (1420, "周末一起打球吗？", "silent"),
        (1560, "@你 周报模板发我一下，谢谢", "digest"),
    ]
    for sec, content, gold in im_pool:
        evs.append(_mk(base, sec, source="im", modality="text", kind="message", content=content,
                       session_id="im:group:team", gold_route=gold))
    for sec, content, gold in [
        (240, "【广告】双十二返场，全场优惠券立即领取，退订回 T", "ignore"),
        (900, "电子发票已开具：订单 20260115-0922，金额 ¥328.00", "digest"),
        (1500, "客户询价：Q2 订单交期确认，请回复", "digest"),
    ]:
        evs.append(_mk(base, sec, source="mail", modality="text", kind="email", content=content,
                       session_id="mail:inbox", gold_route=gold))
    for sec, content, gold in [
        (300, "日历提醒：10:00 项目周会（会议室 A）", "digest"),
        (1200, "日历提醒：14:00 1v1 沟通（线上）", "digest"),
    ]:
        evs.append(_mk(base, sec, source="calendar", modality="text", kind="reminder", content=content,
                       session_id="calendar:primary", gold_route=gold))
    for sec, content, gold, hint, crit in [
        (60, "CPU 18% | 内存 46% | 电量 82%", "silent", 0.0, False),
        (420, "CPU 24% | 内存 48% | 电量 79%", "silent", 0.0, False),
        (780, "CPU 21% | 内存 47% | 电量 74%", "silent", 0.0, False),
        (1140, "CPU 30% | 内存 51% | 电量 68%", "silent", 0.0, False),
        (1380, "阈值报警：电量 12%，低于 15%，请连接电源", "notify", 0.85, True),
        (1680, "阈值报警：CPU 96%，持续 30 秒", "notify", 0.85, True),
    ]:
        kind = "threshold_alert" if crit else "telemetry"
        evs.append(_mk(base, sec, source="system", modality="metric", kind=kind, content=content,
                       session_id="system:local", priority_hint=hint, gold_route=gold, critical=crit))
    for sec, content, gold, hint in [
        (200, "嗯……这个报错怎么又出来了", "silent", 0.0),
        (700, "帮我记一下，下午要交实验报告", "digest", 0.0),
        (1000, "紧急，下午的演示提前到 13:30", "notify", 0.5),
        (1600, "放首歌吧", "silent", 0.0),
    ]:
        evs.append(_mk(base, sec, source="mic", modality="audio_transcript", kind="utterance", content=content,
                       session_id="mic:default", priority_hint=hint, gold_route=gold))
    for sec, content in [
        (330, "摄像头画面摘要：工位前无人，桌面无明显变化"),
        (1100, "摄像头画面摘要：会议室出现 4 人，投影已开启"),
        (1640, "摄像头画面摘要：有人靠近工位"),
    ]:
        evs.append(_mk(base, sec, source="camera", modality="image_caption", kind="frame_summary",
                       content=content, session_id="camera:default", gold_route="silent"))
    for sec, content in [
        (90, "屏幕截图摘要：VS Code 正在编辑 schema.py"),
        (600, "屏幕截图摘要：浏览器 - 邮箱收件箱"),
        (1300, "屏幕截图摘要：终端显示 pytest 运行中"),
        (1700, "屏幕截图摘要：浏览器 - 文档页面"),
    ]:
        evs.append(_mk(base, sec, source="screen", modality="image_caption", kind="screen_caption",
                       content=content, session_id="screen:local", gold_route="silent"))
    return sorted(evs, key=lambda d: (d["ts"], d["event_id"]))


def build_burst_storm() -> list[dict]:
    base = datetime(2026, 1, 15, 10, 0, 0, tzinfo=TZ)
    evs: list[dict] = []
    pool = [
        ("收到", "silent"),
        ("+1", "silent"),
        ("哈哈哈哈", "silent"),
        ("拼单奶茶吗？第二杯半价，优惠券点这里", "ignore"),
        ("秒杀开始了，快抢", "ignore"),
        ("这个广告真烦", "ignore"),
        ("好的我来看看", "silent"),
        ("稍等两分钟", "silent"),
        ("刚才那个链接打不开", "silent"),
        ("图片", "silent"),
        ("[表情]", "silent"),
        ("群通知：下午团建会议改到周五 16:00", "digest"),
    ]
    for i in range(100):
        content, gold = pool[i % len(pool)]
        evs.append(_mk(base, i, source="im", modality="text", kind="message", content=content,
                       session_id="im:group:team", gold_route=gold))
    # 10 条重复的审批提醒（同一 dedupe_key）：第一条 digest，其余 ignore
    for k in range(10):
        evs.append(_mk(base, 20 + k * 5, source="im", modality="text", kind="notification",
                       content="系统提醒：你有 1 条待审批的请假流程", session_id="im:hr-bot",
                       dedupe_key="im:hr-bot:leave-approval-42",
                       gold_route="digest" if k == 0 else "ignore"))
    # 5 封 newsletter
    for k in range(5):
        evs.append(_mk(base, 10 + k * 10, source="mail", modality="text", kind="email",
                       content="Newsletter 第 128 期：本周 AI 动态汇总，退订请点此", session_id="mail:inbox",
                       gold_route="ignore"))
    # 2 条关键事件混在风暴里
    evs.append(_mk(base, 45, source="im", modality="text", kind="message",
                   content="@你 线上事故！支付接口超时，马上看一下", session_id="im:group:ops",
                   priority_hint=0.95, gold_route="notify", critical=True))
    evs.append(_mk(base, 80, source="system", modality="metric", kind="threshold_alert",
                   content="阈值报警：CPU 100%，接口超时率 38%", session_id="system:local",
                   priority_hint=0.9, gold_route="notify", critical=True))
    return sorted(evs, key=lambda d: (d["ts"], d["event_id"]))


def build_duplicate() -> list[dict]:
    base = datetime(2026, 1, 15, 11, 0, 0, tzinfo=TZ)
    evs: list[dict] = []
    for k in range(30):
        evs.append(_mk(base, k * 20, source="im", modality="text", kind="notification",
                       content="系统提醒：你有 1 条待审批的请假流程", session_id="im:hr-bot",
                       dedupe_key="im:hr-bot:leave-approval-42",
                       gold_route="digest" if k == 0 else "ignore"))
    for k in range(5):
        evs.append(_mk(base, 15 + k * 100, source="im", modality="text", kind="message",
                       content="中午吃什么？", session_id="im:group:team", gold_route="silent"))
    for k in range(3):
        evs.append(_mk(base, 40 + k * 180, source="system", modality="metric", kind="telemetry",
                       content=f"CPU {20 + k * 5}% | 内存 {45 + k}% | 电量 {80 - k * 3}%",
                       session_id="system:local", gold_route="silent"))
    for k in range(2):
        evs.append(_mk(base, 70 + k * 240, source="camera", modality="image_caption", kind="frame_summary",
                       content="摄像头画面摘要：工位前无人", session_id="camera:default", gold_route="silent"))
    evs.append(_mk(base, 500, source="system", modality="metric", kind="threshold_alert",
                   content="阈值报警：磁盘剩余 3%，写入失败", session_id="system:local",
                   priority_hint=0.95, gold_route="notify", critical=True))
    return sorted(evs, key=lambda d: (d["ts"], d["event_id"]))


def build_urgent_insert() -> list[dict]:
    base = datetime(2026, 1, 15, 14, 0, 0, tzinfo=TZ)
    evs: list[dict] = []
    chats = ["下午三点评审记得带电脑", "这个 bug 谁修的", "收到", "哈哈", "午饭吃太撑了", "文档链接发群里了",
             "明天上午有空吗", "会议室换到 302", "这个需求改一下", "等会一起对一下接口", "先这样吧", "+1"]
    for i, c in enumerate(chats):
        evs.append(_mk(base, 50 + i * 90, source="im", modality="text", kind="message", content=c,
                       session_id="im:group:team", gold_route="silent"))
    for i in range(6):
        evs.append(_mk(base, 30 + i * 120, source="screen", modality="image_caption", kind="screen_caption",
                       content=f"屏幕截图摘要：浏览器 - 文档第 {i + 1} 节", session_id="screen:local",
                       gold_route="silent"))
    for i in range(6):
        evs.append(_mk(base, 40 + i * 180, source="camera", modality="image_caption", kind="frame_summary",
                       content="摄像头画面摘要：工位前无人", session_id="camera:default", gold_route="silent"))
    for i in range(6):
        evs.append(_mk(base, 20 + i * 150, source="system", modality="metric", kind="telemetry",
                       content=f"CPU {22 + i}% | 内存 {47 + i}% | 电量 {75 - i * 2}%", session_id="system:local",
                       gold_route="silent"))
    for i, c in enumerate(["【广告】限时优惠券，满 199 减 50", "Newsletter 第 129 期，退订请回复", "【广告】秒杀专场开启"]):
        evs.append(_mk(base, 100 + i * 300, source="mail", modality="text", kind="email", content=c,
                       session_id="mail:inbox", gold_route="ignore"))
    for sec, content in [(240, "日历提醒：15:00 项目评审（会议室 302）"), (600, "日历提醒：17:00 提交周报")]:
        evs.append(_mk(base, sec, source="calendar", modality="text", kind="reminder", content=content,
                       session_id="calendar:primary", gold_route="digest"))
    evs.append(_mk(base, 420, source="mic", modality="audio_transcript", kind="utterance",
                   content="提醒我下午 4 点提交周报", session_id="mic:default", gold_route="digest"))
    evs.append(_mk(base, 300, source="system", modality="metric", kind="threshold_alert",
                   content="阈值报警：磁盘剩余 3%，写入失败", session_id="system:local",
                   priority_hint=0.95, gold_route="notify", critical=True))
    evs.append(_mk(base, 700, source="im", modality="text", kind="message",
                   content="@你 线上事故：登录服务宕机，马上处理", session_id="im:group:ops",
                   priority_hint=0.95, gold_route="notify", critical=True))
    return sorted(evs, key=lambda d: (d["ts"], d["event_id"]))


SCENARIOS = {
    "01_daily_low": build_daily_low,
    "02_burst_storm": build_burst_storm,
    "03_duplicate": build_duplicate,
    "04_urgent_insert": build_urgent_insert,
}


def generate_all(out_dir: str | Path) -> dict[str, int]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for name, builder in SCENARIOS.items():
        rows = builder()
        path = out / f"{name}.jsonl"
        with path.open("w", encoding="utf-8", newline="\n") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        counts[name] = len(rows)
    return counts
