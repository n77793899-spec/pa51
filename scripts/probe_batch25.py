# -*- coding: utf-8 -*-
"""用真实 Ollama 模型测试新版分组批量 prompt（25 条消息风暴切片）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa51.batching import build_batch_messages, parse_batch_output  # noqa: E402
from pa51.llm import OpenAICompatClient  # noqa: E402
from pa51.replay import load_replay  # noqa: E402

MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen2.5-3b:latest"
client = OpenAICompatClient(base_url="http://127.0.0.1:11434/v1", model=MODEL, api_key="", timeout=300)
evs = load_replay(ROOT / "data" / "replay" / "02_burst_storm.jsonl")
batch = evs[:25]
msgs = build_batch_messages(1, batch, "im:group:team=此前0条")
print("user prompt lines:")
print(msgs[1]["content"])
res = client.complete(msgs, max_tokens=200, temperature=0.0)
dec = parse_batch_output(res.text, len(batch))
print(f"\nlatency={res.latency_ms:.0f}ms prompt_tok={res.prompt_tokens} comp_tok={res.completion_tokens} ok={dec.ok}")
print(f"notify={sorted(dec.notify)} digest={sorted(dec.digest)} ignore={sorted(dec.ignore)} summary={dec.summary!r}")
print("raw=", res.text[:300])
