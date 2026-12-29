# -*- coding: utf-8 -*-
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from pa51.adapters import ADAPTERS, all_adapters, get_adapter
from pa51.baseline import run_baseline_b0
from pa51.llm import LLMGateway, MockChatClient, parse_router_output
from pa51.metrics import summarize
from pa51.replay import load_replay
from pa51.rules import RuleSet
from pa51.schema import Event, estimate_tokens, validate_event_dict
from pa51.store import EventStore
from pa51.synth import generate_all


def _has(mod: str) -> bool:
    """探测可选依赖是否可用。

    核心链路（回放 / B0 基线 / 流水线 / 规则）零第三方依赖，任何平台都能跑；
    只有 live 适配器的 3 个单测需要 numpy / Pillow / opencv（见 requirements.txt）。
    测试自己声明前置条件，缺依赖时明确 skip，而不是让 CI 报 ImportError。
    """
    try:
        __import__(mod)
    except Exception:  # noqa: BLE001
        return False
    return True


HAS_NUMPY = _has("numpy")
HAS_PIL = _has("PIL")
HAS_CV2 = _has("cv2")
HAS_PSUTIL = _has("psutil")


def _sample_event(**over):
    base = {
        "ts": "2026-01-15T09:00:00+08:00",
        "source": "im",
        "modality": "text",
        "kind": "message",
        "content": "下午的会改到 15:30 了",
        "session_id": "im:group:team",
    }
    base.update(over)
    return base


class TestSchema(unittest.TestCase):
    def test_roundtrip(self):
        ev = Event.from_dict(_sample_event())
        d = ev.to_dict()
        self.assertTrue(d["event_id"].startswith("evt_"))
        self.assertGreater(d["tokens_est"], 0)
        ev2 = Event.from_dict(d)
        self.assertEqual(ev, ev2)

    def test_errors(self):
        self.assertTrue(validate_event_dict(_sample_event(source="wechat")))
        self.assertTrue(validate_event_dict(_sample_event(modality="video")))
        self.assertTrue(validate_event_dict(_sample_event(ts="2026-01-15T09:00:00")))  # 无时区
        self.assertTrue(validate_event_dict(_sample_event(content="  ")))
        self.assertTrue(validate_event_dict(_sample_event(priority_hint=1.5)))
        self.assertTrue(validate_event_dict({**_sample_event(), "unknown": 1}))
        self.assertEqual(validate_event_dict(_sample_event()), [])

    def test_token_estimate(self):
        self.assertGreater(estimate_tokens("你好世界"), 0)
        self.assertEqual(estimate_tokens(""), 0)


class TestStore(unittest.TestCase):
    def test_dedupe(self):
        with tempfile.TemporaryDirectory() as td:
            store = EventStore(Path(td) / "pa.sqlite", Path(td) / "raw")
            e1 = Event.from_dict(_sample_event(dedupe_key="k1"))
            e2 = Event.from_dict(_sample_event(dedupe_key="k1", ts="2026-01-15T09:01:00+08:00"))
            e3 = Event.from_dict(_sample_event(dedupe_key="k2", content="另一条消息"))
            self.assertTrue(store.insert(e1))
            self.assertFalse(store.insert(e2))
            self.assertTrue(store.insert(e3))
            self.assertEqual(store.count_events(), 2)
            self.assertEqual(store.duplicate_counts(), {"k1": 2})
            self.assertEqual(len(store.list_events()), 2)
            self.assertTrue(list((Path(td) / "raw").glob("raw_20260115.jsonl")))
            store.close()


class TestAdapters(unittest.TestCase):
    def test_registry(self):
        self.assertEqual(sorted(ADAPTERS), ["camera", "im", "mic", "screen", "system"])
        self.assertEqual(len(all_adapters()), 5)

    def test_iter_replay_filters(self):
        with tempfile.TemporaryDirectory() as td:
            generate_all(td)
            im_events = list(get_adapter("im").iter_replay(Path(td) / "01_daily_low.jsonl"))
            self.assertEqual(len(im_events), 11)
            self.assertTrue(all(e.source == "im" and e.modality == "text" and e.kind == "message" for e in im_events))
            sys_events = list(get_adapter("system").iter_replay(Path(td) / "01_daily_low.jsonl"))
            self.assertEqual(len(sys_events), 6)
            self.assertEqual(sum(1 for e in sys_events if e.kind == "threshold_alert"), 2)
            mic_events = list(get_adapter("mic").iter_replay(Path(td) / "01_daily_low.jsonl"))
            self.assertTrue(all(e.modality == "audio_transcript" for e in mic_events))


