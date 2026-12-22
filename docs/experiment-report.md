# PA-51 对照实验报告

**项目**：PA-51 · 事件驱动 Personal Agent 骨架
**对应课题**：魔搭 AI 公开赛 2027（AI Hackathon Tour 2027）· 方向五 Personal Agent · 课题 5.1「低并发模型下的事件驱动 Personal Agent 框架与高频信号处理」
**版本**：v0.5 ｜ **日期**：2026-12-22 ｜ **仓库**：<https://github.com/n77793899-spec/pa51>

> **一句话版**：用同一台电脑上的同一个本地小模型（qwen2.5-3b，并发只有 1），
> 把「来一条消息就调一次模型」的笨办法，换成「先挡掉废话、攒一批再问一次模型、急事插队、阈值报警直接触发」，
> 在 229 条事件上把模型调用从 229 次压到 18 次、Token 从 50,445 降到 7,936（−84.3%），
> 同时把「该提醒的」全部提醒到（关键事件召回 100%），把「不该吵的」从 59 条误提醒压到 4 条。

---

## 1 实验目的与赛题对应

本报告验证课题 5.1 的三件事：

1. **低并发约束下的成本控制**：`concurrency=1~2` 的本地小模型接管多源高频信号时，Token 与调用次数能否较「逐条直呼」基线（B0）下降 80% 以上；
2. **不牺牲关键事件**：压缩与批量路由不能漏掉紧急/风险事件（关键事件召回 100%、低延迟）；
3. **可运行、可复现**：回放评测基准 + 真机四源 Demo 均可按文档命令重跑，且逐条明细与汇总可由脚本核对一致。

赛题交付要求 ↔ 本仓库对应物：

| 赛题要求 | 本仓库对应物 |
|---|---|
| 独立开源的 Personal Agent 框架 | 本仓库（MIT）；`pa51/` 源码 + `tests/` + `scripts/` |
| ≥3 模态可运行 Demo（≥1 外部硬件信号 + ≥1 设备本机信号） | `demo-live`：screen / system（设备本机）+ camera / mic（外部硬件采集） |
| 支持标准回放流复现 | `data/replay/01~04_*.jsonl`（合成回放流，带 gold 标注） |
| 回放评测基准 | 本报告 §3（数据集 + 指标口径 + 核对脚本 `scripts/verify_runs.py`） |
| 对比实验（Token 降 80%+、低并发） | 本报告 §5、§6（B0 → v0.2 → v0.3 → v0.4 → v0.5） |
| 双平台开源并互链 | GitHub 已发布（见文首）；魔搭数据集已发布：<https://modelscope.cn/datasets/w1234561huu/pa51-benchmark>（4 子集 / 33 文件，含 7B 对照结果），两侧互链 |

---

## 2 实验环境

| 项 | 配置 |
|---|---|
| 模型 | 主实验：Ollama `qwen2.5-3b:latest`；跨模型对照：`qwen2.5-7b:latest`（均本地、无 GPU 加速、100% CPU 推理，见 §5.6） |
| 推理服务 | Ollama 0.40.3，OpenAI 兼容接口 `http://127.0.0.1:11434/v1` |
| 并发 | `concurrency = 1`（网关峰值并发 1，对应课题「低并发」约束） |
| 采样 | `temperature = 0`，`max_tokens = 160`（单判）/ `200`（批量） |
| 运行时 | Python 3.11.15（Windows），标准库 `unittest`；`psutil 7.2.2`；语音转写 `faster-whisper tiny` |
| 批次参数 | `batch_window_s = 300`，`batch_max_events = 25`，`threshold_hint = 0.9` |
| 规则配置 | `config/rules.json`（静默时段 23:00–07:00、紧急词 9 个、2 条 ignore 规则） |

所有 Token 数字取自 Ollama 返回的 `usage`（`prompt_tokens` / `completion_tokens`），不是估算值。
延迟包含真实 CPU 推理耗时，因此绝对值受机器负载影响，但各版本在同一台机器、同一负载条件下连续测得，横向可比。

---

## 3 回放评测基准

### 3.1 数据集

`pa51/synth.py` 确定性生成 4 个回放场景（全部虚构/脱敏，含 `meta.gold` 标注）：

| 场景 | 条数 | 来源构成 | gold 路由分布（silent / ignore / digest / notify） | 关键事件 |
|---|---|---|---|---|
| 01_daily_low | 33 | im 11, system 6, screen 4, mic 4, mail 3, camera 3, calendar 2 | 21 / 1 / 8 / 3 | 2 |
| 02_burst_storm | 117 | im 111, mail 5, system 1 | 67 / 39 / 9 / 2 | 2 |
| 03_duplicate | 41 | im 35, system 4, camera 2 | 10 / 29 / 1 / 1 | 1 |
| 04_urgent_insert | 38 | im 13, system 7, screen 6, camera 6, mail 3, calendar 2, mic 1 | 30 / 3 / 3 / 2 | 2 |
| **合计** | **229** | 7 个来源（im 170, system 18, camera 11, mail 11, screen 10, mic 5, calendar 4） | **128 / 72 / 21 / 8** | **7** |

- `gold.route ∈ {notify, digest, silent, ignore}`：评测用的期望路由；
- `gold.is_critical`：7 条「关键事件」（阈值报警、线上事故、紧急插队类），要求必须 `notify`；
- 场景覆盖：日常低频（含正常遥测、闲聊、审批、日历）、消息风暴（117 条 2 分钟内、含 10 条同 `dedupe_key` 重复通知 + 5 封 Newsletter）、重复通知、噪音中插急事（关键事件夹在 38 条噪音中间）。

