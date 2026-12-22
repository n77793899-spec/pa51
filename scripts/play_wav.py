# -*- coding: utf-8 -*-
"""播放一段 wav（用 Windows winsound），用于 live demo 的麦克风拾音测试。用法：python scripts/play_wav.py <wav> [delay_s]"""
import sys
import time
import winsound

wav = sys.argv[1]
delay = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
if delay > 0:
    time.sleep(delay)
winsound.PlaySound(wav, winsound.SND_FILENAME)