class TestSynth(unittest.TestCase):
    def test_generate_and_validate(self):
        with tempfile.TemporaryDirectory() as td:
            counts = generate_all(td)
            self.assertEqual(sum(counts.values()), sum(len(load_replay(Path(td) / f"{n}.jsonl")) for n in counts))
            self.assertEqual(counts["02_burst_storm"], 117)
            crit = [e for p in Path(td).glob("*.jsonl") for e in load_replay(p) if e.meta.get("gold", {}).get("is_critical")]
            self.assertGreaterEqual(len(crit), 5)


class TestRules(unittest.TestCase):
    def test_prefilter(self):
        rs = RuleSet(
            quiet_hours={"start": "23:00", "end": "07:00"},
            urgent_keywords=["报警"],
            ignore_rules=[{"sources": ["im"], "contains": ["广告"], "route": "ignore"}],
            digest_every_min=120,
        )
        ad = Event.from_dict(_sample_event(content="广告：优惠券"))
        self.assertEqual(rs.pre_filter(ad), "ignore")
        night = Event.from_dict(_sample_event(ts="2026-01-15T23:30:00+08:00", content="普通消息"))
        self.assertEqual(rs.pre_filter(night), "silent")
        urgent_night = Event.from_dict(_sample_event(ts="2026-01-15T23:30:00+08:00", content="磁盘报警"))
        self.assertIsNone(rs.pre_filter(urgent_night))


class TestBaselineB0(unittest.TestCase):
    def test_parse_router_output(self):
        self.assertEqual(parse_router_output('{"route":"notify","urgency":0.9,"reason":"急"}')[:2], ("notify", 0.9))
        self.assertFalse(parse_router_output("not json")[3])
        route, _, _, ok = parse_router_output('```json\n{"route":"bad","urgency":0.2}\n```')
        self.assertEqual(route, "silent")
        self.assertFalse(ok)

    def test_run_b0_mock(self):
        with tempfile.TemporaryDirectory() as td:
            generate_all(td)
            gateway = LLMGateway(MockChatClient(), max_concurrency=1)

            async def _go():
                return await run_baseline_b0(Path(td) / "02_burst_storm.jsonl", gateway)

            outcomes = asyncio.run(_go())
            self.assertEqual(len(outcomes), 117)
            self.assertEqual(gateway.peak_in_flight, 1)
            s = summarize(outcomes, gateway=gateway, concurrency=1)
            self.assertGreater(s["total_tokens"], 0)
            self.assertEqual(s["critical_count"], 2)
            self.assertEqual(s["critical_recall"], 1.0)  # 两条关键事件都含紧急词
            self.assertGreaterEqual(s["wait_ms_p95"], 0.0)
            self.assertEqual(s["parse_failures"], 0)

    def test_real_llm_mode_requires_env(self):
        # openai 模式在无服务时不会在构造时报错（只有调用时失败），这里只验证构造
        from pa51.llm import create_client
        c = create_client("openai")
        self.assertTrue(c.base_url.endswith("/v1"))


class TestPipelineV02(unittest.TestCase):
    def test_burst_storm_v02(self):
        from pa51.pipeline_v02 import run_pipeline_v02
        from pa51.rules import RuleSet
        from pa51.store import EventStore

        root = Path(__file__).resolve().parents[1]
        rules = RuleSet.load(root / "config" / "rules.json")
        with tempfile.TemporaryDirectory() as td:
            generate_all(Path(td) / "replay")
            store = EventStore(Path(td) / "events.sqlite", Path(td) / "raw")
            gateway = LLMGateway(MockChatClient(), max_concurrency=1)

            async def _go():
                return await run_pipeline_v02(
                    Path(td) / "replay" / "02_burst_storm.jsonl", gateway, rules, store
                )

            outcomes = asyncio.run(_go())
            dup_counts = store.duplicate_counts()
            store.close()

        self.assertEqual(len(outcomes), 117)
        s = summarize(outcomes, gateway=gateway, concurrency=1)
        self.assertEqual(s["dedupe_bypass"], 9)   # 10 条同 dedupe_key，只留第 1 条
        self.assertEqual(s["rule_bypass"], 30)    # 25 条 im 广告 + 5 封 newsletter
        self.assertEqual(s["llm_calls"], 78)
        self.assertEqual(s["critical_recall"], 1.0)
        self.assertEqual(s["route_accuracy"], 1.0)
        self.assertEqual(dup_counts, {"im:hr-bot:leave-approval-42": 10})
        # 78 次 LLM 调用明显少于 B0 的 117 次
        self.assertLess(s["total_tokens"], 18913)

    def test_v02_silent_events_do_not_call_llm(self):
        from pa51.pipeline_v02 import run_pipeline_v02
        from pa51.rules import RuleSet
        from pa51.store import EventStore

        rules = RuleSet(quiet_hours={"start": "23:00", "end": "07:00"}, urgent_keywords=["报警"], ignore_rules=[])
        with tempfile.TemporaryDirectory() as td:
            replay = Path(td) / "s.jsonl"
            ev = Event.from_dict(_sample_event(ts="2026-01-15T23:30:00+08:00", content="普通消息"))
            replay.write_text(json.dumps(ev.to_dict(), ensure_ascii=False) + "\n", encoding="utf-8")
            store = EventStore(Path(td) / "e.sqlite", Path(td) / "raw")
            gateway = LLMGateway(MockChatClient(), max_concurrency=1)

            async def _go():
                return await run_pipeline_v02(replay, gateway, rules, store)

            outcomes = asyncio.run(_go())
            store.close()
        self.assertEqual(outcomes[0].route, "silent")
        self.assertEqual(outcomes[0].decided_by, "rule")
        self.assertEqual(gateway.total_calls, 0)