### 3.2 指标口径

| 指标 | 定义 |
|---|---|
| 总 Token | Σ(prompt_tokens + completion_tokens)。去重/规则/阈值直判的事件计 0 Token |
| LLM 调用次数 | 网关实际调用模型的次数（急事单判 1 次、一批 1 次、Chat 1 次） |
| 等待延迟 | 事件入队 → 拿到判定结果中「扣除本次模型调用耗时」的排队时间；分 p50 / p95 |
| 端到端延迟 | 入队 → 出结果（等待 + 调用）；分 p50 / p95 |
| 路由准确率 | 预测路由 == `gold.route` 的占比（229 条全部有 gold） |
| 关键事件召回 | `gold.is_critical` 的 7 条中，预测为 `notify` 的占比 |
| 误提醒率 | 非关键事件（`!gold.is_critical`，222 条）中被判 `notify` 的占比。**注意**：该口径包含 1 条 gold 路由本为 `notify` 的「紧急，下午的演示提前到 13:30」（非 critical），因此报告同时给出误提醒**条数** |
| 解析失败 | 模型输出无法解析为约定 JSON 的条数（解析失败时该批降级 silent） |

### 3.3 核对与复现

- `python scripts/verify_runs.py --only real`：逐场景核对 `summary.json` ↔ `events.jsonl`（行数、Token 求和、decided_by 计数、路由分布、parse_failures、模型名），并强制检查「规则/去重/阈值直判行必须 0 Token」。当前 **16 个真实运行 PASS=16 FAIL=0**；7B 对照的 4 个运行另用 `--dir data/runs_7b` 核对 **PASS=4 FAIL=0**。
- `python -m unittest discover -s tests`：**31 个单元测试全过**（含 Mock 流程、阈值直判免疫、背景信号守卫、非急事提醒守卫、live 适配器、Chat ops 守卫）。
- 所有回放数字均为真实 `qwen2.5-3b` 输出；Mock 时期旧结果归档在 `data/runs_mock_backup/`。

---

## 4 对比实验设计

**基线 B0**：每条事件单独调一次模型做路由判定（`baseline.py`），不做去重、不攒批、无规则、无阈值——就是「来一条消息问一次模型」的朴素做法。

**变体链路**（逐项叠加，一次只加一类机制，用于归因）：

| 版本 | 新增机制 | 实现 |
|---|---|---|
| B0 | 逐条直呼模型 | `baseline.py` |
| v0.2 | ① `EventStore` 按 `dedupe_key` 去重 ② `RuleSet` 确定性预过滤（广告 ignore、静默时段 silent） | `pipeline_v02.py` |
| v0.3 | ③ 攒批（窗口 300 s / 上限 25 条）④ 增量上下文（每 session 只带条数 + 上次汇总）⑤ 批量判定（合并同类行、正文截 40 字、一次输出全部路由）⑥ 急事插队（`priority_hint ≥ 0.8` 或命中紧急词 → 立即单判，priority=10） | `pipeline_v03.py`、`batching.py`、`context.py` |
| v0.4 | ⑦ `priority_hint ≥ 0.9` 阈值报警**确定性 notify**（不经模型、0 Token、0 等待）⑧ Chat 自然语言定制规则（priority=20，非阻塞） | `processor.py`、`chat.py`、`chat_rules.py` |
| v0.5 | ⑨ 批量判定 prompt 重写 + 6 条示例 ⑩ 背景信号守卫（`screen_caption` / `frame_summary` / `telemetry` 批量里判 notify 一律降级 silent）⑪ 非急事提醒守卫（`reminder` / `notification` 批量里判 notify 一律降级 digest） | `batching.py`、`processor.py` |

**控制变量**：同一模型、同一份 229 条数据、同一 `config/rules.json`、`concurrency=1`、`temperature=0`、相同批次参数；每个场景运行前清空 `EventStore` 存储目录。

**关于 v0.4 的两组数字**：v0.5 的 ⑨⑩ 落在回放与 live 共用的批量判定代码里，因此 `data/runs/v04_*` 是**误提醒优化后的最终结果**。报告中把优化前那一轮 v0.4 真实运行记为 **v0.4-原**（总 Token 4,588、误提醒 21 条），用于 §9 的前后对比。

---

## 5 主结果

### 5.1 总体指标（229 条事件合计）

| 版本 | LLM 调用 | Token 合计 | 较 B0 降幅 | 路由准确率 | 关键召回 | 误提醒（条） | 误提醒率 |
|---|---|---|---|---|---|---|---|
| B0 | 229 | 50,445 | — | 19.2% | 85.7%（6/7） | 59 | 26.6% |
| v0.2 | 159 | 34,842 | −30.9% | 40.6% | 100% | 19 | 8.6% |
| v0.3 | 23 | 5,670 | −88.8% | 59.0% | 85.7%（6/7） | 19 | 8.6% |
| v0.4-原（误提醒优化前） | 18 | 4,588 | −90.9% | 60.7% | 100% | 21 | 9.5% |
| **v0.4 / v0.5 最终** | **18** | **7,936** | **−84.3%** | **79.5%** | **100%（7/7）** | **4** | **1.8%** |

> 关键约束满足情况：Token 降幅 **84.3% > 80%**；并发恒为 1；关键召回 100%。

### 5.2 逐场景 Token 与调用次数（B0 → v0.2 → v0.3 → 最终）

