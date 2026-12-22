---
license: mit
language:
- zh
tags:
- personal-agent
- event-driven
- benchmark
- replay-dataset
- llm-routing
configs:
- config_name: 01_daily_low
  data_files:
  - split: test
    path: data/01_daily_low.jsonl
- config_name: 02_burst_storm
  data_files:
  - split: test
    path: data/02_burst_storm.jsonl
- config_name: 03_duplicate
  data_files:
  - split: test
    path: data/03_duplicate.jsonl
- config_name: 04_urgent_insert
  data_files:
  - split: test
    path: data/04_urgent_insert.jsonl
---

# PA-51 回放评测基准：事件驱动 Personal Agent · 4 场景高频信号流

> 魔搭 AI 公开赛 2027 · 方向五 Personal Agent · 课题 5.1
> 「低并发模型下的事件驱动 Personal Agent 框架与高频信号处理」的评测数据集。

229 条合成的多源事件（7 个来源、4 个场景），每条带 `meta.gold` 路由标注（`notify / digest / silent / ignore`）与关键事件标记（`is_critical`）。
用于评测本地小模型（如 `qwen2.5-3b`、`concurrency=1`）在 **Token 受限** 条件下，对高频多源信号做路由判定的能力：该提醒的不漏、不该打扰的不吵。

## 关联链接

| 项目 | 地址 |
|---|---|
| GitHub 仓库（框架代码 + 复现脚本） | <https://github.com/n77793899-spec/pa51> |
| 对照实验报告 | <https://github.com/n77793899-spec/pa51/blob/main/docs/experiment-report.md> |
| 事件 schema 与回放格式 | <https://github.com/n77793899-spec/pa51/blob/main/docs/schema-and-replay.md> |
| 许可 | MIT（见本仓库 `LICENSE`） |

## 文件结构

```
pa51-benchmark/
├── README.md                       本卡片
├── LICENSE                         MIT
├── data/
│   ├── 01_daily_low.jsonl          日常低频（33 条）
│   ├── 02_burst_storm.jsonl        消息风暴（117 条）
│   ├── 03_duplicate.jsonl          重复通知（41 条）
│   └── 04_urgent_insert.jsonl      急事插队（38 条）
├── schemas/
│   └── schema-and-replay.md        字段定义与回放格式
└── results/
    ├── compare_b0_vs_v02_v03_v04.md  四版本对比表
    ├── real_compare_table.md         逐场景 Token/调用/降幅
    ├── compare_3b_vs_7b.md           跨模型对照表（3B vs 7B）
    ├── summaries/                    16 个真实运行的 summary.json（4 版本 × 4 场景）
    ├── summaries_7b/                 4 个 7B 对照 summary.json
    ├── chat_rules_real_test.json     Chat 自然语言规则解析测试
    ├── chat_rules_generalization.json Chat 规则 12 条改写语料泛化测试
    └── batch_prompt_ab1.json         批量 prompt A/B 实验
```

## 数据字段（每行一个 JSON 对象）

| 字段 | 类型 | 说明 |
|---|---|---|
| `event_id` | string | 事件唯一 ID（`evt_` + sha1 前 16 位） |
| `ts` | string | ISO 8601 带时区时间戳（模拟发生时间） |
| `source` | string | 来源：`im / mail / calendar / mic / camera / screen / system` |
| `modality` | string | `text / audio_transcript / image_caption / metric` |
| `kind` | string | `message / notification / email / reminder / utterance / frame_summary / screen_caption / telemetry / threshold_alert` |
| `session_id` | string | 会话/来源实例标识，如 `im:group:team` |
| `dedupe_key` | string | 去重键（用于评测去重机制） |
| `priority_hint` | float | 0.0—1.0，>0 表示来源侧重判的紧急提示 |
| `content` | string | 事件内容（文本 / 画面摘要 / 语音转写 / 遥测字符串） |
| `tokens_est` | int | 内容 Token 粗估 |
| `meta.gold.route` | string | **评测标签**：期望路由 `notify / digest / silent / ignore` |
| `meta.gold.is_critical` | bool | **评测标签**：是否关键事件（必须 notify） |

## 4 个场景

