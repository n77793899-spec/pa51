# -*- coding: utf-8 -*-
"""探测本机 live 数据源：屏幕 / 系统 / 摄像头 / 麦克风 / faster-whisper 模型缓存。"""
from __future__ import annotations

import glob
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]

print("== screen")
try:
    from PIL import ImageGrab

    img = ImageGrab.grab()
    print("  grab ok:", img.size)
    import win32gui

    print("  foreground:", win32gui.GetWindowText(win32gui.GetForegroundWindow())[:50])
except Exception as e:  # noqa: BLE001
    print("  screen FAIL:", repr(e))

print("== system")
try:
    import psutil

    b = psutil.sensors_battery()
    print("  cpu:", psutil.cpu_percent(interval=0.2), "mem:", psutil.virtual_memory().percent,
          "battery:", None if b is None else int(b.percent))
except Exception as e:  # noqa: BLE001
    print("  system FAIL:", repr(e))

print("== camera")
try:
    import cv2

    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    opened = cap.isOpened()
    print("  opened:", opened)
    if opened:
        ok, frame = cap.read()
        print("  read ok:", ok, None if frame is None else frame.shape)
    cap.release()
except Exception as e:  # noqa: BLE001
    print("  camera FAIL:", repr(e))

print("== mic")
try:
    import sounddevice as sd

    devs = sd.query_devices()
    ins = [d for d in devs if d.get("max_input_channels", 0) > 0]
    print("  input devices:", len(ins), [d["name"][:36] for d in ins][:6])
    if ins:
        try:
            print("  default input:", sd.query_devices(kind="input")["name"][:40])
            rec = sd.rec(int(1.0 * 16000), samplerate=16000, channels=1, dtype="float32")
            sd.wait()
            import numpy as np

            print("  record 1s ok, rms =", round(float(np.sqrt((rec ** 2).mean())), 5))
        except Exception as e:  # noqa: BLE001
            print("  mic record FAIL:", repr(e))
except Exception as e:  # noqa: BLE001
    print("  mic FAIL:", repr(e))

print("== faster-whisper available models in cache")
for p in [os.path.expanduser("~/.cache/huggingface/hub"), r"D:\Cache\huggingface\hub", r"D:\Cache\hf"]:
    if os.path.isdir(p):
        hits = glob.glob(p + "/*whisper*") + glob.glob(p + "/*faster*")
        print("  ", p, "exists, whitelist hits:", hits[:6])
    else:
        print("  ", p, "not found")