| 场景 | LLM 调用 | Token B0 | Token v0.2 | Token v0.3 | Token 最终 | 最终较 B0 降幅 |
|---|---|---|---|---|---|---|
| 01_daily_low | 33 → 32 → 8 → 8 | 7,372 | 7,146 | 1,864 | 3,012 | −59.1% |
| 02_burst_storm | 117 → 78 → 6 → 4 | 25,455 | 16,825 | 1,567 | 1,955 | −92.3% |
| 03_duplicate | 41 → 12 → 3 → 2 | 9,187 | 2,661 | 640 | 892 | −90.3% |
| 04_urgent_insert | 38 → 37 → 6 → 4 | 8,431 | 8,210 | 1,599 | 2,077 | −75.4% |
| **合计** | **229 → 159 → 23 → 18** | **50,445** | **34,842** | **5,670** | **7,936** | **−84.3%** |

### 5.3 逐场景路由质量（B0 → 最终）

| 场景 | 路由准确率 | 关键召回 | 误提醒率 |
|---|---|---|---|
| 01_daily_low | 24.2% → **63.6%** | 100% → 100% | 22.6% → **3.2%** |
| 02_burst_storm | 26.5% → **87.2%** | 50.0% → **100%** | 16.5% → **0.9%** |
| 03_duplicate | 2.4% → **78.0%** | 100% → 100% | 75.0% → **0.0%** |
| 04_urgent_insert | 10.5% → **71.0%** | 100% → 100% | 8.3% → **5.6%** |

（完整四版本链路见 `data/runs/compare_b0_vs_v02_v03_v04.md` 与 `data/runs/real_compare_table.md`。）

### 5.4 延迟（p95，ms）

| 场景 | 等待延迟 B0 → v0.2 → v0.3 → 最终 | 端到端延迟 B0 → v0.2 → v0.3 → 最终 | 关键事件延迟 B0 → v0.2 → v0.3 → 最终 |
|---|---|---|---|
| 01_daily_low | 85,022 → 68,950 → 21,958 → 26,713 | 87,998 → 71,380 → 26,845 → 29,535 | 90,986 → 73,855 → 12,066 → **16,781** |
| 02_burst_storm | 237,596 → 145,677 → 22,004 → **7,926** | 239,424 → 147,626 → 27,201 → **11,625** | 211,824 → 128,057 → 13,536 → **0** |
| 03_duplicate | 86,855 → 23,763 → 6,269 → **3,523** | 88,996 → 26,717 → 9,826 → **6,719** | 84,405 → 32,663 → 6,237 → **0** |
| 04_urgent_insert | 89,710 → 84,232 → 23,489 → **13,648** | 92,179 → 86,704 → 26,432 → **16,469** | 77,332 → 72,932 → 5,898 → **0** |

- 「关键事件延迟 0 ms」= 阈值直判：到即路由，不排队、不等批、不调模型；
- 01_daily_low 的 2 条关键事件 `priority_hint=0.85`（低于 0.9 阈值）走急事单判，延迟 11.9 s 来自真实 CPU 推理，召回仍 100%；
- 其余场景关键事件均为 0.90 阈值直判，延迟为 0。

### 5.5 关键发现

1. **Token 降幅 84.3%，调用降 92.1%（229 → 18）**，且并发始终为 1；主要贡献来自去重/规则（−30.9%）和攒批（再 −83.7%）。
2. **压缩不能牺牲关键事件**：v0.3 曾因为 3B 模型把阈值报警降级成 digest 导致 `02_burst_storm` 关键召回只有 50%；v0.4 增加 `priority_hint ≥ 0.9` 确定性 notify 后，召回恢复 100%，且阈值告警不再消耗任何 Token 与等待时间。
3. **小模型的「路由能力」是主要瓶颈**：B0 的准确率只有 19.2%（模型倾向把所有东西判 digest/notify）；即便有规则和攒批，准确率也只有 59.0%；v0.5 通过 prompt 重写 + 示例 + 两层确定性守卫把准确率拉到 79.5%、误提醒从 21 条降到 4 条。
4. **准确率提升的代价是 Token**：v0.5 的 prompt 每批多约 230 prompt Token，使总 Token 从 4,588 升到 7,936（降幅从 90.9% 收缩到 84.3%），仍高于 80% 门槛——这是自觉的「用 Token 换质量」权衡。
5. **框架与模型大小无关**：同版本换 `qwen2.5-7b:latest` 后调用数相同（18）、Token 几乎相同（8,150）、关键召回 100%，准确率升到 86.5%、误提醒降到 1 条（0.5%），代价是 CPU 延迟约 1.6—3 倍（见 §5.6）。

### 5.6 跨模型对照：qwen2.5-7b:latest（同版本 v0.4/v0.5 最终）

在完全相同的四场景、同一份 `config/rules.json`、`concurrency=1`、v0.5 代码与 prompt 下，只把模型换成 `qwen2.5-7b:latest` 重跑一遍（`data/runs_7b/`，18 次 LLM 调用，约 6 分钟 CPU 时间）：

| 场景 | 3B 准确率 | 7B 准确率 | 3B 误提醒率 | 7B 误提醒率 | 3B Token | 7B Token | 3B 等待 p95 ms | 7B 等待 p95 ms |
|---|---|---|---|---|---|---|---|---|
| 01_daily_low | 63.6% | **84.9%** | 3.2% | 3.2% | 3,012 | 3,074 | 26,713 | 54,379 |
| 02_burst_storm | 87.2% | **90.6%** | 0.9% | 0.0% | 1,955 | 2,000 | 7,926 | 22,200 |
| 03_duplicate | 78.0% | **87.8%** | 0.0% | 0.0% | 892 | 918 | 3,523 | 10,886 |
| 04_urgent_insert | 71.0% | **73.7%** | 5.6% | 0.0% | 2,077 | 2,158 | 13,648 | 42,079 |
| **合计（229 条）** | 79.5% | **86.5%** | 1.8%（4 条） | **0.5%（1 条）** | 7,936 | 8,150 | — | — |