class TestBatchingAndPriority(unittest.TestCase):
    def test_batch_prompt_and_parse(self):
        from pa51.batching import build_batch_messages, parse_batch_output

        evs = [
            Event.from_dict(_sample_event(content="紧急：磁盘写满报警", ts="2026-01-15T09:00:00+08:00")),
            Event.from_dict(_sample_event(content="下午的会议改到 15:30", ts="2026-01-15T09:00:01+08:00")),
            Event.from_dict(_sample_event(content="收到", ts="2026-01-15T09:00:02+08:00")),
        ]
        msgs = build_batch_messages(1, evs, "im:group:team=此前3条")
        self.assertIn("上下文: im:group:team=此前3条", msgs[1]["content"])
        self.assertIn("[1] im/msg 紧急：磁盘写满报警", msgs[1]["content"])
        res = MockChatClient().complete(msgs)
        dec = parse_batch_output(res.text, 3)
        self.assertTrue(dec.ok)
        self.assertEqual(dec.notify, {1})
        self.assertIn(2, dec.digest)
        self.assertEqual(parse_batch_output("no json here", 3).ok, False)

    def test_batch_groups_identical_events(self):
        from pa51.batching import build_batch_messages, parse_batch_output

        evs = [Event.from_dict(_sample_event(content="收到", ts=f"2026-01-15T09:00:0{i}+08:00")) for i in range(3)]
        evs.append(Event.from_dict(_sample_event(content="好的", ts="2026-01-15T09:00:09+08:00")))
        msgs = build_batch_messages(1, evs)
        user = msgs[1]["content"]
        self.assertIn("[1,2,3] im/msg 收到 ×3", user)
        self.assertIn("[4] im/msg 好的", user)
        dec = parse_batch_output(MockChatClient().complete(msgs).text, 4)
        self.assertTrue(dec.ok)
        self.assertEqual(dec.notify | dec.digest | dec.ignore, set())  # 全是 silent

    def test_priority_gateway_preempts(self):
        from pa51.llm import ChatResult
        import time as _t

        class _SlowClient:
            name = "slow"
            model = "slow-v0"

            def __init__(self):
                self.started = []

            def complete(self, messages, *, max_tokens=160, temperature=0.0):
                self.started.append(messages[-1]["content"])
                _t.sleep(0.05)
                return ChatResult(text="{}", prompt_tokens=1, completion_tokens=1, latency_ms=50.0, model="slow-v0")

        async def _go():
            gw = LLMGateway(_SlowClient(), max_concurrency=1)

            async def call(tag, prio):
                await gw.complete([{"role": "user", "content": tag}], priority=prio)

            t1 = asyncio.create_task(call("low1", 1))
            await asyncio.sleep(0.01)
            t2 = asyncio.create_task(call("low2", 1))
            await asyncio.sleep(0.01)
            t3 = asyncio.create_task(call("high", 10))
            await asyncio.gather(t1, t2, t3)
            return gw.client.started, gw.order_log

        started, order = asyncio.run(_go())
        self.assertEqual(started, ["low1", "high", "low2"])
        self.assertEqual(order, [1, 10, 1])


