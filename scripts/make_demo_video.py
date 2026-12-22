# -*- coding: utf-8 -*-
"""生成 PA-51 口播演示视频（幻灯片 + Windows SAPI 中文配音 + ffmpeg 合成）。

产物：docs/assets/pa51-demo.mp4（1280x720，约 2.5—3 分钟）。
依赖：Windows 中文语音（System.Speech）、Pillow、ffmpeg。
说明：视频中的数字/输出片段全部取自仓库里的真实运行结果；本片是脚本生成的
「幻灯片口播版」，不是真人出镜录屏。重跑：
    python scripts/make_demo_video.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets" / "pa51-demo.mp4"
BUILD = ROOT / "dist" / "demo_video_build"

W, H = 1280, 720
BG = (13, 17, 23)
PANEL = (22, 27, 34)
FG = (230, 237, 243)
MUTED = (139, 148, 158)
CYAN = (86, 182, 255)
ORANGE = (255, 166, 87)
GREEN = (126, 231, 155)
PURPLE = (188, 140, 255)

FONTS = {
    "regular": r"C:\Windows\Fonts\msyh.ttc",
    "bold": r"C:\Windows\Fonts\msyhbd.ttc",
    "mono": r"C:\Windows\Fonts\consola.ttf",
}


def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    p = FONTS.get(kind, FONTS["regular"])
    if not Path(p).exists():
        p = r"C:\Windows\Fonts\simhei.ttf"
    return ImageFont.truetype(p, size)


def wrap(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    lines: list[str] = []
    cur = ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if draw.textlength(cur + ch, font=f) > max_w and cur:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def base_canvas(idx: int, total: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 56], fill=PANEL)
    d.text((36, 16), "PA-51 · 事件驱动 Personal Agent", font=font("bold", 20), fill=CYAN)
    d.text((W - 130, 18), f"{idx:02d} / {total:02d}", font=font("mono", 18), fill=MUTED)
    d.line([(0, 56), (W, 56)], fill=(48, 58, 70), width=1)
    return img, d


def draw_title_block(d: ImageDraw.ImageDraw, title: str, y: int = 88) -> int:
    f = font("bold", 36)
    lines = wrap(d, title, f, W - 88)
    for ln in lines:
        d.text((44, y), ln, font=f, fill=FG)
        y += 48
    d.line([(44, y + 4), (W - 44, y + 4)], fill=(48, 58, 70), width=1)
    return y + 26


def slide_title(idx: int, total: int, sc: dict) -> Path:
    img, d = base_canvas(idx, total)
    d.text((44, 150), sc["title"], font=font("bold", 46), fill=FG)
    d.text((46, 232), sc["subtitle"], font=font("regular", 24), fill=CYAN)
    y = 330
    for b in sc.get("bullets", []):
        d.ellipse([(46, y + 11), (58, y + 23)], fill=ORANGE)
        for ln in wrap(d, b, font("regular", 24), W - 120):
            d.text((74, y), ln, font=font("regular", 24), fill=FG)
            y += 36
        y += 14
    d.text((44, H - 60), "口播版演示 · 数据取自仓库真实运行结果", font=font("regular", 18), fill=MUTED)
    out = BUILD / f"slide_{idx:02d}.png"
    img.save(out)
    return out


def slide_bullets(idx: int, total: int, sc: dict) -> Path:
    img, d = base_canvas(idx, total)
    y = draw_title_block(d, sc["title"])
    for b in sc.get("bullets", []):
        d.ellipse([(50, y + 10), (62, y + 22)], fill=CYAN)
        for ln in wrap(d, b, font("regular", 23), W - 120):
            d.text((80, y), ln, font=font("regular", 23), fill=FG)
            y += 34
        y += 16
    out = BUILD / f"slide_{idx:02d}.png"
    img.save(out)
    return out


def slide_table(idx: int, total: int, sc: dict) -> Path:
    img, d = base_canvas(idx, total)
    y = draw_title_block(d, sc["title"])
    headers = sc["headers"]
    rows = sc["rows"]
    ncol = len(headers)
    widths = [0] * ncol
    f_h, f_r = font("bold", 21), font("regular", 21)
    for c in range(ncol):
        widths[c] = max([int(d.textlength(str(r[c]), font=f_r)) for r in rows] + [int(d.textlength(headers[c], font=f_h))])
    pad = 18
    total_w = min(W - 80, sum(widths) + pad * ncol + 24)
    scale = (W - 80) / total_w if total_w > W - 80 else 1.0
    col_x = [50]
    for c in range(ncol):
        col_x.append(col_x[-1] + int((widths[c] + pad) * scale))
    # header
    d.rectangle([40, y, W - 40, y + 42], fill=PANEL)
    for c, h in enumerate(headers):
        d.text((col_x[c], y + 9), h, font=f_h, fill=CYAN)
    y += 52
    for ri, r in enumerate(rows):
        if ri % 2 == 1:
            d.rectangle([40, y - 4, W - 40, y + 38], fill=(18, 23, 30))
        is_final = ri == len(rows) - 1 and sc.get("highlight_last", False)
        for c, v in enumerate(r):
            d.text((col_x[c], y + 3), str(v), font=f_r, fill=ORANGE if is_final else FG)
        y += 48
    for note in sc.get("notes", []):
        d.text((44, y + 10), note, font=font("regular", 18), fill=MUTED)
        y += 30
    out = BUILD / f"slide_{idx:02d}.png"
    img.save(out)
    return out


def slide_terminal(idx: int, total: int, sc: dict) -> Path:
    img, d = base_canvas(idx, total)
    y = draw_title_block(d, sc["title"])
    box_top = y - 4
    box_bot = H - 40
    d.rounded_rectangle([40, box_top, W - 40, box_bot], radius=10, fill=(10, 14, 19), outline=(48, 58, 70), width=1)
    d.ellipse([(56, box_top + 14), (70, box_top + 28)], fill=(255, 95, 86))
    d.ellipse([(80, box_top + 14), (94, box_top + 28)], fill=(255, 189, 46))
    d.ellipse([(104, box_top + 14), (118, box_top + 28)], fill=(39, 201, 63))
    cy = box_top + 44
    f = font("regular", 20)
    for raw in sc["lines"]:
        if isinstance(raw, tuple):
            text, style = raw
        else:
            text, style = raw, "out"
        color = {"cmd": GREEN, "out": FG, "hl": ORANGE, "dim": MUTED}.get(style, FG)
        for ln in wrap(d, text, f, W - 130):
            d.text((64, cy), ln, font=f, fill=color)
            cy += 30
        cy += 2
    out = BUILD / f"slide_{idx:02d}.png"
    img.save(out)
    return out


RENDERERS = {"title": slide_title, "bullets": slide_bullets, "table": slide_table, "terminal": slide_terminal}


SCENES = [
    {
        "kind": "title",
        "title": "PA-51 · 事件驱动 Personal Agent 骨架",
        "subtitle": "魔搭 AI 公开赛 2027 · 方向五 Personal Agent · 课题 5.1",
        "bullets": [
            "低并发本地模型（qwen2.5-3b · concurrency=1）接管多源高频信号",
            "该提醒的不漏 · 不该打扰的不吵 · 聊天永不阻塞 · Token 降低 80%+",
            "229 条回放评测基准 · 真机四源 live · 实机结果全部开源可复现",
        ],
        "narration": "这是 PA-51，一个面向低并发本地模型的事件驱动 Personal Agent 框架，对应魔搭 AI 公开赛 2027 课题 5.1。"
                     "目标一句话：多源高频信号进来，该提醒的不漏，不该打扰的不吵，聊天永不阻塞，Token 比逐条直调降低八成以上。",
    },
    {
        "kind": "table",
        "title": "回放评测基准：4 个场景 · 229 条 · 7 个关键事件",
        "headers": ["场景", "条数", "设计要点"],
        "rows": [
            ["01_daily_low", "33", "低频日常：遥测 / 闲聊 / 审批 / 阈值报警"],
            ["02_burst_storm", "117", "2 分钟 100 条刷屏 + 10 条重复审批 + 线上事故"],
            ["03_duplicate", "41", "同一 dedupe_key 审批提醒 ×30 + 磁盘报警"],
            ["04_urgent_insert", "38", "33 条噪音中夹 2 条关键事件"],
        ],
        "notes": ["7 个来源（im / mail / calendar / mic / camera / screen / system）· 每条带 meta.gold 路由标注与关键事件标记"],
        "narration": "先看评测基准。四个合成场景，一共 229 条事件，来自聊天、邮件、日历、麦克风、摄像头、屏幕和系统七个来源，"
                     "每条都带 gold 路由标注，其中 7 条是关键事件。全部用同一个本地 qwen2.5-3b 模型测试，并发只有 1。",
    },
    {
        "kind": "table",
        "title": "对比实验（真实 qwen2.5-3b · Ollama · concurrency=1）",
        "headers": ["版本", "LLM 调用", "总 Token", "路由准确率", "关键召回", "误提醒"],
        "rows": [
            ["B0 逐条直调", "229", "50,445", "19.2%", "85.7%", "59 条"],
            ["v0.2 去重+规则预过滤", "159", "34,842", "40.6%", "100%", "19 条"],
            ["v0.3 攒批+增量上下文+插队", "23", "5,670", "59.0%", "85.7%", "19 条"],
            ["v0.5 最终", "18", "7,936", "79.5%", "100%", "4 条"],
        ],
        "notes": ["总 Token 较 B0 降低 84.3%（−90.9% 的早期版本因 prompt 变长回升，仍高于 80% 门槛）"],
        "highlight_last": True,
        "narration": "这是主结果。基线 B0 每条事件调用一次模型：五万零四百四十五 Token、二百二十九次调用。"
                     "加上去重和规则预过滤，降到三万四千八百四十二。再引入攒批、增量上下文和急事插队，降到五千六百七十，"
                     "但小模型会把阈值报警降级，关键召回掉到百分之八十五点七。最终版加阈值直判和误提醒优化："
                     "七千九百三十六 Token，比基线降低百分之八十四点三；调用只有十八次；关键召回回到百分之百；"
                     "路由准确率百分之七十九点五；误提醒从五十九条降到四条。",
    },
    {
        "kind": "bullets",
        "title": "核心机制：确定性兜底 + 模型只做模糊判断",
        "bullets": [
            "① EventStore 去重 → ② 规则预过滤 → ③ priority_hint ≥ 0.9 阈值直判（0 Token、0 等待）",
            "④ 急事插队单判 priority=10 → ⑤ 其余攒批（窗口 300s / 上限 25 条）→ 一次批量判定输出全部路由",
            "⑥ 背景信号守卫：screen_caption / frame_summary / telemetry 被判 notify → 降级 silent",
            "⑦ 非急事提醒守卫：reminder / notification 被判 notify → 降级 digest",
            "⑧ Chat 规则 priority=20：自然语言改规则，立即生效、不阻塞事件流",
        ],
        "narration": "核心思路是两条腿走路：确定性机制兜底，模型只做模糊判断。重复通知直接去重；广告和静默时段直接预过滤；"
                     "优先级提示大于等于零点九的阈值报警直接提醒，零 Token、零等待；其余事件攒成一批，一次模型调用输出全部路由。"
                     "两条确定性守卫把典型误判挡在外面：屏幕、摄像头和普通遥测这类背景信号不该提醒；日历提醒和系统通知不该打断。"
                     "最后，自然语言聊天可以在运行中改规则，优先级最高，不阻塞事件流。",
    },
    {
        "kind": "terminal",
        "title": "真机四源 live：本机 20 秒实测（screen / system / camera）",
        "lines": [
            ("$ python -m pa51.cli demo-live --seconds 20 --sources screen,system,camera --llm openai --chat-at 3", "cmd"),
            ("数据源事件数: {'screen': 8, 'system': 9, 'camera': 10} | 源错误: 无", "out"),
            ("事件总数: 27 | LLM 调用: 4 | 事件侧 Token: 1572", "out"),
            ("决策分布: {'batch': 24, 'threshold': 3} | 路由分布: {'digest': 15, 'silent': 4, 'notify': 3, 'ignore': 5}", "out"),
            ("[16:59:17] system/threshold_alert → notify (threshold) priority_hint=0.90≥0.9", "hl"),
            ("[16:59:21] system/threshold_alert → notify (threshold) priority_hint=0.90≥0.9", "hl"),
            ("[16:59:26] system/threshold_alert → notify (threshold) priority_hint=0.90≥0.9", "hl"),
            ("Chat: 好的，…（已生效：紧急词追加: 崩溃） | wait=7ms call=4797ms prio=20", "cmd"),
        ],
        "narration": "再看真机演示。屏幕、系统、摄像头、麦克风四个源同时采集：屏幕记录前台窗口和画面变化，摄像头用帧差判断有没有明显变化，"
                     "系统采样 CPU、内存、电量，麦克风用 faster-whisper 本地转写。这是本机二十秒的真实输出：二十七条事件，四次模型调用，"
                     "其中三条 CPU 超过百分之九十的阈值报警被直接判定为提醒，零 Token、零等待。",
    },
    {
        "kind": "bullets",
        "title": "Chat 自然语言改规则：不阻塞 · 立即生效 · 语料泛化",
        "bullets": [
            "自然语言 → 4 类 ops：add_ignore / add_digest / add_urgent_keywords / set_quiet_hours",
            "优先级调度：Chat 等待 14,515 ms → 6,506 ms（FIFO 对照）；总耗时 16.6 s → 8.5 s",
            "规则立即生效：12 条「图片/表情」消息 0 调用直接忽略；事件侧 Token 1,107 → 1,026",
            "ops 依据守卫 sanitize_ops：丢弃无依据的幻觉 op；通用意图词守卫：意图词不能当 contains 关键词",
            "四类规则语料：基础 4/4、改写泛化 12/12 通过",
        ],
        "narration": "自然语言改规则也验证过。说一句「以后群里带图片、表情的消息直接忽略」，模型把它解析成规则操作写进同一个规则集。"
                     "优先级调度把等待时间从十四点五秒降到六点五秒；规则立即生效，后面十二条消息零调用直接忽略。"
                     "我们还测了四类基础语料和十二条改写语料：基础四比四，改写全部十二比十二通过。",
    },
    {
        "kind": "table",
        "title": "跨模型对照：qwen2.5-7b vs 3b（同一套代码 / prompt / 规则）",
        "headers": ["模型", "LLM 调用", "总 Token", "路由准确率", "关键召回", "误提醒"],
        "rows": [
            ["qwen2.5-3b:latest", "18", "7,936", "79.5%", "100%", "4 条"],
            ["qwen2.5-7b:latest", "18", "8,150", "86.5%", "100%", "1 条"],
        ],
        "notes": ["7B 的 1 条为 gold 即 notify 的口径差异（真正误判 0）；代价是 CPU 延迟约 1.6—3 倍"],
        "highlight_last": True,
        "narration": "框架不绑定某一个小模型。换成 qwen2.5-7b 后，同一套代码和规则，调用次数还是十八次，Token 八千一百五十，"
                     "准确率提升到百分之八十六点五，误提醒只有一条；代价是 CPU 延迟大约两到三倍。三 b 是低配下限，七 b 是质量档，换模型不用改代码。",
    },
    {
        "kind": "terminal",
        "title": "可复现性：测试与一致性核对",
        "lines": [
            ("$ python -m unittest discover -s tests", "cmd"),
            ("Ran 31 tests in 14.5s  OK", "hl"),
            ("$ python scripts/verify_runs.py --only real", "cmd"),
            ("核对完成：PASS=16 FAIL=0", "hl"),
            ("$ python scripts/verify_runs.py --dir data/runs_7b --only real", "cmd"),
            ("核对完成：PASS=4 FAIL=0", "hl"),
        ],
        "narration": "所有数字都来自真实模型输出，并且可以核对：31 个单元测试全部通过，16 个回放运行的一致性核对全部通过，"
                     "7B 的四个运行也全部通过。回放数据、对比实验和复现脚本都在仓库里。",
    },
    {
        "kind": "title",
        "title": "开源与互链",
        "subtitle": "GitHub：github.com/n77793899-spec/pa51",
        "bullets": [
            "魔搭社区数据集：modelscope.cn/datasets/w1234561huu/pa51-benchmark",
            "许可：MIT · 31 单元测试 · 16 + 4 运行核对 PASS",
            "实验报告：docs/experiment-report.md · 复现命令与数据全在仓库",
        ],
        "narration": "代码、实验报告、测试与复现脚本都在 GitHub 仓库；回放评测基准已经发布在魔搭社区数据集，两边互相挂了链接。MIT 开源，欢迎复现。",
    },
]


def tts(text: str, wav: Path, scratch: Path) -> None:
    txt = scratch / (wav.stem + ".txt")
    ps1 = scratch / "tts.ps1"
    txt.write_text(text, encoding="utf-8")
    ps1.write_text(
        "param([string]$Txt,[string]$Wav,[int]$Rate=1)\n"
        "Add-Type -AssemblyName System.Speech\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "$s.Rate = $Rate\n"
        "$s.SetOutputToWaveFile($Wav)\n"
        "$text = Get-Content -Raw -Encoding UTF8 -LiteralPath $Txt\n"
        "$s.Speak($text)\n"
        "$s.Dispose()\n",
        encoding="utf-8",
    )
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
         "-Txt", str(txt), "-Wav", str(wav), "-Rate", "1"],
        capture_output=True, text=True, timeout=120,
    )
    if r.returncode != 0 or not wav.exists():
        raise RuntimeError(f"TTS failed: {r.stderr[:200]}")


def wav_duration(p: Path) -> float:
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def main() -> int:
    if not shutil.which("ffmpeg"):
        print("未找到 ffmpeg")
        return 1
    BUILD.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    total = len(SCENES)
    scratch = Path(tempfile.mkdtemp(prefix="pa51_video_"))
    scene_mp4s: list[Path] = []
    for i, sc in enumerate(SCENES, 1):
        slide = RENDERERS[sc["kind"]](i, total, sc)
        wav = scratch / f"n_{i:02d}.wav"
        tts(sc["narration"], wav, scratch)
        dur = wav_duration(wav) + 0.35
        mp4 = BUILD / f"scene_{i:02d}.mp4"
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-loop", "1", "-framerate", "25", "-i", str(slide),
            "-i", str(wav),
            "-t", f"{dur:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "23",
            "-pix_fmt", "yuv420p", "-r", "25",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
            "-shortest", str(mp4),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
        if r.returncode != 0:
            print("ffmpeg scene failed:", r.stderr[:300])
            return 1
        scene_mp4s.append(mp4)
        print(f"scene {i:02d} ok  {dur:5.1f}s  {sc['title'][:30]}")
    listf = BUILD / "concat.txt"
    listf.write_text("".join(f"file '{p.as_posix()}'\n" for p in scene_mp4s), encoding="utf-8")
    r = subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listf),
         "-c", "copy", str(OUT)],
        capture_output=True, text=True, timeout=120,
    )
    if r.returncode != 0:
        print("concat failed:", r.stderr[:300])
        return 1
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,size", "-of", "default=nw=1", str(OUT)],
        capture_output=True, text=True,
    )
    print(probe.stdout.strip())
    print(f"已生成: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