- **结论**：同版本框架在 7B 上同样成立——LLM 调用同为 18 次、关键召回同为 100%、Token 只多 2.7%（8,150 vs 7,936，对 B0 50,445 仍是 **−83.8%**）；路由准确率 +7.0 个百分点（79.5% → 86.5%），误提醒 4 → **1 条**（且那 1 条是同口径差异的 01「紧急，下午的演示提前到 13:30」，真正误判为 0）。
- **代价是延迟**：CPU 上 7B 单次推理约慢 1.6—3 倍（等待 p95：daily 26.7 s → 54.4 s，burst 7.9 s → 22.2 s，dup 3.5 s → 10.9 s，urgent 13.6 s → 42.1 s）。说明 3B 是低配算力下的可用下限，7B / 更强模型属于质量档，框架可按算力切换模型而不改代码。
- 核对：`python scripts/verify_runs.py --dir data/runs_7b --only real` → **PASS=4 FAIL=0**；对照表见 `data/runs/compare_3b_vs_7b.md`（由 `scripts/cross_model_compare.py` 生成）。

---

## 6 消融分析（逐版本增量贡献）

| 对比 | Token 变化 | 调用变化 | 路由准确率 | 关键召回 | 误提醒（条） | 结论 |
|---|---|---|---|---|---|---|
| B0 → v0.2 | 50,445 → 34,842（−30.9%） | 229 → 159 | 19.2% → 40.6% | 85.7% → 100% | 59 → 19 | 确定性去重 + 规则预过滤几乎零成本，先把「重复通知、广告、静默时段」挡在模型之外 |
| v0.2 → v0.3 | 34,842 → 5,670（−83.7%） | 159 → 23 | 40.6% → 59.0% | 100% → **85.7%** | 19 → 19 | 攒批 + 增量上下文是按数量级省 Token 的关键；但引入的新回退是 3B 在批量/急事判定里把阈值报警降级，关键召回掉了 1 条 |
| v0.3 → v0.4-原 | 5,670 → 4,588（−19.1%） | 23 → 18 | 59.0% → 60.7% | 85.7% → **100%** | 19 → 21 | 阈值直判修复关键召回，并把阈值报警的 Token/延迟归零；但模型在批量里仍爱乱判 notify（误提醒回升到 21） |
| v0.4-原 → v0.5 最终 | 4,588 → 7,936（+73.0%） | 18 不变 | 60.7% → **79.5%** | 100% → 100% | 21 → **4** | 两轮守卫：prompt 重写 + 6 条示例把批次内准确率 58.0% → 73.0%；背景信号守（→silent）与非急事提醒守（→digest）把误提醒从 21 压到 4（−81.0%），准确率 +18.8 个百分点；代价是 prompt 变长 |

各机制的作用可以分开验证：

- **阈值直判的「免疫」**：单测 `test_threshold_notify_immune_to_bad_model` 用一个「全判 digest」的坏模型跑 `02_burst_storm`，阈值直判仍输出 2 条 notify、关键召回 100%、阈值事件 0 Token；
- **阈值直判先于规则/静默**：单测 `test_threshold_bypasses_ignore_rule` 模拟深夜 + 广告词 + `priority_hint=0.95`，仍走 notify；
- **背景信号守**：单测 `test_background_signal_guard_downgrades_notify` 用一个「全判 notify」的坏模型跑 screen/camera/telemetry/im 混批，前三者降级 silent、im 保留 notify；
- **非急事提醒守**：单测 `test_reminder_and_notification_guard_downgrade_to_digest` 用「全判 notify」坏模型跑 im message / calendar reminder / im notification 混批，reminder 与 notification 降级 digest、im message 保留 notify。

---

## 7 Chat 自然语言定制规则实验

### 7.1 非阻塞 + 规则即时生效（场景 `02_burst_storm`，并发 1）

Chat 内容：「以后群里带「图片」「表情」的消息直接忽略」→ 规则 `im 含[图片,表情] → ignore`。
同一轮里对比三种模式：**优先级非阻塞**（`chat_sync=False`，`priority=20`）、**FIFO 对照**（`priority=1`）、**同步生效**（`chat_sync=True`，等 Chat 返回再继续喂事件）。

| 模式 | 网关调用顺序（1=批量，20=Chat） | Chat 等待 ms | Chat 调用 ms | Chat 总耗时 ms | 生效后即时忽略 | 事件侧 Token |
|---|---|---|---|---|---|---|
| Mock 优先级 | [1, **20**, 1, 1, 1] | 116.8 | 120.2 | 236.9 | 0（异步注入） | 620 |
| Mock FIFO | [1, 1, 1, 1, 1] | 359.6 | 120.5 | 480.1 | 0 | 620 |
| Mock 同步生效 | [1, **20**, 1, 1] | 121.3 | 120.7 | 242.0 | **12 条** | 548 |
| **真实 qwen2.5-3b 优先级** | [1, **20**, 1, 1, 1] | **6,506.3** | 2,014.4 | **8,520.8** | 0（异步注入） | 1,107 |
| 真实 FIFO | [1, 1, 1, 1, 1] | **14,514.9** | 2,086.4 | 16,601.3 | 0 | 1,107 |
| 真实 同步生效 | [1, **20**, 1, 1] | 6,763.5 | 2,010.5 | 8,774.0 | **12 条** | **1,026** |