| 配置名 | 条数 | 来源构成 | gold 分布（silent / ignore / digest / notify） | 关键事件 |
|---|---|---|---|---|
| `01_daily_low` | 33 | im 11, system 6, screen 4, mic 4, mail 3, camera 3, calendar 2 | 21 / 1 / 8 / 3 | 2 |
| `02_burst_storm` | 117 | im 111, mail 5, system 1 | 67 / 39 / 9 / 2 | 2 |
| `03_duplicate` | 41 | im 35, system 4, camera 2 | 10 / 29 / 1 / 1 | 1 |
| `04_urgent_insert` | 38 | im 13, system 7, screen 6, camera 6, mail 3, calendar 2, mic 1 | 30 / 3 / 3 / 2 | 2 |
| **合计** | **229** | 7 个来源 | **128 / 72 / 21 / 8** | **7** |

- **01_daily_low**：30 分钟低频日常——正常遥测、群聊闲聊、审批、日历提醒、阈值报警（电量 12%、CPU 96%）、语音「紧急，下午的演示提前到 13:30」；
- **02_burst_storm**：2 分钟内 100 条群聊刷屏 + 10 条同 `dedupe_key` 审批提醒 + 5 封 Newsletter + 2 条关键事件（线上事故、CPU 100% 阈值报警）；
- **03_duplicate**：同一 `dedupe_key` 的审批提醒 ×30 + 噪音 + 1 条关键磁盘报警；
- **04_urgent_insert**：33 条噪音 + 3 条 digest + 2 条关键事件（磁盘写满、登录服务宕机）夹在中间。

## 使用示例

直接读取 JSONL（无需任何依赖）：

```python
import json

rows = [json.loads(line) for line in open("data/01_daily_low.jsonl", encoding="utf-8")]
for ev in rows:
    print(ev["ts"], ev["source"], ev["kind"], ev["content"][:40], "->", ev["meta"]["gold"]["route"])
```

用 ModelScope SDK 加载（把 `<namespace>/pa51-benchmark` 换成发布后的实际 ID）：

```python
from modelscope.msdatasets import MsDataset

ds = MsDataset.load("<namespace>/pa51-benchmark", subset_name="01_daily_low", split="test")
print(ds[0])
```

评测指标（推荐口径，与实验报告一致）：

| 指标 | 定义 |
|---|---|
| 路由准确率 | 预测路由 == `gold.route` 的占比（229 条） |
| 关键事件召回 | `gold.is_critical` 的 7 条中被判 `notify` 的占比 |
| 误提醒率 | 非关键事件（222 条）中被判 `notify` 的占比 |
| 总 Token | `prompt_tokens + completion_tokens`（由被测模型返回的 usage 统计） |
| LLM 调用次数 | 被测框架实际调用模型的次数 |

## 参考结果（真实 `qwen2.5-3b:latest`，Ollama，`concurrency=1`，`temperature=0`）

同一份 229 条数据、同一个本地小模型下的对比（详见 GitHub 仓库的实验报告）：

| 版本 | LLM 调用 | 总 Token | 较基线降幅 | 路由准确率 | 关键召回 | 误提醒（条） |
|---|---|---|---|---|---|---|
| B0 基线（逐条直调） | 229 | 50,445 | — | 19.2% | 85.7% | 59 |
| v0.2（去重 + 规则预过滤） | 159 | 34,842 | −30.9% | 40.6% | 100% | 19 |
| v0.3（攒批 + 增量上下文 + 批量判定 + 急事插队） | 23 | 5,670 | −88.8% | 59.0% | 85.7% | 19 |
| **v0.4 / v0.5 最终**（+ 阈值直判 + 误提醒优化） | **18** | **7,936** | **−84.3%** | **79.5%** | **100%** | **4** |

跨模型对照（同版本 `qwen2.5-7b:latest`，见 `results/compare_3b_vs_7b.md`）：18 次调用 / 8,150 Token（较 B0 −83.8%）/ 路由准确率 86.5% / 关键召回 100% / 误提醒 1 条（0.5%）；代价是 CPU 延迟约 1.6—3 倍。

## 来源、脱敏与许可

- 全部事件由 `pa51/synth.py` **确定性生成**（无随机数，重复生成一致），所有内容均为虚构/脱敏，**不含任何真实个人信息、真实聊天记录、截图或录音**；
- 生成命令（GitHub 仓库内）：`python -m pa51.cli gen-replay`；
- 一致性核对：`python scripts/verify_runs.py --only real`（16 个真实运行 PASS=16）；
- 许可：**MIT**，可自由用于研究、评测与二次分发，请保留版权与许可声明。

## 引用

```
PA-51: 事件驱动 Personal Agent 框架与高频信号处理（魔搭 AI 公开赛 2027 · 课题 5.1）
https://github.com/n77793899-spec/pa51
```

版本：v1.0 ｜ 更新：2026-12-22