class TestPipelineV03(unittest.TestCase):
    def test_four_scenarios_reduce_tokens_by_80_percent(self):
        from pa51.pipeline_v03 import run_pipeline_v03
        from pa51.rules import RuleSet
        from pa51.store import EventStore

        root = Path(__file__).resolve().parents[1]
        rules = RuleSet.load(root / "config" / "rules.json")
        with tempfile.TemporaryDirectory() as td:
            generate_all(Path(td) / "replay")
            scenarios = sorted((Path(td) / "replay").glob("*.jsonl"))

            async def _go():
                totals = {"b0": 0, "v03": 0, "b0_calls": 0, "v03_calls": 0}
                per = {}
                for sc in scenarios:
                    gw0 = LLMGateway(MockChatClient(), max_concurrency=1)
                    o0 = await run_baseline_b0(sc, gw0)
                    s0 = summarize(o0, gateway=gw0, concurrency=1)
                    store = EventStore(Path(td) / f"s_{sc.stem}.sqlite", Path(td) / "raw")
                    gw3 = LLMGateway(MockChatClient(), max_concurrency=1)
                    try:
                        o3 = await run_pipeline_v03(sc, gw3, rules, store)
                    finally:
                        store.close()
                    s3 = summarize(o3, gateway=gw3, concurrency=1)
                    per[sc.stem] = (s0, s3)
                    totals["b0"] += s0["total_tokens"]
                    totals["v03"] += s3["total_tokens"]
                    totals["b0_calls"] += s0["llm_calls"]
                    totals["v03_calls"] += s3["llm_calls"]
                    self.assertEqual(s3["critical_recall"], 1.0, sc.stem)
                    self.assertEqual(s3["parse_failures"], 0, sc.stem)
                return totals, per

            totals, per = asyncio.run(_go())

        self.assertLessEqual(totals["v03"], totals["b0"] * 0.20, f"未达 80% 降幅: {totals}")
        self.assertLess(totals["v03_calls"], totals["b0_calls"] * 0.35)
        self.assertGreaterEqual(per["03_duplicate"][1]["dedupe_bypass"], 29)