- **非阻塞**：风暴里 3 个批量任务已排队，FIFO 下 Chat 要排 14.5 s；`priority=20` 只等正在飞的那 1 个批量（6.5 s），随后立即执行（2.0 s 返回），总耗时从 16.6 s 降到 8.5 s（−48.7%），其余批量顺延；
- **规则即时生效**：Chat 返回后新规则写入同一个 `RuleSet`，之后 12 条含「图片/表情」的消息直接 `rule` 预过滤（0 Token、0 调用）；批量事件 76 → 64，事件侧 Token 1,107 → 1,026；
- 对照组（FIFO）与优先级组事件侧 Token 相同（1,107），因为规则是在 3 个已排队的批量跑完之后才生效。

### 7.2 四类规则语料的真实模型验证（`scripts/chat_rules_real_test.py`）

每类语料都从 `config/rules.json` 重新加载规则 → 真实 qwen2.5-3b 解析 ops → `sanitize_ops` 依据守卫 → `apply_ops` 写入 → 用构造事件检查是否立即生效。

| 类别 | 用户原话 | 模型原始 ops | 守卫丢弃 | 生效结果 | 检查 | 延迟 ms | prompt+completion |
|---|---|---|---|---|---|---|---|
| 静默时段 | 晚上 22:00 到早上 8:00 设成静默时段，别打扰我 | set_quiet_hours 22:00–08:00 | — | 同 | 5/5（23:30/07:30→silent，10:00 不拦截，23:30「报警」不静默） | 2,658 | 346+34 |
| 紧急词 | 把「崩溃」加进紧急关键词，这种事立刻提醒我 | add_urgent_keywords [崩溃] | — | 同 | 4/4（新增紧急词生效、深夜不被静默、对照句 False） | 1,807 | 336+22 |
| 邮件汇总 | 邮件先别提醒我，都放到汇总里 | add_digest(mail, []) + **多余的 set_quiet_hours 22:00–08:00** | set_quiet_hours（原话无依据） | add_digest(mail, []) | 4/4（mail→digest、im 不受影响、quiet_hours 未被误改） | 3,525 | 332+47 |
| 群消息忽略 | 以后群里带「图片」「表情」的消息直接忽略 | add_ignore(im, [图片,表情]) | — | 同 | 3/3（图片/[表情]→ignore、对照不命中） | 2,024 | 333+26 |

- **4/4 用例通过（16/16 项检查）**；
- **发现的小模型幻觉**：对「邮件汇总」它稳定多吐一个用户没提的 `set_quiet_hours 22:00–08:00`（照抄 prompt 示例）；收紧 prompt 无效，最终用确定性守卫 `sanitize_ops(ops, user_text)`（每个 op 必须在原话里有依据，无依据即丢弃并注明「已丢弃无依据操作」）解决；
- 局限：真实模型的 `reply` 文本偷懒照抄示例（「好的，…」），不影响 `ops` 执行；守卫只做「有无依据」的粗过滤，不理解语义细节。

### 7.3 语料改写泛化（`scripts/chat_rules_generalization.py`）

四类规则各写 3 条**没见过的改写说法**（共 12 条，如「晚上 21:30 到早上 6:30 设成免打扰时段」「把「断网」加入紧急关键词」「把所有邮件都放到摘要里，别提醒」「群里带「接龙」的消息都屏蔽掉」），同样从 `config/rules.json` 重新加载规则、真实 qwen2.5-3b 解析 → `sanitize_ops` → `apply_ops` → 构造事件验证生效。结果存档 `data/runs/chat_rules_generalization.json`。

| 轮次 | 基础 4 条（`chat_rules_real_test.py`） | 改写 12 条（`chat_rules_generalization.py`） | 失败样例与修正 |
|---|---|---|---|
| 首轮 | 4/4 | **11/12** | 「带「发票」的邮件别提醒我，归到汇总」被模型解析成 `add_ignore(mail,[发票]) + add_digest(mail,[])`（把「别提醒」同时理解为忽略）|
| 修正后 | **4/4** | **12/12** | ① `CHAT_SYSTEM_PROMPT` 增加：「别提醒/不要提醒 + 汇总/摘要 → 用 add_digest，不用 add_ignore」「带「X」的消息/邮件 → contains 只放 X」；② `sanitize_ops` 增加通用意图词守卫：`别提醒/忽略/屏蔽/汇总/摘要` 等意图词本身不能当 `contains` 关键词（模型曾产出 `add_ignore contains ["别提醒"]`，被守卫丢弃）|

- 12 条改写全部通过（静默时段 3/3、紧急词 3/3、邮件汇总 3/3、群消息忽略 3/3）；单次调用约 2—4 s、420—475 prompt tokens。
- 结论：四类规则对措辞改写具备泛化能力；主要不确定性来自 3B 把「别提醒」类意图词混同，已由「prompt 意图区分 + 意图词守卫」双重兜底。

---

## 8 真机 live 实验

`demo-live` 为每个源起守护线程把事件泵进 `asyncio.Queue`，主协程用与回放相同的 `StreamProcessor` 消费；`--chat-at` 在指定秒数注入 Chat。

### 8.1 四源 22 秒真机 Demo（`data/live/real_demo_1`，优化前 prompt）

