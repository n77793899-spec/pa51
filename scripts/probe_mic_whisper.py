# -*- coding: utf-8 -*-
"""验证 MicAdapter 的真实 whisper 转写：用 Windows SAPI 生成中文语音 wav，再走 MicAdapter.capture_once。"""
from __future__ import annotations

import os
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]

WAV = ROOT / "data" / "live" / "tts_probe.wav"
WAV.parent.mkdir(parents=True, exist_ok=True)
ps = (
    "Add-Type -AssemblyName System.Speech; "
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    f"$s.SetOutputToWaveFile('{WAV}'); "
    "$s.Speak('紧急，服务器崩溃了，请马上处理'); "
    "$s.Dispose(); "
    "(Get-Item '%s').Length" % WAV
)
r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60)
print("tts rc:", r.returncode, "out:", (r.stdout or "").strip()[:80], "err:", (r.stderr or "").strip()[:120])
if not WAV.exists():
    print("TTS wav 未生成，跳过")
    raise SystemExit(1)

import numpy as np

with wave.open(str(WAV), "rb") as w:
    ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    raw = w.readframes(n)
print(f"wav: channels={ch} sampwidth={sw} rate={sr} frames={n}")
arr = np.frombuffer(raw, dtype=np.int16).astype("float32") / 32768.0
if ch > 1:
    arr = arr.reshape(-1, ch).mean(axis=1)
if sr != 16000:
    x_old = np.linspace(0, 1, len(arr), endpoint=False)
    x_new = np.linspace(0, 1, int(len(arr) * 16000 / sr), endpoint=False)
    arr = np.interp(x_new, x_old, arr).astype("float32")
print("16k samples:", len(arr), "rms:", round(float(np.sqrt((arr ** 2).mean())), 4))

os.environ.setdefault("PA51_WHISPER_DIR", r"D:\Cache\faster-whisper")
from pa51.adapters import MicAdapter  # noqa: E402

mic = MicAdapter(whisper_model="tiny")
ev = mic.capture_once(audio=arr)
print("event:", None if ev is None else (ev.ts, ev.source, ev.modality, ev.kind, ev.content))
