# -*- coding: utf-8 -*-
"""排查麦克风：边播放 TTS 语音边逐个输入设备录音，比较 rms 看哪个设备能拾到声音。"""
from __future__ import annotations

import sys
import threading
import time
import wave

import numpy as np
import sounddevice as sd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]

WAV = r"D:\Projects\pa51\data\live\tts_probe.wav"

devs = sd.query_devices()
inputs = [(i, d["name"]) for i, d in enumerate(devs) if d.get("max_input_channels", 0) > 0]
seen = set()
picked = []
for i, name in inputs:
    key = name[:24]
    if key in seen:
        continue
    seen.add(key)
    picked.append((i, name))
    if len(picked) >= 5:
        break
print("picked devices:", picked)

import winsound


def play() -> None:
    time.sleep(0.3)
    winsound.PlaySound(WAV, winsound.SND_FILENAME)


for idx, name in picked:
    t = threading.Thread(target=play, daemon=True)
    t.start()
    try:
        rec = sd.rec(int(2.6 * 16000), samplerate=16000, channels=1, dtype="float32", device=idx)
        sd.wait()
        rms = float(np.sqrt((rec ** 2).mean()))
        print(f"  [{idx}] {name[:44]!r} rms={rms:.5f}")
    except Exception as e:  # noqa: BLE001
        print(f"  [{idx}] {name[:44]!r} FAIL {e}")
    time.sleep(0.4)