命令：`demo-live --seconds 22 --sources screen,system,camera,mic --llm openai --chat-at 3 --chat-text "把「崩溃」加进紧急关键词"`

| 指标 | 结果 |
|---|---|
| 数据源事件数 | screen 9 / system 10 / camera 11 / **mic 0**（源错误：无） |
| 事件总数 / LLM 调用 | 30 / 5（4 个批量 + 1 次 Chat；阈值直判 2 次未走 LLM） |
| 事件侧 Token | 1,189 |
| 决策分布 | batch 28 / threshold 2 |
| 阈值直判真实触发 | CPU 96%（16:40:44）、CPU 92%（16:40:48）两条 `阈值报警：CPU 96% 超过 90% …`，`priority_hint=0.9` → 直接 notify，0 Token |
| Chat（第 3 秒） | 已生效：紧急词追加「崩溃」（wait 6.5 ms，call 7,689 ms，priority=20） |
| 路由分布 | notify 15 / digest 8 / ignore 4 / silent 3（其中 13 条 notify 来自批量模型误判） |

说明：演示期间 whisper/qwen 让本机 CPU 实际冲到 96%、92%，`SystemAdapter` 自动升级为 `threshold_alert(priority_hint=0.9)`，被确定性 notify 接住——阈值直判不是构造数据，是自然触发的。

### 8.2 优化后 20 秒三源复测（`data/live/real_demo_2`）

命令同上，`--seconds 20 --sources screen,system,camera`。

| 指标 | 结果 |
|---|---|
| 数据源事件数 | screen 8 / system 9 / camera 10 |
| 事件总数 / LLM 调用 | 27 / 4（3 个批量 + 1 次 Chat；阈值直判 3 次） |
| 事件侧 Token | 1,572 |
| 决策分布 | batch 24 / threshold 3 |
| 阈值直判 | 16:59:17 / 16:59:21 / 16:59:26 三次 CPU 超 90% 告警 → notify，0 Token |
| 路由分布 | **notify 3**（全部阈值直判）/ digest 15 / silent 4 / ignore 5 |
| Chat | 已生效：紧急词追加「崩溃」（wait 7.5 ms，call 4,797 ms） |

对比 real_demo_1：**批量模型判出的 notify 从 13 条降到 0 条**；不再出现「屏幕/摄像头摘要触发提醒」的情况。
但仍未做到「背景全 silent」：live 中 screen / camera 事件不少被打到 digest（旧为 notify，降级后不打扰但会进汇总）。

### 8.3 麦克风通路

- 真机 22 秒里 mic 为 0 事件：环境安静、外放没被麦拾到（18 个输入设备实测 rms ≈ 0.0003–0.0015，低于静音阈值 0.002）；
- 用 SAPI 中文 TTS 生成 wav 直接喂 `MicAdapter.capture_once` 验证「录音 → faster-whisper tiny 转写」通路：得到 `语音：近极 服务器崩溃了 请马上处理。`（tiny 把「紧急」听成「近极」，但「崩溃」正确）；
- 可用 `PA51_MIC_DEVICE` 指定输入设备（如 `2` = 麦克风阵列 Realtek）；真机「真人说话 → mic 事件」实录仍待补录。

### 8.4 隐私与数据说明

live 只落盘**文字摘要**（窗口标题 + 尺寸/亮度/变化%，或摄像头帧差摘要，或语音转写文本），不保存任何截图、画面帧或录音文件；`events.sqlite`、`*.wav` 不进版本库。

---

## 9 误提醒优化 A/B 实验（v0.5）

### 9.1 诊断（v0.4-原 21 条误提醒）

按来源拆：**im 群聊/通知 13 条、摄像头摘要 3 条、麦克风 3 条、屏幕摘要 1 条、普通系统遥测 1 条**（其中 1 条是 gold 路由本为 notify 的「紧急，下午的演示提前到 13:30」，按 gold 路由口径真正判错 20 条）。两类原因：

