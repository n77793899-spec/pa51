# -*- coding: utf-8 -*-
"""用真实 Ollama 模型各测一次单事件路由与批量路由，检查延迟、token 与 JSON 是否可解析。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa51.batching import build_batch_messages, parse_batch_output  # noqa: E402
from pa51.llm import OpenAICompatClient, build_router_messages, parse_router_output  # noqa: E402
from pa51.replay import load_replay  # noqa: E402

MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen2.5-3b:latest"
BASE = "http://127.0.0.1:11434/v1"
evs = load_replay(ROOT / "data" / "replay" / "01_daily_low.jsonl")
client = OpenAICompatClient(base_url=BASE, model=MODEL, api_key="", timeout=300, name="ollama")

print("== 单事件 ×2 ==")
for ev in evs[2:4]:
    res = client.complete(build_router_messages(ev), max_tokens=160, temperature=0.0)
    route, urg, reason, ok = parse_router_output(res.text)
    print(f"[{ev.source}/{ev.kind}] {ev.content[:28]!r}")
    print(f"  latency={res.latency_ms:.0f}ms prompt_tok={res.prompt_tokens} comp_tok={res.completion_tokens} ok={ok} -> {route}/{urg} {reason}")
    print(f"  raw={res.text[:160]!r}")

print("\n== 批量 ×10 条 ==")
batch = evs[5:15]
msgs = build_batch_messages(1, batch, "im:group:team=此前4条")
res = client.complete(msgs, max_tokens=200, temperature=0.0)
dec = parse_batch_output(res.text, len(batch))
print(f"latency={res.latency_ms:.0f}ms prompt_tok={res.prompt_tokens} comp_tok={res.completion_tokens} ok={dec.ok}")
print(f"notify={sorted(dec.notify)} digest={sorted(dec.digest)} ignore={sorted(dec.ignore)} summary={dec.summary!r}")
print("items:")
for i, ev in enumerate(batch, 1):
    print(f"  [{i}] {ev.source}/{ev.kind} {ev.content[:46]}")
print(f"raw={res.text[:300]!r}")
