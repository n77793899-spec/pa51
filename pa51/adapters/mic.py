"""mic 适配器：麦克风录音 → faster-whisper 本地转写（外部硬件信号）。"""
from __future__ import annotations

import os
import threading
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

from ..schema import Event
from .base import BaseAdapter, wait_or_stop


class MicAdapter(BaseAdapter):
    source = "mic"
    modality = "audio_transcript"
    live_supported = True

    def __init__(
        self,
        recorder: Callable[[], Any] | None = None,
        transcriber: Callable[[Any], str] | None = None,
        whisper_model: str = "tiny",
        sample_rate: int = 16000,
        chunk_s: float = 3.0,
        silence_rms: float = 0.002,
        download_root: str | None = None,
        device: int | str | None = None,
    ) -> None:
        self._recorder = recorder
        self._transcriber = transcriber
        self.whisper_model = whisper_model
        self.sample_rate = sample_rate
        self.chunk_s = chunk_s
        self.silence_rms = silence_rms
        self.download_root = download_root or os.environ.get("PA51_WHISPER_DIR") or None
        dev = device if device is not None else (os.environ.get("PA51_MIC_DEVICE") or None)
        if isinstance(dev, str) and dev.isdigit():
            dev = int(dev)
        self.device: int | str | None = dev
        self._whisper = None
        self._transcribe_fn: Callable[[Any], str] | None = None

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        d = super().normalize(raw)
        d.setdefault("kind", "utterance")
        d.setdefault("session_id", "mic:default")
        return d

    def _record(self) -> Any:
        if self._recorder is not None:
            return self._recorder()
        import sounddevice as sd

        kwargs: dict[str, Any] = {}
        if self.device is not None:
            kwargs["device"] = self.device
        audio = sd.rec(
            int(self.chunk_s * self.sample_rate),
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            **kwargs,
        )
        sd.wait()
        return audio.reshape(-1)

    def _get_transcriber(self) -> Callable[[Any], str]:
        if self._transcriber is not None:
            return self._transcriber
        if self._transcribe_fn is None:
            from faster_whisper import WhisperModel

            kwargs: dict[str, Any] = {"device": "cpu", "compute_type": "int8"}
            if self.download_root:
                kwargs["download_root"] = self.download_root
            self._whisper = WhisperModel(self.whisper_model, **kwargs)
            model = self._whisper

            def _transcribe(audio: Any) -> str:
                segments, _info = model.transcribe(
                    audio, language="zh", beam_size=1, vad_filter=True,
                    initial_prompt="以下是普通话的简体中文句子。",
                )
                return "".join(seg.text for seg in segments).strip()

            self._transcribe_fn = _transcribe
        return self._transcribe_fn

    def capture_once(self, audio: Any = None, transcriber: Callable[[Any], str] | None = None) -> Event | None:
        """录一段音频（或接收外部音频数组）；静音返回 None；否则转写成语音事件。"""
        import numpy as np

        if audio is None:
            audio = self._record()
        arr = np.asarray(audio, dtype="float32").reshape(-1)
        rms = float(np.sqrt(np.mean(arr ** 2))) if arr.size else 0.0
        if rms < self.silence_rms:
            return None
        trans = transcriber or self._get_transcriber()
        text = (trans(arr) or "").strip()
        if not text:
            return None
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        return Event(
            ts=now,
            source="mic",
            modality="audio_transcript",
            kind="utterance",
            content=f"语音：{text}"[:200],
            session_id="mic:default",
            dedupe_key=f"mic:live:{now}",
            ref="live",
            meta={"rms": round(rms, 4), "text": text[:200], "whisper": self.whisper_model},
        )

    def live(
        self, *, stop: threading.Event | None = None, interval_s: float | None = None, max_events: int | None = None
    ) -> Iterator[Event]:
        iv = 0.2 if interval_s is None else interval_s
        transcriber = self._transcriber
        n = 0
        while stop is None or not stop.is_set():
            ev = self.capture_once(transcriber=transcriber)
            if ev is not None:
                yield ev
                n += 1
                if max_events is not None and n >= max_events:
                    break
            if wait_or_stop(stop, iv):
                break