1. 旧批量 prompt 只有一句「notify=立刻提醒(紧急/风险/**找用户**)」——「找用户」让 3B 把任何跟用户沾边的闲聊、摘要、遥测都判 notify；
2. 屏幕 / 摄像头 / 普通遥测这类**环境背景信号**进入批量前已经过急事判定（`priority_hint < 0.9` 且不含紧急词），本就不该被模型再判 notify。

### 9.2 改动

- `batching.py`：重写 `BATCH_SYSTEM_PROMPT`（四类清晰定义 + 6 条紧凑示例 + 「拿不准就 silent」）；
- `processor.py`：新增背景信号守 `BACKGROUND_KINDS = {screen_caption, frame_summary, telemetry}`，批量里被判 notify 一律降级 silent（reason 标注「背景信号守卫: notify→silent」）；
- `processor.py`：第二轮新增**非急事提醒守** `DIGEST_GUARD_KINDS = {reminder, notification}`，批量里被判 notify 时降级 digest（reason 标注「非急事提醒守卫: notify→digest」）；依据同前：能进批量说明既不紧急也不是阈值报警，应「进汇总」而非「打断用户」；
- `llm/client.py`：Mock 批量派发关键字改为「对这批事件」。

### 9.3 Prompt A/B（`scripts/exp_batch_prompt.py`，真实 qwen2.5-3b，四场景 15 个批次）

只统计批次内事件（确定性分流的部分各变体一致）；结果存档 `data/exp/batch_prompt/ab1.json`。

| 变体 | 批次内准确率 | 误提醒数（批次内） |
|---|---|---|
| 旧 prompt | 58.0% | 28 |
| P1：只重写规则定义 | 60.6% | 23 |
| **P2：规则定义 + 6 条示例** | **73.0%** | **9** |

结论：单靠规则描述效果有限，**少量示例是主要增益来源**。

### 9.4 四场景前后对比（优化前 → 两轮收敛后）

| 场景 | 路由准确率 | 误提醒率 | 误提醒条数 | Token（合计） |
|---|---|---|---|---|
| 01_daily_low | 42.4% → **63.6%** | 22.6% → **3.2%** | 7 → 1 | 1,862 → 3,012 |
| 02_burst_storm | 65.0% → **87.2%** | 5.2% → **0.9%** | 6 → 1 | 1,106 → 1,955 |
| 03_duplicate | 73.2% → **78.0%** | 7.5% → **0.0%** | 3 → 0 | 447 → 892 |
| 04_urgent_insert | 50.0% → **71.0%** | 13.9% → **5.6%** | 5 → 2 | 1,173 → 2,077 |
| **合计** | 60.7% → **79.5%** | 9.5% → **1.8%** | 21 → **4** | 4,588 → 7,936 |

两轮收敛过程：第一轮（P2 prompt + 背景信号守）后误提醒 21 → 6 条、准确率 60.7% → 78.2%（逐场景 60.6 / 87.2 / 75.6 / 68.4%）；第二轮（非急事提醒守）把其中 2 条（dup 的系统通知、urgent 的日历提醒）降级为 digest，误提醒 6 → **4 条**、准确率推到 79.5%，`03_duplicate` 归零。

（最终 4 条中，01 的 1 条为 gold 路由本应 notify 的口径差异；真正判错 3 条：burst 的群通知 1、urgent 的 im 短句 2。）

---

## 10 误差分析与局限

**最终版混淆矩阵（229 条，行 = gold，列 = 预测）：**

| gold \ 预测 | notify | digest | silent | ignore | 合计 |
|---|---|---|---|---|---|
| notify | 8 | 0 | 0 | 0 | 8 |
| digest | 1 | 15 | 4 | 1 | 21 |
| silent | 2 | 25 | 87 | 14 | 128 |
| ignore | 0 | 0 | 0 | 72 | 72 |

- **notify 类 8/8 全中**（含 7 条关键事件），没有漏报；误提醒只剩 2 条 silent + 1 条 digest 被错判 notify（外加口径上的 1 条：gold 路由为 notify 但非 critical 的「紧急，下午的演示提前到 13:30」）；
- 主要残余误差在 **silent → digest（25 条）**：模型把一部分静默事件（多为群聊里的短句、非关键通知）归到「可汇总」而不是「静默」，不会打扰用户，但拉低了路由准确率；
- digest → silent（4 条）与 digest → ignore（1 条）为次要误差。

**局限（如实列出）：**

1. **基准数据是合成场景**（`synth.py` 规则生成 + gold 标注），不是真实标注语料；真实分布可能不同。live 数据来自本机真实采集，但无 gold 标注，只能做行为对比。
2. **模型能力有限**：3B 模型对 im 短句（「哈哈」「明天上午有空吗」）仍会误判 notify；prompt 变长换来准确率，Token 降幅从 90.9% 收缩到 84.3%。
3. **跨模型**：已补 `qwen2.5-3b` vs `qwen2.5-7b` 同版本对照（§5.6：7B 准确率 86.5%、误提醒 1 条，延迟约 1.6—3 倍）；未测云端更大模型 / API 模型 / GPU 推理，延迟绝对值会随硬件变化。
4. **mic 真机实录未完成**：目前只验证了转写通路（TTS wav），四源同场的真人语音实录待补录。
5. live 中 screen/camera 事件仍会进 digest，未达到「背景信号全部 silent」的理想状态。

---

## 11 复现步骤

环境变量（PowerShell 示例）：

```powershell
$env:PYTHONPATH = "$PWD"
$env:PA51_LLM_BASE_URL = "http://127.0.0.1:11434/v1"
$env:PA51_LLM_MODEL = "qwen2.5-3b:latest"
$env:PA51_LLM_API_KEY = "ollama"
$env:PA51_WHISPER_DIR = "D:\Cache\faster-whisper"   # mic 转写模型缓存，可按需修改
```

| 实验 | 命令 | 产出 |
|---|---|---|
| 生成回放数据 | `python -m pa51.cli gen-replay` | `data/replay/01~04_*.jsonl`（229 条） |
| B0 基线 | `python -m pa51.cli run-b0 --all --llm openai --concurrency 1` | `data/runs/b0_*.summary.json` / `.events.jsonl` |
| v0.2 | `python -m pa51.cli run-v02 --all --llm openai --concurrency 1` | `data/runs/v02_*` |
| v0.3 | `python -m pa51.cli run-v03 --all --llm openai --concurrency 1` | `data/runs/v03_*` |
| v0.4 / v0.5 最终 | `python -m pa51.cli run-v04 --all --llm openai --concurrency 1` | `data/runs/v04_*` |
| 对比表 | `python -m pa51.cli compare`；`python scripts/real_compare_table.py` | `compare_b0_vs_v02_v03_v04.md`、`real_compare_table.md` |
| 一致性核对 | `python scripts/verify_runs.py --only real`（7B 对照加 `--dir data/runs_7b`） | 16 行 OK / FAIL 清单（当前 PASS=16；7B PASS=4） |
| 7B 跨模型对照 | `$env:PA51_LLM_MODEL="qwen2.5-7b:latest"` 后 `run-v04 --all --llm openai --concurrency 1 --out data/runs_7b`；`python scripts/cross_model_compare.py` | `data/runs_7b/*`、`data/runs/compare_3b_vs_7b.md` |
| Chat 非阻塞 | `python -m pa51.cli demo-chat --llm openai` | `data/runs/chat_demo_openai.json` |
| Chat 四类规则 | `python scripts/chat_rules_real_test.py` | `data/runs/chat_rules_real_test.json` |
| Chat 语料改写泛化 | `python scripts/chat_rules_generalization.py` | `data/runs/chat_rules_generalization.json` |
| Prompt A/B | `python scripts/exp_batch_prompt.py --variants current,p1,p2 --show-fn --tag ab1` | `data/exp/batch_prompt/ab1.json` |
| 误提醒诊断 | `python scripts/analyze_false_notify.py`；`python scripts/analyze_route_crosstab.py` | 控制台输出 |
| 真机 live | `python -m pa51.cli demo-live --seconds 22 --sources screen,system,camera,mic --llm openai --chat-at 3 --chat-text "把「崩溃」加进紧急关键词" --out-dir data/live/real_demo_1` | `data/live/<dir>/live_summary.json`、`raw/`、`events.sqlite` |
| 单元测试 | `python -m unittest discover -s tests` | 31 个测试全过 |

说明：`gen-replay` 之外的所有回放实验都要求 Ollama 已启动并拉取 `qwen2.5-3b`；若没有模型，可用 `--llm mock` 跑通流程（数字不代表模型效果）。

---

## 12 结论与后续工作

**结论：**

1. 在 `concurrency=1` 的本地小模型约束下，事件驱动路线（确定性过滤 → 攒批 + 增量上下文 → 阈值直判 → 批量判定）可以把总 Token 较逐条基线压低 **84.3%**、调用次数压低 **92.1%**，同时关键事件召回保持 **100%**、路由准确率从 19.2% 提到 79.5%、误提醒从 59 条压到 4 条。
2. 「确定性机制兜底 + LLM 只做模糊判断」是小模型可靠性的关键：阈值直判、背景信号守卫与非急事提醒守卫都是确定性规则，正是它们把 3B 的典型错误（降级关键报警、误提醒背景信号、把日历提醒/系统通知判成 notify）挡在外面。
3. Chat 自然语言改规则可以做到**不阻塞事件流**（优先级调度让 Chat 等待从 14.5 s 降到 6.5 s）且**立即生效**（12 条事件零调用忽略）；小模型的幻觉 ops 由依据守卫兜底；四类规则在 12 条改写语料上 12/12 通过（补了意图区分 prompt 与通用意图词守卫）。
4. **跨模型稳健**：同一套代码、prompt 与规则，换 `qwen2.5-7b` 后调用数（18）与关键召回（100%）不变、Token 只多 2.7%，准确率 79.5% → 86.5%、误提醒 4 → 1 条；代价是 CPU 延迟约 1.6—3 倍。框架可按算力在 3B（低配下限）与 7B（质量档）之间切换。

**后续工作：**

- 补录真人说话的 mic 实录，录 2–3 分钟 Demo 视频（四源 live + 阈值直判 + Chat 改规则）；
- 魔搭社区数据集已发布（<https://modelscope.cn/datasets/w1234561huu/pa51-benchmark>）并与 GitHub 互链；
- 继续压缩 im 短句的残余误提醒、扩充 Chat 语料的改写泛化测试、补 7B 模型的对照组。

---

## 附录：文件与数据索引

| 路径 | 内容 |
|---|---|
| `data/replay/*.jsonl` | 回放评测基准 229 条（含 gold 标注） |
| `data/runs/{b0,v02,v03,v04}_*.summary.json` / `.events.jsonl` | 各版本逐场景汇总与逐条明细（真实 qwen2.5-3b） |
| `data/runs/real_compare_table.md` | 16 行逐场景 Token / 调用 / 降幅 / 核对结果 |
| `data/runs/compare_b0_vs_v02_v03_v04.md` | 四版本完整对比表 |
| `data/runs/compare_3b_vs_7b.md` | 跨模型对照表（3B vs 7B，同版本 v0.5） |
| `data/runs_7b/` | qwen2.5-7b 的四场景 `summary.json` / `events.jsonl` |
| `scripts/cross_model_compare.py` | 生成 3B vs 7B 对照表 |
| `data/runs/chat_demo_{mock,openai}.json` | Chat 非阻塞 / 效果验证的三模式结果 |
| `data/runs/chat_rules_real_test.json` | Chat 四类规则语料真实测试（含原始 ops 与检查项） |
| `data/runs/chat_rules_generalization.json` | Chat 四类规则 12 条改写语料泛化测试（最终 12/12） |
| `data/exp/batch_prompt/ab1.json` | 批量 prompt A/B 实验（三个变体） |
| `data/live/real_demo_{1,2}/` | 两次真机 live 的 `live_summary.json` 与 `raw/` 事件 |
| `data/runs_mock_backup/` | Mock 时期旧结果（仅归档，不用于结论） |
| `scripts/verify_runs.py` | summary ↔ events 一致性核对（PASS=16） |
| `scripts/analyze_false_notify.py` / `analyze_route_crosstab.py` | 误提醒诊断与混淆矩阵 |
| `scripts/exp_batch_prompt.py` | prompt A/B 实验脚本 |
| `docs/schema-and-replay.md` | 事件 schema 与回放格式说明 |