class TestPipelineV04(unittest.TestCase):
    def test_threshold_notify_immune_to_bad_model(self):
        from pa51.llm import ChatResult
        from pa51.pipeline_v04 import run_pipeline_v04
        from pa51.rules import RuleSet
        from pa51.store import EventStore

        class _AlwaysDigestClient:
            name = "bad"
            model = "bad-model"

            def __init__(self):
                self.calls = 0

            def complete(self, messages, *, max_tokens=160, temperature=0.0):
                self.calls += 1
                return ChatResult(
                    text='{"route":"digest","urgency":0.2,"reason":"x"}',
                    prompt_tokens=10, completion_tokens=5, latency_ms=1.0, model="bad-model",
                )

        rules = RuleSet(quiet_hours={"start": "23:00", "end": "07:00"}, urgent_keywords=[], ignore_rules=[])
        with tempfile.TemporaryDirectory() as td:
            generate_all(Path(td) / "replay")
            store = EventStore(Path(td) / "s.sqlite", Path(td) / "raw")
            bad = _AlwaysDigestClient()
            gw = LLMGateway(bad, max_concurrency=1)

            async def _go():
                return await run_pipeline_v04(Path(td) / "replay" / "02_burst_storm.jsonl", gw, rules, store)

            outcomes = asyncio.run(_go())
            store.close()

        s = summarize(outcomes, gateway=gw, concurrency=1)
        self.assertEqual(s["threshold_notify"], 2)
        self.assertEqual(s["critical_recall"], 1.0)  # 模型全判 digest 也压不住阈值直判
        self.assertEqual(s["urgent_calls"], 0)
        self.assertEqual(gw.total_calls, s["batch_calls"])  # 阈值事件不调模型
        crit = [o for o in outcomes if o.gold_critical]
        self.assertTrue(all(o.route == "notify" and o.decided_by == "threshold" for o in crit))
        self.assertTrue(all(o.prompt_tokens == 0 for o in crit))

    def test_threshold_bypasses_ignore_rule(self):
        from pa51.pipeline_v04 import run_pipeline_v04
        from pa51.rules import RuleSet
        from pa51.store import EventStore

        rules = RuleSet(ignore_rules=[{"sources": ["im"], "contains": ["广告"], "route": "ignore"}])
        with tempfile.TemporaryDirectory() as td:
            replay = Path(td) / "one.jsonl"
            ev = Event.from_dict(_sample_event(content="广告位 阈值 0.95 测试", priority_hint=0.95))
            replay.write_text(json.dumps(ev.to_dict(), ensure_ascii=False) + "\n", encoding="utf-8")
            store = EventStore(Path(td) / "e.sqlite", Path(td) / "raw")
            gw = LLMGateway(MockChatClient(), max_concurrency=1)

            async def _go():
                return await run_pipeline_v04(replay, gw, rules, store)

            outcomes = asyncio.run(_go())
            store.close()
        self.assertEqual(outcomes[0].route, "notify")
        self.assertEqual(outcomes[0].decided_by, "threshold")
        self.assertEqual(gw.total_calls, 0)

    def test_background_signal_guard_downgrades_notify(self):
        """背景信号（屏幕/摄像头/普通遥测）在批量里被判 notify 也要降级 silent；im 正常保留。"""
        from pa51.llm import ChatResult
        from pa51.pipeline_v04 import run_pipeline_v04
        from pa51.rules import RuleSet
        from pa51.store import EventStore

        class _NotifyAllBatchClient:
            name = "bad"
            model = "bad-model"

            def complete(self, messages, *, max_tokens=160, temperature=0.0):
                return ChatResult(
                    text='{"notify":[1,2,3,4],"digest":[],"ignore":[],"summary":"全部提醒"}',
                    prompt_tokens=10, completion_tokens=5, latency_ms=1.0, model="bad-model",
                )

        evs = [
            _sample_event(source="im", kind="message", content="这个先这样吧",
                          session_id="im:group:team", ts="2026-01-15T09:00:00+08:00"),
            _sample_event(source="screen", kind="screen_caption", modality="image_caption",
                          content="屏幕截图摘要：浏览器 - 文档页面", session_id="screen:local",
                          ts="2026-01-15T09:00:30+08:00"),
            _sample_event(source="camera", kind="frame_summary", modality="image_caption",
                          content="摄像头画面摘要：工位前无人", session_id="camera:default",
                          ts="2026-01-15T09:01:00+08:00"),
            _sample_event(source="system", kind="telemetry", modality="metric",
                          content="CPU 24% | 内存 48% | 电量 79%", session_id="system:local",
                          ts="2026-01-15T09:01:30+08:00"),
        ]
        rules = RuleSet(quiet_hours={"start": "23:00", "end": "07:00"}, urgent_keywords=[])
        with tempfile.TemporaryDirectory() as td:
            replay = Path(td) / "bg.jsonl"
            replay.write_text(
                "\n".join(json.dumps(Event.from_dict(e).to_dict(), ensure_ascii=False) for e in evs) + "\n",
                encoding="utf-8",
            )
            store = EventStore(Path(td) / "e.sqlite", Path(td) / "raw")
            gw = LLMGateway(_NotifyAllBatchClient(), max_concurrency=1)

            async def _go():
                return await run_pipeline_v04(replay, gw, rules, store)

            outcomes = asyncio.run(_go())
            store.close()

        by_source = {o.source: o for o in outcomes}
        self.assertEqual(by_source["im"].route, "notify")
        for src in ("screen", "camera", "system"):
            self.assertEqual(by_source[src].route, "silent", src)
            self.assertIn("背景信号守卫", by_source[src].reason)
        self.assertEqual(gw.total_calls, 1)

    def test_reminder_and_notification_guard_downgrade_to_digest(self):
        """非急事的日历提醒 / 系统通知在批量里被判 notify 时降级 digest；普通 im 消息保留 notify。"""
        from pa51.llm import ChatResult
        from pa51.pipeline_v04 import run_pipeline_v04
        from pa51.rules import RuleSet
        from pa51.store import EventStore

        class _NotifyAllBatchClient:
            name = "bad"
            model = "bad-model"

            def complete(self, messages, *, max_tokens=160, temperature=0.0):
                return ChatResult(
                    text='{"notify":[1,2,3],"digest":[],"ignore":[],"summary":"全部提醒"}',
                    prompt_tokens=10, completion_tokens=5, latency_ms=1.0, model="bad-model",
                )

        evs = [
            _sample_event(source="im", kind="message", content="这个先这样吧",
                          session_id="im:group:team", ts="2026-01-15T09:00:00+08:00"),
            _sample_event(source="calendar", kind="reminder", content="日历提醒：15:00 项目评审（会议室 302）",
                          session_id="calendar:primary", ts="2026-01-15T09:00:30+08:00"),
            _sample_event(source="im", kind="notification", content="系统提醒：你有 1 条待审批的请假流程",
                          session_id="im:hr-bot", dedupe_key="im:hr-bot:leave-42",
                          ts="2026-01-15T09:01:00+08:00"),
        ]
        rules = RuleSet(quiet_hours={"start": "23:00", "end": "07:00"}, urgent_keywords=[])
        with tempfile.TemporaryDirectory() as td:
            replay = Path(td) / "nd.jsonl"
            replay.write_text(
                "\n".join(json.dumps(Event.from_dict(e).to_dict(), ensure_ascii=False) for e in evs) + "\n",
                encoding="utf-8",
            )
            store = EventStore(Path(td) / "e.sqlite", Path(td) / "raw")
            gw = LLMGateway(_NotifyAllBatchClient(), max_concurrency=1)

            async def _go():
                return await run_pipeline_v04(replay, gw, rules, store)

            outcomes = asyncio.run(_go())
            store.close()

        by_kind = {o.kind: o for o in outcomes}
        self.assertEqual(by_kind["message"].route, "notify")
        for kind in ("reminder", "notification"):
            self.assertEqual(by_kind[kind].route, "digest", kind)
            self.assertIn("非急事提醒守卫", by_kind[kind].reason)
        self.assertEqual(gw.total_calls, 1)


