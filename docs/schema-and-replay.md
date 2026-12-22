# 事件 Schema 与回放 JSONL 格式

## 1. 事件字段（Event）

```json
{
  "event_id": "evt_9f2c1a7b3d4e5f60",
  "ts": "2026-01-15T09:01:00+08:00",
  "source": "im",
  "modality": "text",
  "kind": "message",
  "session_id": "im:group:team",
  "dedupe_key": "im:group:team:…",
  "priority_hint": 0.0,
  "content": "下午的会改到 15:30 了，大家注意",
  "ref": "synthetic",
  "tokens_est": 13,
  "meta": {"gold": {"route": "digest", "is_critical": false}, "synthetic": true}
}
```

| 字段 | 必填 | 规则 |
|---|---|---|
| `ts` | 是 | `datetime.fromisoformat` 可解析，且必须带时区（+08:00 / Z） |
| `source` | 是 | `im / mail / calendar / mic / camera / screen / system` |
| `modality` | 是 | `text / audio_transcript / image_caption / metric` |
| `kind` | 是 | `message / notification / email / reminder / utterance / frame_summary / screen_caption / telemetry / threshold_alert` |
| `content` | 是 | 非空字符串，≤4000 字符 |
| `priority_hint` | 否 | 0.0—1.0 的浮点数，缺省 0.0 |
| `session_id` | 否 | 缺省 `{source}:default` |
| `dedupe_key` | 否 | 缺省为 source+session+kind+**ts**+content 的 sha1 前 16 位；跨时刻去重请由适配器写入来源侧消息 ID |
| `event_id` | 否 | 缺省为 `evt_` + sha1(source::dedupe_key::ts) 前 16 位 |
| `tokens_est` | 否 | 缺省用 `estimate_tokens(content)` 粗估（中文 1.5 字/token，其他 4 字符/token） |
| `meta` | 否 | 任意 JSON 对象；严禁放真实隐私数据 |

未知字段会被 `Event.from_dict` 拒绝（防拼写错误）。

## 2. 回放 JSONL

- 文件：`data/replay/<场景>.jsonl`，**每行一个 Event JSON**，无外层包装；
- 顺序：读取后按 `(ts, event_id)` 排序；
- `ts` 是模拟发生时间，回放器据此计算事件间隔；`--speed 0` 全速、`1` 实时、`>1` 加速；
- `meta.gold.route`：评测用“期望路由”（notify / digest / silent / ignore）；`meta.gold.is_critical`：是否关键事件。

## 3. 合成场景

| 文件 | 条数 | 设计要点 |
|---|---|---|
| `01_daily_low.jsonl` | 33 | 7 个源、30 分钟、低频；3 条关键（电量低、CPU 96%、语音“演示提前”）中前 2 条 `is_critical=true` |
| `02_burst_storm.jsonl` | 117 | 100 条群聊刷屏（1 秒 1 条）+ 10 条同 dedupe_key 审批提醒 + 5 封 newsletter + 2 条关键事件（t+45s 线上事故、t+80s CPU 100%） |
| `03_duplicate.jsonl` | 41 | 同一 `dedupe_key=im:hr-bot:leave-approval-42` 的审批提醒 ×30（每 20s）+ 噪音 + 1 条关键磁盘报警 |
| `04_urgent_insert.jsonl` | 38 | 噪音 33 条 + digest 3 条 + 2 条关键事件（磁盘、登录服务宕机） |

重新生成：`python -m pa51.cli gen-replay`（确定性，无随机数，重复生成结果一致）。
