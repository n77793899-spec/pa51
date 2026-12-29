# PA-51 · 事件驱动 Personal Agent 骨架

> GitHub：[n77793899-spec/pa51](https://github.com/n77793899-spec/pa51) · 许可：MIT（见 [LICENSE](LICENSE)）
>
> [![CI](https://github.com/n77793899-spec/pa51/actions/workflows/ci.yml/badge.svg)](https://github.com/n77793899-spec/pa51/actions/workflows/ci.yml) · [![Open in ModelScope](https://img.shields.io/badge/Open%20in-ModelScope-624aff?logo=modelscope&logoColor=white)](https://modelscope.cn/datasets/w1234561huu/pa51-benchmark) · ▶ **Demo 视频（口播版）**：[`docs/assets/pa51-demo.mp4`](docs/assets/pa51-demo.mp4)（4:22，脚本生成：幻灯片 + 中文配音，数据取自真实运行结果）

魔搭 AI 公开赛 2027（AI Hackathon Tour 2027）· 方向五 Personal Agent · **课题 5.1**
「低并发模型下的事件驱动 Personal Agent 框架与高频信号处理」

> 目标（赛题原话的工程版）：让本地低并发（concurrency=1~2）模型接管多源异步高频信号——该提醒的不漏、不该打扰的不吵、聊天永不阻塞、Token 比“来一条直接调模型”降 80%+。

当前进度：**v0.5** —— 事件 schema、回放 JSONL 格式、5 个适配器接口、合成回放数据、B0 基线；v0.2 的 EventStore 去重 + RuleSet 预过滤；v0.3 的聚合攒批 + 增量上下文 + 批量路由判定 + 急事插队；v0.4 的阈值报警确定性 notify（`priority_hint ≥ 0.9` 直接 notify）+ Chat 自然语言定制规则（即时生效、非阻塞）；**v0.5 的误提醒优化**（批量 prompt 重写 + 6 条示例 + 背景信号守卫 + 非急事提醒守卫）。真实 Ollama `qwen2.5-3b:latest` 实测：总 Token 较 B0 降 **84.3%**（50,445 → 7,936），调用 229 → 18，关键召回全部 100%，路由准确率 63.6% / 87.2% / 78.0% / 71.0%，误提醒率 3.2% / 0.9% / 0.0% / 5.6%，16 个场景 `verify_runs.py` 全部 PASS；**跨模型对照**（同版本 qwen2.5-7b：18 次调用 / 8,150 Token / 准确率 86.5% / 误提醒 1 条）；**W1：真机 live 适配器**（screen / system / camera / mic 四路 live 可用，真实 22 s 四源 demo + 优化后 20 s 复测）；Mock 时期的旧结果归档在 `data/runs_mock_backup/`。

## 目录结构

```
pa51/
  schema.py          事件 schema（Event 数据类 + 校验 + token 估算）
  store.py           EventStore：SQLite 索引 + raw JSONL 落盘 + dedupe_key 去重计数
  rules.py           用户规则 RuleSet（quiet_hours / 紧急词 / ignore 规则）+ 确定性预过滤
  replay.py          回放 JSONL 读取（load_replay / iter_replay，可限速）
  baseline.py        B0 基线：每条事件直调一次 LLM，记录等待/调用延迟与 token
  pipeline_v02.py    v0.2 主线：EventStore 去重 → RuleSet 预过滤 → LLM 兜底
  pipeline_v03.py    v0.3 主线：去重 → 预过滤 → 急事插队单判 → 其余攒批 → 批量判定（增量上下文）
  pipeline_v04.py    v0.4 主线：v0.3 + priority_hint≥0.9 阈值报警确定性 notify（支持 Chat 注入/同步/异步）
  chat_rules.py      Chat 自然语言 → 规则 ops（prompt / 校验 / 应用）
  chat.py            ChatAgent：对话式规则定制（priority=20，最高优先级）
  chat_demo.py       Chat 定制 + 非阻塞验证 demo（优先级 / FIFO 对照 / 规则即时生效）
  processor.py       StreamProcessor：v0.4 事件流核心（去重→阈值→预过滤→急事→攒批），回放与 live 共用
  live.py            demo-live：真机四路适配器 → StreamProcessor（线程泵事件 + 定时 Chat 注入）
  batching.py        批量路由 prompt + 紧凑批次格式 + 批量输出解析
  context.py         增量上下文 ContextStore（每 session 条数 + 上次汇总，不重发历史）
  metrics.py         汇总：Token、延迟分位、路由准确率、关键事件召回、误提醒率、对比表
  synth.py           合成回放数据集生成（4 个场景，全部虚构/脱敏）
  cli.py             命令行入口
  adapters/          5 个适配器接口：mic / camera / screen / system / im
  llm/               ChatClient（Mock + OpenAI 兼容）、ROUTER prompt、LLMGateway（并发 1~2）
config/rules.json    用户规则示例
data/replay/         合成回放数据（由 synth 生成）
data/runs/           B0 运行结果（*.events.jsonl + *.summary.json）
docs/                 schema 与回放格式说明、对照实验报告（docs/experiment-report.md）
scripts/              生成脚本
tests/                单元测试（标准库 unittest）
```

## 快速开始

零第三方依赖（Python ≥ 3.11），在项目根目录执行：

```powershell
cd D:\Projects\pa51
python -m pa51.cli gen-replay                 # 生成 4 个回放场景到 data/replay/
python -m pa51.cli validate data/replay/02_burst_storm.jsonl
python -m pa51.cli run-b0 --all --llm mock --concurrency 1
python -m pa51.cli run-v02 --all --llm mock --concurrency 1   # v0.2：去重 + 规则预过滤 + LLM 兜底
python -m pa51.cli run-v03 --all --llm mock --concurrency 1   # v0.3：聚合攒批 + 增量上下文 + 批量判定 + 急事插队
python -m pa51.cli run-v04 --all --llm mock --concurrency 1   # v0.4：v0.3 + 阈值报警确定性 notify
python -m pa51.cli demo-chat --llm mock --delay 0.12          # Chat 定制 + 非阻塞验证（mock）
python -m pa51.cli demo-live --seconds 15 --llm mock          # 真机 live：screen/system/camera/mic（mock）
python -m pa51.cli compare                    # 生成 B0 vs v0.2/v0.3 对比表 → data/runs/compare_b0_vs_v02_v03.md
```

v0.3 可调参数：`--batch-window-s 300`（距批首超过 300 模拟秒即冲刷）、`--batch-max-events 25`（单批最多 25 条）。

用真实本地模型跑（Ollama 或任何 OpenAI 兼容服务）：

```powershell
$env:PA51_LLM_BASE_URL = "http://localhost:11434/v1"
$env:PA51_LLM_MODEL = "qwen2.5-3b:latest"
$env:PA51_LLM_API_KEY = "ollama"
python -m pa51.cli run-b0  --all --llm openai --concurrency 1
python -m pa51.cli run-v02 --all --llm openai --concurrency 1
python -m pa51.cli run-v03 --all --llm openai --concurrency 1
python -m pa51.cli run-v04 --all --llm openai --concurrency 1
python -m pa51.cli demo-chat --llm openai
$env:PA51_WHISPER_DIR = "D:\Cache\faster-whisper"   # 麦克风转写模型缓存（首次需下载 tiny，约 75MB）
python -m pa51.cli demo-live --seconds 22 --sources screen,system,camera,mic --llm openai --chat-at 3 --chat-text "把「崩溃」加进紧急关键词"
python -m pa51.cli compare
python scripts\verify_runs.py          # summary ↔ events 明细一致性核对（Token 归属/分摊）
python scripts\real_compare_table.py   # 12 行明细表 → data/runs/real_compare_table.md
```

> 本 README 里的对比数字均来自 **Ollama 0.40.3 + qwen2.5-3b:latest（Q4，100% CPU）** 的真实 usage 统计。

> `--llm mock` 是确定性 Mock 路由器（关键词规则），只用于验证流水线，**不代表真实模型效果**。

测试：

```powershell
python -m unittest discover -s tests -v
```

### CI（GitHub Actions）

每次 push / PR 自动执行 [.github/workflows/ci.yml](.github/workflows/ci.yml)，分两档：

**核心档（零第三方依赖）** —— Ubuntu × Python 3.11 / 3.12 / 3.13 + Windows × Python 3.11，共 4 个矩阵格：

| 步骤 | 内容 | 规模 |
|---|---|---|
| 确认项目零第三方依赖 | 打印解释器版本与已装包列表，证明回放 / 基线链路不依赖任何第三方库 | — |
| 单元测试 | `python -m unittest discover -s tests -v` | **31 项**（4 个 live 适配器用例因缺可选依赖而明确 skip） |
| 回放结果一致性核对 | `python scripts/verify_runs.py` | **16 个场景**（b0 / v02 / v03 / v04 × 4） |
| 回放数据 schema 校验 | `python -m pa51.cli validate data/replay/*.jsonl` | 229 条事件，非法 0 条 |
| 密钥与隐私扫描 | `python scripts/secret_scan.py` | 162 个跟踪文件 + 11 组规则自检样本 |

**live 档（装齐可选依赖）** —— Python 3.11 单独一档，装 `numpy / Pillow / opencv-python-headless / psutil` 后跑同一套测试，
并断言 **不允许出现任何 skip**，确保 live 适配器的 4 个用例是真的执行了，而不是被悄悄跳过。

两个设计点：

- **测试自己声明前置条件**。只有 live 适配器依赖 numpy / Pillow / opencv / psutil；核心链路零依赖。
  缺依赖时测试明确 skip 并写明原因，而不是抛 ImportError 把整条流水线打红。
- **扫描器也自带自检**。`scripts/secret_scan.py` 是零依赖的自研扫描器，检查硬编码密钥 / 私钥 / 18 位身份证号 /
  带用户名的绝对路径，并确认 `.env`、`*.sqlite`、`*.db`、`*.wav` 没有被 git 跟踪；
  它内置 11 组规则自检样本，扫描器本身失灵时 CI 会直接失败，而不是给出「干净」的假结论。

本地复现同一条流水线：

```powershell
python -m unittest discover -s tests -v
python scripts/verify_runs.py
python scripts/secret_scan.py
```

## 事件 schema（统一 Event）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `event_id` | str | 否（缺省自动生成） | `evt_` + sha1(source::dedupe_key::ts) 前 16 位 |
| `ts` | str | 是 | ISO-8601，**必须带时区**（如 `2026-01-15T09:00:00+08:00`） |
| `source` | enum | 是 | `im / mail / calendar / mic / camera / screen / system` |
| `modality` | enum | 是 | `text / audio_transcript / image_caption / metric` |
| `kind` | enum | 是 | `message / notification / email / reminder / utterance / frame_summary / screen_caption / telemetry / threshold_alert` |
| `content` | str | 是 | 给 LLM 看的事件内容（1—4000 字符） |
| `session_id` | str | 否 | 源内会话（默认 `{source}:default`） |
| `dedupe_key` | str | 否 | 去重键（缺省按 source/session/kind/content 哈希） |
| `priority_hint` | float | 否 | 0—1，来源自带的优先级提示（阈值报警等可设 0.8+） |
| `ref` | str | 否 | 原始载荷位置 |
| `tokens_est` | int | 否 | 粗略 token 估算（中文 ~1.5 字/token） |
| `meta` | object | 否 | 扩展信息；合成数据里 `meta.gold = {"route", "is_critical"}` 仅作评测对照 |

## 回放 JSONL 格式

- 每行一个 Event JSON（就是上面的 schema），`ts` 是**模拟发生时间**；
- 回放器按 `ts` 排序，`--speed 0` 全速、`1` 实时、`>1` 加速；
- `meta.gold.route` 标注意图路由（`notify / digest / silent / ignore`），`meta.gold.is_critical` 标注是否关键事件。

示例（`data/replay/01_daily_low.jsonl` 第一行）：

```json
{"event_id": "evt_…", "ts": "2026-01-15T09:01:00+08:00", "source": "system", "modality": "metric", "kind": "telemetry", "session_id": "system:local", "dedupe_key": "…", "priority_hint": 0.0, "content": "CPU 18% | 内存 46% | 电量 82%", "ref": "synthetic", "tokens_est": 10, "meta": {"gold": {"route": "silent", "is_critical": false}, "synthetic": true}}
```

4 个合成场景（`python -m pa51.cli gen-replay` 生成，共约 230 条）：

| 文件 | 场景 | 要点 |
|---|---|---|
| `01_daily_low.jsonl` | 日常低频（约 30 分钟，33 条） | 7 个源都有；含 3 条关键阈值报警 |
| `02_burst_storm.jsonl` | 消息风暴（2 分钟，117 条） | 100 条群聊刷屏 + 10 条重复审批提醒 + 5 封 newsletter + 2 条关键事件 |
| `03_duplicate.jsonl` | 重复通知（41 条） | 同一 `dedupe_key` 的审批提醒 ×30 + 噪音 + 1 条关键磁盘报警 |
| `04_urgent_insert.jsonl` | 急事插队（38 条） | 噪音中混入 2 条关键事件（磁盘 / 登录服务宕机） |

## 5 个适配器接口

都在 `pa51/adapters/`，继承 `BaseAdapter`：

| 适配器 | source | modality | 默认 kind | live |
|---|---|---|---|---|
| `MicAdapter` | mic | audio_transcript | utterance | ✅ 已实现：sounddevice 录音（静音跳过）+ faster-whisper tiny 转写 |
| `CameraAdapter` | camera | image_caption | frame_summary | ✅ 已实现：cv2 抓帧 + 32×18 灰度帧差（首次/静止/明显变化） |
| `ScreenAdapter` | screen | image_caption | screen_caption | ✅ 已实现：PIL ImageGrab + win32gui 前景窗口标题 + 亮度/变化% |
| `SystemAdapter` | system | metric | telemetry / threshold_alert | ✅ 已实现：psutil；CPU≥90% 或电量≤15% 自动 kind=threshold_alert、priority_hint=0.9 |
| `ImAdapter` | im | text | message | 无（邮件/日历文本流共用回放格式） |

所有 live 适配器签名一致：`live(*, stop=None, interval_s=None, max_events=None)`（生成器，`stop` 为 `threading.Event`）；同时各自提供可注入的 `capture_once(...)` 便于单测（29 个测试覆盖系统告警、屏幕变化、摄像头变化、麦克风静音/语音）。

接口：

```python
class BaseAdapter:
    source: str; modality: str; live_supported: bool
    def normalize(self, raw: dict) -> dict          # 补默认 source/modality/kind/session
    def make_event(self, raw: dict) -> Event
    def iter_replay(self, path) -> Iterator[Event]  # 从回放 JSONL 挑出本源事件
    def live(self) -> Iterator[Event]               # 真实设备采集（首版走回放流）
```

`from pa51.adapters import get_adapter, all_adapters`。

## B0 基线（来一条直接调模型）

`pa51/baseline.py`：
1. 回放器按时间吐出事件；
2. 每条事件立刻用固定 prompt 调一次 LLM（`ROUTER_SYSTEM_PROMPT` + 事件 JSON），要求返回 `{"route","urgency","reason"}`；
3. 所有调用都经过 `LLMGateway`（信号量，`--concurrency 1|2`），所以风暴时自然排队；
4. 每条事件记录：`queued_ms / finished_ms / wait_ms / call_ms / prompt_tokens / completion_tokens / route / parse_ok`；
5. `metrics.summarize()` 输出：Token 总量、等待与端到端延迟 p50/p95、路由分布、路由准确率（对 gold）、关键事件召回、关键事件延迟 p95、误提醒率、解析失败数。

输出文件：`data/runs/b0_<场景>.events.jsonl` 与 `b0_<场景>.summary.json`。

## v0.2：EventStore 去重 + RuleSet 预过滤

`pa51/pipeline_v02.py` 对每条事件（按 ts 顺序）：

1. `store.insert(event)`：`dedupe_key` 已见过 → 路由 `ignore`，0 Token、0 LLM 调用（`decided_by=dedupe`）；
2. `rules.pre_filter(event)`：命中 ignore 规则 / 静默时段 → 直接采用，0 Token、0 LLM 调用（`decided_by=rule`）；
3. 其余事件：仍按 B0 方式立即调一次 LLM（`decided_by=llm`）。

> 去重键约定：适配器应把来源侧消息 ID 写进 `dedupe_key` 用于跨时刻去重；缺省 `dedupe_key` 已带上 `ts`，所以“同一句话在不同时刻出现”不会被误合并。

### B0 → v0.2（真实模型 qwen2.5-3b:latest，并发 1，四场景）

| 场景 | 事件 | LLM 调用 | prompt B0 → v0.2 | completion B0 → v0.2 | Token B0 | Token v0.2 | 降幅 | 等待 p95 ms | 关键事件延迟 p95 ms | 路由准确率 | 关键召回 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 01_daily_low | 33 | 33 → 32 | 6,743 → 6,534 | 629 → 612 | 7,372 | 7,146 | +3.1% | 85,022 → 68,950 | 90,986 → 73,855 | 24.2% → 24.2% | 100% → 100% |
| 02_burst_storm | 117 | 117 → 78 | 23,319 → 15,374 | 2,136 → 1,451 | 25,455 | 16,825 | +33.9% | 237,596 → 145,677 | 211,824 → 128,057 | 26.5% → 42.7% | 50% → 100% |
| 03_duplicate | 41 | 41 → 12 | 8,402 → 2,428 | 785 → 233 | 9,187 | 2,661 | +71.0% | 86,855 → 23,763 | 84,405 → 32,663 | 2.4% → 73.2% | 100% → 100% |
| 04_urgent_insert | 38 | 38 → 37 | 7,715 → 7,511 | 716 → 699 | 8,431 | 8,210 | +2.6% | 89,710 → 84,232 | 77,332 → 72,932 | 10.5% → 13.2% | 100% → 100% |
| **合计** | 229 | 229 → 159 | 46,179 → 31,847 | 4,266 → 2,995 | 50,445 | 34,842 | **+30.9%** | — | — | — | — |

> 真实 Token 来自 Ollama 返回的 usage；v0.2 中规则直判/去重丢弃的行 0 Token（`verify_runs.py` 已校验）。Mock 时期旧表归档在 `data/runs_mock_backup/`。

## v0.3：聚合攒批 + 增量上下文 + 批量路由判定 + 急事插队

`pa51/pipeline_v03.py` 在 v0.2 之后多做四件事：

1. **急事插队**：`priority_hint ≥ 0.8` 或命中紧急词的事件不进批，立刻单判；`LLMGateway` 改为优先级队列（急事 `priority=10`，批量 `priority=1`，同优先级 FIFO），新来的急事排到所有等待中的批量任务前面。
2. **聚合攒批**：其余事件进缓冲，攒够 `batch_max_events`（默认 25）或距批首超过 `batch_window_s`（默认 300 模拟秒）就整批一次 LLM。
3. **批量路由判定**：批内相同 (source, kind, content) 的事件合并成一行（`[2,5,9] im/msg 收到 ×3`），来源/类型用短标签，正文截断 40 字；系统提示只发一次，要求 LLM 只报例外：`{"notify":[..],"digest":[..],"ignore":[..],"summary":".."}`，其余默认 `silent`。
4. **增量上下文**：`ContextStore` 每个 session 只记「此前 N 条 + 上次汇总」，写进批次头部的「上下文」行，不重发历史事件。

### B0 → v0.2 → v0.3（真实模型 qwen2.5-3b:latest，100% CPU，并发 1）

| 场景 | 事件 | LLM 调用 | prompt (B0→v0.2→v0.3) | completion (B0→v0.2→v0.3) | Token B0 | Token v0.2 | Token v0.3 | 降幅 v0.2 | 降幅 v0.3 | 关键事件延迟 p95 ms | 路由准确率 | 关键召回 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 01_daily_low | 33 | 33 → 32 → 8 | 6,743 → 6,534 → 1,663 | 629 → 612 → 201 | 7,372 | 7,146 | 1,864 | +3.1% | **+74.7%** | 90,986 → 73,855 → 12,066 | 24.2% → 24.2% → 36.4% | 100% |
| 02_burst_storm | 117 | 117 → 78 → 6 | 23,319 → 15,374 → 1,349 | 2,136 → 1,451 → 218 | 25,455 | 16,825 | 1,567 | +33.9% | **+93.8%** | 211,824 → 128,057 → 13,536 | 26.5% → 42.7% → 64.1% | 50% → 100% → 50% |
| 03_duplicate | 41 | 41 → 12 → 3 | 8,402 → 2,428 → 566 | 785 → 233 → 74 | 9,187 | 2,661 | 640 | +71.0% | **+93.0%** | 84,405 → 32,663 → 6,237 | 2.4% → 73.2% → 75.6% | 100% |
| 04_urgent_insert | 38 | 38 → 37 → 6 | 7,715 → 7,511 → 1,417 | 716 → 699 → 182 | 8,431 | 8,210 | 1,599 | +2.6% | **+81.0%** | 77,332 → 72,932 → 5,898 | 10.5% → 13.2% → 44.7% | 100% |
| **合计** | 229 | **229 → 159 → 23** | 46,179 → 31,847 → 4,995 | 4,266 → 2,995 → 675 | 50,445 | 34,842 | **5,670** | +30.9% | **+88.8%** | — | — | — |

逐场景调用数 / prompt / completion / total / 降幅 / PASS-FAIL 的 12 行明细表：`data/runs/real_compare_table.md`（`python scripts\real_compare_table.py` 生成）。

说明：
- **真实 usage**：Token 取自 Ollama `/v1/chat/completions` 返回的 usage；v0.3 批内 Token 按条均摊（`divmod`：每条得整数商，余数给前几条），合计与调用 usage 一致——`verify_runs.py` 对 12 个场景逐行核对 **PASS=12 FAIL=0**。
- **Token 降幅**：合计 50,445 → 34,842（−30.9%）→ 5,670（**−88.8%**）。四场景 v0.3 分别 −74.7% / −93.8% / −93.0% / −81.0%；`01_daily_low` 没过 80% 是因为它只有 29 条非急事事件（5 个批 + 3 次急事单判，系统提示和批头的固定开销占比高）。
- **延迟**（CPU 上每次单判约 2—3 秒）：B0 风暴等待 p95 237.6 s → v0.3 22.0 s；关键事件端到端 p95 211.8 s → 13.5 s，四个场景分别降 5.9—13.1 倍。绝对值依赖硬件，看相对比例。
- **真实模型准确率明显低于 Mock**：qwen2.5-3b 倾向把大量事件判成 `digest`（B0 准确率仅 2.4%—26.5%）；v0.3 靠规则/去重 + 批量判定把准确率拉到 36.4%—75.6%、误提醒率下降。**暴露一个问题：02_burst_storm 的关键召回 B0 50% → v0.2 100% → v0.3 50%**（2 条关键事件里 1 条阈值报警被 3B 模型在急事单判里降级成 digest）。下一步应把 `priority_hint ≥ 0.9` 的阈值报警改为确定性 `notify`（不经模型或模型不得降级）。
- **Mock 旧数字**（已归档 `data/runs_mock_backup/`）：总 Token 37,463 → 25,932 → 5,348（−85.7%）。Mock 与真实模型的降幅比例基本一致（−30.8% vs −30.9%；−85.7% vs −88.8%）。

## v0.4：阈值报警确定性 notify（修复关键召回）

`pa51/pipeline_v04.py` = v0.3 + 一条确定性规则：

- 在去重之后、规则预过滤与 LLM 之前，**`priority_hint ≥ 0.9`**（`--threshold-hint` 可调，默认 0.9）的事件直接路由 `notify`，`decided_by=threshold`，**0 Token、0 LLM 调用、0 等待**；
- 目的：小模型会把关键阈值报警降级——真实 qwen2.5-3b 在 v0.3 的 `02_burst_storm` 里把「阈值报警：CPU 100%，接口超时率 38%」判成了 digest，导致关键召回只有 50%；
- 其余逻辑（去重、规则预过滤、其余急事 `priority=10` 单判、攒批批量判定、增量上下文）与 v0.3 完全相同。

### v0.4 真实结果（qwen2.5-3b:latest，100% CPU，并发 1）

> 下表为 **v0.5 误提醒优化后的最终复测**（`data/runs/v04_*`）。优化前 v0.4 原始数字（总 Token 4,588 / −90.9%；准确率 42.4% / 65.0% / 73.2% / 50.0%；误提醒率 22.6% / 5.2% / 7.5% / 13.9%）保留在 git 历史与下方「v0.5 误提醒优化」的对比表里。

| 场景 | LLM 调用 (B0→v0.3→v0.4) | Token B0 | Token v0.3 | Token v0.4 | 降幅 v0.4 | 阈值直判 | 关键事件延迟 p95 ms (v0.3→v0.4) | 关键召回 (B0→v0.3→v0.4) |
|---|---|---|---|---|---|---|---|---|
| 01_daily_low | 33 → 8 → 8 | 7,372 | 1,864 | 3,012 | +59.1% | 0 | 12,066 → 16,781 | 100% → 100% → 100% |
| 02_burst_storm | 117 → 6 → 4 | 25,455 | 1,567 | 1,955 | **+92.3%** | 2 | 13,536 → **0.0** | 50% → 50% → **100%** |
| 03_duplicate | 41 → 3 → 2 | 9,187 | 640 | 892 | **+90.3%** | 1 | 6,237 → **0.0** | 100% → 100% → 100% |
| 04_urgent_insert | 38 → 6 → 4 | 8,431 | 1,599 | 2,077 | **+75.4%** | 2 | 5,898 → **0.0** | 100% → 100% → 100% |
| **合计** | **229 → 23 → 18** | 50,445 | 5,670 | **7,936** | **+84.3%** | **5** | — | — |

说明：
- **关键召回修复**：`02_burst_storm` 的两条关键事件（「线上事故」im `priority_hint=0.95`、「CPU 100% 阈值报警」`0.90`）都走阈值直判，不再经过模型，召回 50% → **100%**；`03`、`04` 的阈值报警同理，关键事件延迟变成 0 ms（到即路由，不排队、不等批）；
- Token：合计 5,670 → 7,936（**−84.3%**，仍高于赛题 80% 门槛），调用 23 → 18（少了 5 次急事单判）；比优化前的 4,588 多出的部分来自批量 prompt 变长（每批约 +230 prompt Token，换来误提醒大幅下降，见 v0.5 一节）；
- 阈值直判**先于** `ignore` 规则 / 静默时段执行：深夜或内容命中广告词也一定 notify（有单测 `test_threshold_bypasses_ignore_rule` 覆盖）；
- `01_daily_low` 的 2 条阈值报警 `priority_hint=0.85`（低于 0.9）仍走急事 LLM 单判，真实模型下召回保持 100%；想把 0.85 这类也变确定性，加 `--threshold-hint 0.85` 即可（默认按 0.9）；
- 核对：`verify_runs.py` 已覆盖 v0.4（阈值直判行必须 0 Token、`threshold_notify` 计数一致），全部 16 个真实场景 **PASS=16 FAIL=0**；31 个单元测试全部通过；
- 逐场景调用 / prompt / completion / total / 降幅 / PASS-FAIL 的 16 行明细：`data/runs/real_compare_table.md`；四版本完整对比：`data/runs/compare_b0_vs_v02_v03_v04.md`。

## v0.4 第二部分：Chat 自然语言定制规则 + 非阻塞 Chat 验证

新增模块：
- `chat_rules.py`：`CHAT_SYSTEM_PROMPT` 让 LLM 把自然语言解析成 4 种规则操作 `ops`——`add_ignore`（按来源/关键词忽略）、`add_digest`（按来源/关键词进汇总）、`add_urgent_keywords`（追加紧急词）、`set_quiet_hours`（静默时段）；`validate_ops` 校验、`apply_ops` 原地修改同一个 `RuleSet`（对后续事件即时生效，重复添加幂等）；
- `chat.py`：`ChatAgent`，`CHAT_PRIORITY = 20`（高于急事单判 10、批量 1），回复里附带「已生效：…」；保留最近 6 轮对话历史；
- `pipeline_v04.py`：新增 `chat_agent / chat_script=[(after_events, text)] / chat_results / chat_priority / chat_sync` 参数；`chat_sync=True` 时在触发点等 Chat 返回再继续喂事件（用于规则即时生效验证）；
- `rules.py`：新增 `digest_rules`、`to_dict()/save()`；`pre_filter` 顺序 = ignore 规则 → digest 规则 → 静默时段；
- `EventStore(commit_interval=…)`：支持批量提交（演示里 1000 条提交一次，避免逐条 SQLite 提交把风暴事件流拖成串行）；`iter_replay(speed=0)` 在每个事件间 `await asyncio.sleep(0)`，让并发任务能推进；
- CLI：`python -m pa51.cli demo-chat --llm mock|openai`，结果写 `data/runs/chat_demo_<llm>.json`。

### 验证结果（场景 02_burst_storm，并发 1）

Chat 内容：「以后群里带「图片」「表情」的消息直接忽略」→ 规则 `im 含[图片,表情] → ignore`

| 指标 | Mock（单次调用 120 ms） | 真实 qwen2.5-3b（CPU） |
|---|---|---|
| 优先级运行调用顺序（1=批量，20=Chat） | [1, **20**, 1, 1, 1] | [1, **20**, 1, 1, 1] |
| 优先级 Chat 总耗时（wait + call） | 237 ms（117 + 120） | **8,521 ms（6,506 + 2,014）** |
| FIFO 对照 Chat 总耗时（wait + call） | 480 ms（360 + 120） | **16,601 ms（14,515 + 2,086）** |
| Chat 等待时间降幅（优先级 vs FIFO） | 117 vs 360 ms（−67.5%） | **6,506 vs 14,515 ms（−55.2%）** |
| 规则即时生效：Chat 后走新规则忽略的「图片/表情」事件 | 12 条 | 12 条 |
| 规则直判事件数（30 → ?） | 42 | 42 |
| 批量事件数（76 → ?） | 64 | 64 |
| 事件侧 Token（无 Chat 规则 1,107 → ?） | 620 → 548 | **1,107 → 1,026** |
| Chat 回复（真实模型原文） | 「好的，已按你说的调整。（已生效：im 含[图片,表情] → 忽略）」 | 「好的，…（已生效：im 含[图片,表情] → 忽略）」 |

说明：
- **非阻塞验证**：风暴里 3 个批量任务已经排在队列里（FIFO 下 Chat 要等完它们，14.5 s）；`priority=20` 的 Chat 只等正在飞的那 1 个批量调用（一批约 6.5 s），随后立刻执行（2.0 s 返回），总耗时从 16.6 s 降到 8.5 s，其余 3 个批量任务顺延；
- **规则即时生效**：Chat 返回后新规则写进同一个 `RuleSet`，后面 12 条含「图片/表情」的 im 消息直接 `rule` 预过滤（0 Token、0 LLM 调用），不再进批量；对应批量事件 76 → 64，事件侧 Token 1,107 → 1,026；
- **口径说明**：真实模型的 Chat 回复文本很敷衍（「好的，…」来自 prompt 示例），但 `ops` 解析正确；`chat_sync=True` 用于规则即时生效验证（等 Chat 返回再继续喂事件），非阻塞验证用异步注入（`chat_sync=False`）；
### Chat 规则四类语料真实模型验证（qwen2.5-3b:latest）

`python scripts/chat_rules_real_test.py`（结果 `data/runs/chat_rules_real_test.json`）：每类语料都从 `config/rules.json` 重新加载规则，真实模型解析 ops 后，先经过 `sanitize_ops` 依据守卫，再由 `apply_ops` 写入；最后用构造的事件检查 `pre_filter / is_urgent` 是否立即按新规则生效。

| 类别 | 用户语料 | 模型原始 ops | 守卫丢弃 | 生效 ops | 即时生效检查 | 结果 |
|---|---|---|---|---|---|---|
| 静默时段 | 晚上 22:00 到早上 8:00 设成静默时段，别打扰我 | set_quiet_hours 22:00–08:00 | — | set_quiet_hours 22:00–08:00 | 23:30 / 07:30 普通消息→silent；10:00 不拦截；23:30「报警」不静默 | PASS |
| 紧急词 | 把「崩溃」加进紧急关键词，这种事立刻提醒我 | add_urgent_keywords [崩溃] | — | 同 | 「崩溃」入 urgent_keywords（原配置没有）；is_urgent(支付服务崩溃了)=True；深夜不被静默；对照句 False | PASS |
| 邮件汇总 | 邮件先别提醒我，都放到汇总里 | add_digest(mail) + **多余的 set_quiet_hours 22:00–08:00** | set_quiet_hours（原话里没有时间/静默依据） | add_digest(mail, contains=[]) | 邮件事件→digest；同内容 im 事件不受影响；quiet_hours 保持 23:00–07:00 未被误改 | PASS（守卫拦截后） |
| 群消息忽略（复测） | 以后群里带「图片」「表情」的消息直接忽略 | add_ignore(im, [图片,表情]) | — | 同 | im「图片」/「[表情]」→ignore；对照文本不命中 | PASS |

- **4/4 用例通过**；单次 Chat 调用 1.8—3.5 s，约 330 prompt + 22—47 completion tokens（CPU 上 qwen2.5-3b）。
- **发现的小模型幻觉**：对「邮件汇总」这句，qwen2.5-3b 连续两次多吐了一个用户没提的 `set_quiet_hours 22:00–08:00`（照抄 prompt 示例）；加了一句“只输出用户明确要求的操作”后仍然出现 → 新增确定性守卫 `sanitize_ops(ops, user_text)`：每个 op 必须在原话里有依据（时间指令要有时间；紧急词原样出现；忽略/汇总要有意图词、关键词或来源别名要出现），无依据的 op 丢弃并在回复里注明「已丢弃无依据操作」；单测 `test_sanitize_ops_against_text` 覆盖。
- **语料改写泛化**（`scripts/chat_rules_generalization.py`，结果 `data/runs/chat_rules_generalization.json`）：四类规则各写 3 条没见过的改写说法共 12 条。首轮 11/12——「带「发票」的邮件别提醒我，归到汇总」被 3B 误解析成 `add_ignore(发票) + add_digest(全部邮件)`；据此给 `CHAT_SYSTEM_PROMPT` 加了「别提醒 + 汇总/摘要 → 用 add_digest、不用 add_ignore」「带「X」的消息 → contains 只放 X」两条说明，并给 `sanitize_ops` 加了通用意图词守卫（`别提醒/忽略/汇总` 等意图词本身不能当 contains 关键词）。修正后：**基础 4/4 + 泛化 12/12 全过**（`03` 的 1 条仍是模型把「别提醒」当关键词，由守卫拦下）。
- 仍存在的局限：真实模型 `reply` 文本偷懒照抄示例（「好的，…」），不影响规则执行；守卫只做“有无依据”的粗过滤，不理解语义细节。

## W1：真机 live 适配器 + demo-live

- `processor.py`：把 v0.4 的事件流核心抽成 `StreamProcessor`（去重 → 阈值直判 → 规则预过滤 → 急事单判 → 攒批 → 批量判定 → Chat），`pipeline_v04`（回放）与 `live.py`（真机）共用同一套逻辑；重构后 23 个旧测试全部照常通过。
- `adapters/*`：四路 live 真机采集（见上表）。`demo-live` CLI：每个源一个守护线程泵事件 → `asyncio.Queue` → `StreamProcessor.feed`，可按 `--chat-at` 在指定秒数注入 Chat。
- 本机实测环境：屏幕 1920×1080 抓屏 OK；摄像头 640×480 读取 OK；麦克风 18 个输入设备（默认 `麦克风 (USB AUDIO)`）；`psutil 7.2.2` 装在 D 盘 venv；faster-whisper tiny 缓存在 `D:\Cache\faster-whisper`。

### 真机 22 秒四源 demo（真实 qwen2.5-3b + whisper tiny，`data/live/real_demo_1`）

命令：`demo-live --seconds 22 --sources screen,system,camera,mic --llm openai --chat-at 3 --chat-text "把「崩溃」加进紧急关键词"`

| 指标 | 结果 |
|---|---|
| 数据源事件数 | screen 9 / system 10 / camera 11 / **mic 0**（源错误：无） |
| 事件总数 / LLM 调用 | 30 / 5（4 个批量 + 1 次 Chat；阈值直判 2 次未走 LLM） |
| 事件侧 Token | 1,189 |
| 决策分布 | batch 28 / threshold 2 |
| **阈值直判（真实触发）** | CPU 96%（16:40:44）与 CPU 92%（16:40:48）两次 `阈值报警：CPU 96% 超过 90% …`，`priority_hint=0.9` → 直接 notify，0 Token |
| Chat（第 3 秒） | 「把「崩溃」加进紧急关键词」→ 已生效：紧急词追加 崩溃（wait 6 ms，call 7,689 ms 真实模型） |
| 路由分布（3B 模型） | notify 15 / digest 8 / ignore 4 / silent 3 —— 真实 3B 对屏幕/摄像头摘要仍倾向多判 notify（v0.5 已优化，见下） |
| 麦克风 | 本机环境安静、外放没被麦拾到（各设备 rms≈0.0003—0.0015 < 静音阈值 0.002）→ 0 事件；另用 SAPI 中文 TTS wav 直接喂 `MicAdapter.capture_once` 验证 whisper 通路：`语音：近极 服务器崩溃了 请马上处理。`（tiny 把“紧急”听成“近极”，但“崩溃”正确） |

说明：
- **阈值直判在真机上自然触发**：演示期间 whisper/qwen 让 CPU 实际飙到 96%、92%，`SystemAdapter` 自动升级为 `threshold_alert(priority_hint=0.9)`，被确定性 notify 接住；
- **麦克风 live 是通的**：`sounddevice` 真录 + `faster-whisper` 真转写已验证（TTS wav），只是演示 22 秒里没有真人对着麦说话；可通过 `PA51_MIC_DEVICE` 选具体输入设备（如 `2` = 麦克风阵列 Realtek）；
- 真实 3B 对真实屏幕/摄像头摘要的误提醒偏高（30 条里 notify 15 条）——已在 v0.5 误提醒优化中处理（`real_demo_2` 复测见下）；
- 复现：设好 `PA51_LLM_*`、`PA51_WHISPER_DIR` 后执行上面的 `demo-live` 命令。

## v0.5 误提醒优化：批量 prompt 重写 + 6 条示例 + 背景信号守卫 + 非急事提醒守卫

**诊断**（真实 v0.4 回放 21 条误提醒 = 非关键事件被判 notify）：im 群聊/通知 13 条、摄像头摘要 3 条、麦克风 3 条、屏幕摘要 1 条、普通系统遥测 1 条。两类原因：

1. 旧批量 prompt 只有一句「notify=立刻提醒(紧急/风险/找用户)」——「找用户」让 3B 把任何跟用户沾边的闲聊、摘要、遥测都判成 notify；
2. 屏幕 / 摄像头 / 普通遥测这类**环境背景信号**在架构上进入批量前已经过急事判定（既没过阈值 `priority_hint < 0.9`，也不含紧急词），本就不该被模型再判 notify。

**三个改动**：

- `batching.py`：重写 `BATCH_SYSTEM_PROMPT`——四类路由给清晰定义（notify 只限正在发生的紧急/风险；digest 含群公告、会议改期、审批、客户询价、『帮我记一下/提醒我』；ignore 广告营销；silent 闲聊 / 单字回复 / 普通遥测 / 屏幕摄像头摘要），去掉「找用户」，加 6 条紧凑示例（群通知→digest、哈哈哈哈→silent、CPU 24%→silent、阈值报警→notify、广告→ignore、提醒我→digest），并写明「拿不准就 silent」。
- `processor.py`：新增**背景信号守卫** `BACKGROUND_KINDS = {screen_caption, frame_summary, telemetry}`——批量判定后，这三类事件即使模型判 notify 也一律降级 silent（`reason` 末尾标注「背景信号守卫: notify→silent」），把它们交给阈值 / 急事确定性通道处理。
- `processor.py`：新增**非急事提醒守卫** `DIGEST_GUARD_KINDS = {reminder, notification}`——批量里的日历/待办提醒、系统通知被判 notify 时降级 digest（同一依据：能进批量说明既不紧急也不是阈值报警，应该是「进汇总」而不是「打断用户」；`reason` 标注「非急事提醒守卫: notify→digest」）。
- `llm/client.py`：Mock 的批量派发关键字改为「对这批事件」（适配新 prompt 措辞）。

**Prompt A/B 实验**（`scripts/exp_batch_prompt.py`，真实 qwen2.5-3b，四场景共 15 个批次，结果 `data/exp/batch_prompt/ab1.json`；只统计批次内事件，确定性分流的部分各变体一致不参与差异）：

| 变体 | 批次内准确率 | 误提醒数（批次内） |
|---|---|---|
| 旧 prompt | 58.0% | 28 |
| P1：只重写规则定义 | 60.6% | 23 |
| **P2：规则定义 + 6 条示例** | **73.0%** | **9** |

结论：只靠规则描述效果有限，**少量示例是主要增益来源**。

**四场景真实复测（优化前 → 两轮收敛后）**：

| 场景 | 路由准确率 | 关键召回 | 误提醒率 | Token（合计） |
|---|---|---|---|---|
| 01_daily_low | 42.4% → **63.6%** | 100% → 100% | 22.6% → **3.2%** | 1,862 → 3,012 |
| 02_burst_storm | 65.0% → **87.2%** | 100% → 100% | 5.2% → **0.9%** | 1,106 → 1,955 |
| 03_duplicate | 73.2% → **78.0%** | 100% → 100% | 7.5% → **0.0%** | 447 → 892 |
| 04_urgent_insert | 50.0% → **71.0%** | 100% → 100% | 13.9% → **5.6%** | 1,173 → 2,077 |
| **合计** | 60.7% → **79.5%** | 100% → 100% | 21 条 → **4 条** | 4,588 → **7,936**（对 B0 50,445：−90.9% → **−84.3%**） |

- 两轮收敛过程：第一轮（prompt + 背景信号守卫）把误提醒 21 → 6 条、准确率 60.7% → 78.2%；第二轮**非急事提醒守卫**（reminder/notification → digest）再把 6 → **4 条**、准确率 78.2% → **79.5%**（`03_duplicate` 误提醒归零）。
- 误提醒按指标口径（非关键被判 notify）最终剩 4 条：其中 01 的 1 条是 gold 路由本为 notify 的「紧急，下午的演示提前到 13:30」（口径差异），真正判错 3 条——burst 1 条群通知（应 digest）、urgent 2 条 im 短句（「哈哈」「明天上午有空吗」应 silent）。
- 逐场景数据来自 `data/runs/v04_*.summary.json` 与 `real_compare_table.md`，16 个真实场景 `verify_runs.py` **PASS=16 FAIL=0**。

**真机 live 复测**（`data/live/real_demo_2`）：`demo-live --seconds 20 --sources screen,system,camera --llm openai --chat-at 3 --chat-text "把「崩溃」加进紧急关键词"` → 27 条事件（screen 8 / system 9 / camera 10），LLM 调用 4（3 批 + 1 Chat），事件侧 Token 1,572，路由 **notify 3 / digest 15 / silent 4 / ignore 5**。3 条 notify 全部是阈值直判（CPU 超 90%，`priority_hint=0.9`，0 Token）；对比优化前 `real_demo_1` 的 30 条里 notify 15（其中 13 条来自批量模型误判）——**批量模型判出的 notify 从 13 条降到 0 条**。

**代价与局限**：

- prompt 变长 → 每批约多 230 prompt Token，总 Token 降幅从 90.9% 收缩到 84.3%（仍 >80% 门槛）；
- 误提醒没归零：`04_urgent_insert` 仍有 2 条 im 短句（「哈哈」「明天上午有空吗」）被模型判 notify，`02_burst_storm` 有 1 条群通知（应 digest）被误判；`03_duplicate` 已归零；
- live 里 screen / camera 事件被模型打到 digest 的仍不少（旧是 notify，降级后不会打扰但会进汇总，离「背景全 silent」还有距离）。

**测试**：新增 `test_background_signal_guard_downgrades_notify` 与 `test_reminder_and_notification_guard_downgrade_to_digest`（模型全判 notify 时：背景信号降级 silent、日历提醒/系统通知降级 digest、普通 im 保留 notify），单测 29 → **31 个全过**。

### 跨模型对照：qwen2.5-7b:latest（同版本、同规则、并发 1）

只把模型从 3B 换成 7B 重跑四场景（`data/runs_7b/`，18 次调用，约 6 分钟 CPU）：

| 场景 | 3B → 7B 准确率 | 3B → 7B 误提醒率 | 3B → 7B Token | 3B → 7B 等待 p95 ms |
|---|---|---|---|---|
| 01_daily_low | 63.6% → **84.9%** | 3.2% → 3.2% | 3,012 → 3,074 | 26,713 → 54,379 |
| 02_burst_storm | 87.2% → **90.6%** | 0.9% → 0.0% | 1,955 → 2,000 | 7,926 → 22,200 |
| 03_duplicate | 78.0% → **87.8%** | 0.0% → 0.0% | 892 → 918 | 3,523 → 10,886 |
| 04_urgent_insert | 71.0% → **73.7%** | 5.6% → 0.0% | 2,077 → 2,158 | 13,648 → 42,079 |
| **合计** | 79.5% → **86.5%** | 1.8%（4 条）→ **0.5%（1 条）** | 7,936 → 8,150（对 B0 −83.8%） | — |

- 调用数同为 18、关键召回同为 100%；7B 的 1 条「误提醒」是同口径差异的「紧急，下午的演示提前到 13:30」，真正误判为 0；
- 代价是 CPU 延迟约 1.6—3 倍：3B 是低配算力下的可用下限，7B 是质量档，框架换模型不需要改代码；
- 核对：`python scripts/verify_runs.py --dir data/runs_7b --only real` → **PASS=4 FAIL=0**；对照表 `data/runs/compare_3b_vs_7b.md`（`scripts/cross_model_compare.py` 生成）。

## 路线图（对照课题 5.1）

- [x] 事件 schema + 校验
- [x] 回放 JSONL 格式 + 合成回放数据（4 场景）
- [x] 5 个适配器接口（回放为主，system live 可用）
- [x] B0 基线最小可跑版本（Mock / OpenAI 兼容 + 并发网关 + 指标）
- [x] v0.2：RuleSet 预过滤 + EventStore 去重接入主线 + B0 对比（真实 qwen2.5-3b：总 Token −30.9%）
- [x] v0.3：聚合攒批 + 增量上下文 + 批量路由判定 + 急事插队（真实 qwen2.5-3b：总 Token **−88.8%**，调用 229 → 23）
- [x] 真实 Ollama 复测（qwen2.5-3b:latest，四场景 × 三版本，替换 Mock 数字，旧结果归档 runs_mock_backup）
- [x] v0.4（第一部分）：`priority_hint ≥ 0.9` 阈值报警确定性 notify → 02_burst_storm 关键召回 50% → 100%（真实 qwen2.5-3b：总 Token **−90.9%**，调用 229 → 18，16 场景 PASS=16）
- [x] v0.4（第二部分）：Chat 自然语言定制规则（即时生效）+ 非阻塞 Chat 验证（真实 qwen2.5-3b：Chat 等待 14.5 s → 6.5 s；12 条事件按新规则直接忽略；22 个单测全过）
- [x] v0.5（第一项）：Chat 四类规则语料真实 qwen2.5-3b 验证（静默时段 / 紧急词 / 邮件汇总 / 忽略）+ ops 依据守卫 `sanitize_ops`（4/4 PASS，23 个单测）
- [x] v0.5（第二项）：误提醒率优化——批量 prompt 重写 + 6 条示例 + 背景信号守卫 + 非急事提醒守卫（真实 qwen2.5-3b：误提醒 21 → 6 → **4 条**，路由准确率 42.4/65.0/73.2/50.0% → **63.6/87.2/78.0/71.0%**，Token 降幅 90.9% → 84.3% 仍 >80%；live notify 15 → 3 全为阈值直判；31 个单测）
- [x] v0.5（第三项）：Chat 规则语料改写泛化——12 条改写语料首轮 11/12，补 prompt 意图区分 + 通用意图词守卫后 **12/12**（基础 4/4 同步复测通过）
- [x] 跨模型对照：qwen2.5-7b vs 3B 同版本四场景（调用 18 不变、关键召回 100%、准确率 79.5% → 86.5%、误提醒 4 → 1 条、Token 7,936 → 8,150；7B 运行 PASS=4）
- [x] Demo 录制脚本 [`docs/demo-recording-script.md`](docs/demo-recording-script.md) + 一键演示脚本 `scripts/showcase_live.ps1`
- [x] W1：真机 live 适配器（screen / system / camera / mic）+ `demo-live` 22 秒四源 demo（screen 9 / system 10 / camera 11 条；阈值直判真实触发 2 次；29 个单测）
- [x] Demo 演示视频（口播版）：[`docs/assets/pa51-demo.mp4`](docs/assets/pa51-demo.mp4)（4:22，由 `scripts/make_demo_video.py` 生成：幻灯片 + Windows 中文配音，数字与终端片段取自真实运行结果）
- [ ] 真人录屏版 Demo / 真人说话补录 mic（可选；`docs/demo-recording-script.md` 已备）
- [x] Phase 3（部分）：对照实验报告 [`docs/experiment-report.md`](docs/experiment-report.md)
- [x] 双平台开源互链：GitHub 仓库 + 魔搭数据集 <https://modelscope.cn/datasets/w1234561huu/pa51-benchmark>（README 挂 `Open in ModelScope` 徽章）
- [ ] Phase 3（其余）：真人录屏版 Demo（可选替换口播版）

## 文档

- 对照实验报告（评测基准 / 消融 / Chat / live / 误提醒优化）：[`docs/experiment-report.md`](docs/experiment-report.md)
- 事件 schema 与回放格式：[`docs/schema-and-replay.md`](docs/schema-and-replay.md)
- 魔搭数据集发布指南（准备材料 / 上传方式 / 互链验收）：[`docs/modelscope-publish-guide.md`](docs/modelscope-publish-guide.md)
- 魔搭数据集卡片草稿（发布时的 README 原文）：[`docs/modelscope-dataset-card.md`](docs/modelscope-dataset-card.md)
- Demo 录制脚本（分镜 / 旁白 / 一键演示命令）：[`docs/demo-recording-script.md`](docs/demo-recording-script.md)
- Demo 视频（口播版）：[`docs/assets/pa51-demo.mp4`](docs/assets/pa51-demo.mp4)（生成脚本 `scripts/make_demo_video.py`）
- 复现 Notebook（回放基准 + Mock 流水线 + 真实对比结论）：[`notebooks/pa51_replay_demo.ipynb`](notebooks/pa51_replay_demo.ipynb)
- 最终交付自检清单（对照赛题硬性要求 + 提交前检查）：[`docs/submission-checklist.md`](docs/submission-checklist.md)

## 开源地址与许可

- GitHub：<https://github.com/n77793899-spec/pa51>
- 许可：MIT，见 [`LICENSE`](LICENSE)；欢迎 Issue / PR 复现或改进。
- 魔搭社区数据集：[`w1234561huu/pa51-benchmark`](https://modelscope.cn/datasets/w1234561huu/pa51-benchmark)（4 个子集、33 个文件、约 157 KB；README 顶部已挂 `Open in ModelScope` 徽章）。