class TestChatRules(unittest.TestCase):
    def test_parse_and_apply_ops(self):
        from pa51.chat_rules import apply_ops, parse_chat_output
        from pa51.rules import RuleSet

        rules = RuleSet(
            quiet_hours={"start": "23:00", "end": "07:00"},
            urgent_keywords=["报警"], ignore_rules=[], digest_rules=[],
        )
        # 1) 忽略规则 + 幂等
        p = parse_chat_output(json.dumps(
            {"reply": "好", "ops": [{"op": "add_ignore", "sources": ["im"], "contains": ["图片", "表情"]}]}
        ))
        self.assertTrue(p.ok)
        self.assertEqual(len(apply_ops(rules, p.ops)), 1)
        img = Event.from_dict(_sample_event(content="图片", ts="2026-01-15T10:00:00+08:00"))
        other = Event.from_dict(_sample_event(content="下午的会改到 15:30 了", ts="2026-01-15T10:00:00+08:00"))
        self.assertEqual(rules.pre_filter(img), "ignore")
        self.assertIsNone(rules.pre_filter(other))
        self.assertEqual(apply_ops(rules, p.ops), [])
        # 2) 紧急词 → 立即生效
        p2 = parse_chat_output(json.dumps({"reply": "好", "ops": [{"op": "add_urgent_keywords", "keywords": ["宕机"]}]}))
        apply_ops(rules, p2.ops)
        self.assertIn("宕机", rules.urgent_keywords)
        self.assertTrue(rules.is_urgent(Event.from_dict(_sample_event(content="服务宕机了"))))
        # 3) 静默时段（时间归一化）
        p3 = parse_chat_output(json.dumps(
            {"reply": "好", "ops": [{"op": "set_quiet_hours", "start": "22:00", "end": "8:00"}]}
        ))
        apply_ops(rules, p3.ops)
        self.assertEqual(rules.quiet_hours, {"start": "22:00", "end": "08:00"})
        # 4) digest 规则：邮件全部进汇总
        p4 = parse_chat_output(json.dumps(
            {"reply": "好", "ops": [{"op": "add_digest", "sources": ["mail"], "contains": []}]}
        ))
        apply_ops(rules, p4.ops)
        mail = Event.from_dict(_sample_event(source="mail", kind="email", content="客户报价单", ts="2026-01-15T10:00:00+08:00"))
        self.assertEqual(rules.pre_filter(mail), "digest")
        # 5) 非法操作被丢弃 / 非 JSON 判失败
        bad = parse_chat_output(json.dumps(
            {"reply": "x", "ops": [{"op": "drop_table"}, {"op": "set_quiet_hours", "start": "25:00", "end": "07:00"}]}
        ))
        self.assertTrue(bad.ok)
        self.assertEqual(bad.ops, [])
        self.assertFalse(parse_chat_output("not json").ok)

    def test_sanitize_ops_against_text(self):
        from pa51.chat_rules import sanitize_ops

        # 模型多吐了一个用户没提的 set_quiet_hours → 必须被丢弃
        ops = [
            {"op": "add_digest", "sources": ["mail"], "contains": []},
            {"op": "set_quiet_hours", "start": "22:00", "end": "08:00"},
        ]
        keep, dropped = sanitize_ops(ops, "邮件先别提醒我，都放到汇总里")
        self.assertEqual([o["op"] for o in keep], ["add_digest"])
        self.assertEqual([o["op"] for o in dropped], ["set_quiet_hours"])
        # 用户确实给了时间 → 保留
        keep2, dropped2 = sanitize_ops(
            [{"op": "set_quiet_hours", "start": "22:00", "end": "08:00"}],
            "晚上 22:00 到早上 8:00 设成静默时段",
        )
        self.assertEqual(len(keep2), 1)
        self.assertEqual(dropped2, [])
        # 紧急词必须原样出现在原话里
        keep3, dropped3 = sanitize_ops([{"op": "add_urgent_keywords", "keywords": ["崩溃"]}], "今天天气不错")
        self.assertEqual(keep3, [])
        self.assertEqual(len(dropped3), 1)
        keep4, _ = sanitize_ops([{"op": "add_urgent_keywords", "keywords": ["崩溃"]}], "把「崩溃」加进紧急关键词")
        self.assertEqual(len(keep4), 1)
        # 忽略规则的关键词要有依据
        keep5, dropped5 = sanitize_ops(
            [{"op": "add_ignore", "sources": ["im"], "contains": ["图片"]}], "以后群里带「图片」的消息直接忽略"
        )
        self.assertEqual(len(keep5), 1)
        keep6, dropped6 = sanitize_ops(
            [{"op": "add_ignore", "sources": ["im"], "contains": ["发票"]}], "以后群里的消息直接忽略"
        )
        self.assertEqual(keep6, [])
        self.assertEqual(len(dropped6), 1)
        # 模型把意图词本身当关键词（add_ignore contains ["别提醒"]）→ 无依据，丢弃；add_digest 保留
        keep7, dropped7 = sanitize_ops(
            [
                {"op": "add_digest", "sources": ["mail"], "contains": []},
                {"op": "add_ignore", "sources": ["mail"], "contains": ["别提醒"]},
            ],
            "把所有邮件都放到摘要里，别提醒",
        )
        self.assertEqual([o["op"] for o in keep7], ["add_digest"])
        self.assertEqual([o["op"] for o in dropped7], ["add_ignore"])

    def test_mock_chat_parsing(self):
        from pa51.chat_rules import CHAT_SYSTEM_PROMPT, parse_chat_output

        res = MockChatClient().complete([
            {"role": "system", "content": CHAT_SYSTEM_PROMPT},
            {"role": "user", "content": "以后群里带「图片」「表情」的消息直接忽略"},
        ])
        p = parse_chat_output(res.text)
        self.assertTrue(p.ok)
        self.assertEqual(p.ops[0]["op"], "add_ignore")
        self.assertEqual(p.ops[0]["contains"], ["图片", "表情"])


class TestChatNonBlocking(unittest.TestCase):
    def test_chat_preempts_queued_batches_and_takes_effect(self):
        from pa51.chat import CHAT_PRIORITY
        from pa51.chat_demo import run_chat_demo

        res = asyncio.run(run_chat_demo(llm="mock", delay_s=0.12, effect_speed=40.0))
        p, f, e = res["nonblocking_priority"], res["nonblocking_fifo"], res["immediate_effect"]
        # 1) 优先级：Chat(20) 排在已开始的批量(1)之后、其余排队批量之前
        self.assertEqual(p["order_log"][0], 1)
        self.assertEqual(p["order_log"][1], CHAT_PRIORITY)
        self.assertGreaterEqual(p["order_log"].count(1), 2)
        # 2) 非阻塞：Chat 等待明显短于 FIFO 对照（至少少等一个 120ms 调用）
        self.assertLess(p["chat"]["wait_ms"], f["chat"]["wait_ms"])
        self.assertGreaterEqual(f["chat"]["wait_ms"] - p["chat"]["wait_ms"], 100)
        # 3) 规则已生效并写进回复
        self.assertTrue(p["chat"]["ops_applied"])
        self.assertIn("图片", "".join(p["chat"]["ops_applied"]))
        # 4) 规则即时生效：Chat 之后的「图片/表情」事件直接走 rule 预过滤
        self.assertGreaterEqual(e["rule_hits_after_chat"], 1)
        self.assertGreater(e["decided_by"].get("rule", 0), p["decided_by"].get("rule", 0))


class TestLiveAdapters(unittest.TestCase):
    def test_system_capture_and_alert(self):
        from pa51.adapters import SystemAdapter

        a = SystemAdapter(sampler=lambda: {"cpu": 15.0, "mem": 50.0, "battery": 80.0})
        ev = a.capture_once()
        self.assertEqual(ev.kind, "telemetry")
        self.assertEqual(ev.priority_hint, 0.0)
        self.assertIn("CPU 15%", ev.content)
        b = SystemAdapter(sampler=lambda: {"cpu": 95.0, "mem": 50.0, "battery": 80.0})
        ev2 = b.capture_once()
        self.assertEqual(ev2.kind, "threshold_alert")
        self.assertEqual(ev2.priority_hint, 0.9)
        self.assertIn("阈值报警", ev2.content)
        c = SystemAdapter(sampler=lambda: {"cpu": 10.0, "mem": 50.0, "battery": 10.0})
        self.assertEqual(c.capture_once().kind, "threshold_alert")

    @unittest.skipUnless(HAS_PIL, "需要 Pillow（仅 screen live 适配器使用；核心链路不需要）")
    def test_screen_capture_with_fake_images(self):
        from PIL import Image
        from pa51.adapters import ScreenAdapter

        img = Image.new("RGB", (320, 180), (10, 10, 10))
        a = ScreenAdapter(grabber=lambda: img, title_fn=lambda: "VS Code - pa51")
        ev = a.capture_once()
        self.assertEqual(ev.source, "screen")
        self.assertEqual(ev.kind, "screen_caption")
        self.assertIn("VS Code - pa51", ev.content)
        self.assertIn("320x180", ev.content)
        self.assertIn("画面变化 100%", ev.content)
        ev2 = a.capture_once()
        self.assertIn("画面变化 0%", ev2.content)
        img2 = Image.new("RGB", (320, 180), (10, 10, 10))
        img2.paste((250, 250, 250), (160, 0, 320, 180))
        a._grab = lambda: img2
        ev3 = a.capture_once()
        self.assertNotIn("画面变化 0%", ev3.content)

    @unittest.skipUnless(HAS_NUMPY and HAS_CV2, "需要 numpy + opencv（仅 camera live 适配器使用；核心链路不需要）")
    def test_camera_capture_with_fake_frames(self):
        import numpy as np
        from pa51.adapters import CameraAdapter

        black = np.zeros((180, 320, 3), dtype=np.uint8)
        white = np.full((180, 320, 3), 255, dtype=np.uint8)
        frames = iter([black, black, white])
        a = CameraAdapter(frame_provider=lambda: next(frames))
        ev1 = a.capture_once()
        self.assertEqual(ev1.kind, "frame_summary")
        self.assertIn("首次采样", ev1.content)
        ev2 = a.capture_once()
        self.assertIn("基本静止", ev2.content)
        ev3 = a.capture_once()
        self.assertIn("有明显变化", ev3.content)

    @unittest.skipUnless(HAS_NUMPY, "需要 numpy（仅 mic live 适配器使用；核心链路不需要）")
    def test_mic_capture_silence_and_speech(self):
        import numpy as np
        from pa51.adapters import MicAdapter

        a = MicAdapter(recorder=lambda: np.zeros(16000, dtype="float32"), transcriber=lambda x: "不应调用")
        self.assertIsNone(a.capture_once())
        loud = (np.sin(np.linspace(0, 2000, 16000)) * 0.3).astype("float32")
        b = MicAdapter(recorder=lambda: loud, transcriber=lambda x: "紧急，演示提前到 13:30")
        ev = b.capture_once()
        self.assertIsNotNone(ev)
        self.assertEqual(ev.source, "mic")
        self.assertEqual(ev.kind, "utterance")
        self.assertEqual(ev.modality, "audio_transcript")
        self.assertIn("紧急，演示提前到 13:30", ev.content)

    def test_live_generators_stop_with_max_events(self):
        from pa51.adapters import SystemAdapter

        a = SystemAdapter(sampler=lambda: {"cpu": 12.0, "mem": 40.0, "battery": None}, interval_s=0.0)
        evs = list(a.live(interval_s=0.0, max_events=3))
        self.assertEqual(len(evs), 3)

    @unittest.skipUnless(HAS_PSUTIL, "需要 psutil（system live 适配器默认采样器使用；核心链路不需要）")
    def test_live_demo_pipeline_with_system_source(self):
        from pa51.live import run_live_demo

        with tempfile.TemporaryDirectory() as td:
            res = asyncio.run(
                run_live_demo(
                    seconds=1.2, sources=["system"], llm="mock",
                    chat_schedule=[(0.3, "把「崩溃」加进紧急关键词")],
                    batch_window_s=0.3, batch_max_events=2, out_dir=td,
                )
            )
        self.assertGreaterEqual(res["source_event_counts"].get("system", 0), 1)
        self.assertGreaterEqual(res["events"], 1)
        self.assertEqual(res["source_errors"], {})
        self.assertTrue(res["chats"] and res["chats"][0]["ops_applied"])


if __name__ == "__main__":
    unittest.main()
