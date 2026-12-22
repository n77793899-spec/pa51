# 最终交付自检清单（对照课题 5.1 与赛题硬性要求）

> 时间线：报名截止 **2027-01-10 18:00** → 立项与实战截至 **2027-03 上旬**（统一在魔搭 + GitHub 提交最终代码/演示/复现说明/实验结果）→ 课题评审 **3 月中旬** → 总决赛答辩 **3 月下旬**。滚动初筛，越早提交越好。
> 状态图例：✅ 已完成并验证 ｜ 🟡 材料已备待执行（需人工/账号） ｜ ⬜ 未做

## 一、赛题硬性要求对照

| # | 要求 | 状态 | 证据 / 位置 |
|---|---|---|---|
| 1 | 独立开源的 Personal Agent 框架（课题 5.1） | ✅ | GitHub `n77793899-spec/pa51`，MIT；`pa51/` 源码 + `tests/` + `scripts/` |
| 2 | 同步开源到 **GitHub 与魔搭社区** 并互附链接 | ✅ | GitHub 已发布；魔搭数据集已发布：<https://modelscope.cn/datasets/w1234561huu/pa51-benchmark>（4 子集 / 33 文件 / 约 157 KB，MIT，含 7B 对照结果） |
| 3 | 附**安装说明、测试、复现脚本** | ✅ | README（环境/依赖/命令）、`tests/test_pa51.py` 31 个单测、`scripts/verify_runs.py`（PASS=16）、`scripts/verify_runs.py`/`real_compare_table.py`/`exp_batch_prompt.py`/`chat_rules_*.py` |
| 4 | ≥3 模态可运行 Demo（≥1 **外部硬件信号** + ≥1 **设备本机信号**） | ✅（mic 实录待补） | `demo-live`：screen / system（本机）+ camera / mic（外部硬件，`faster-whisper` 转写已验证，TTS wav 通路通过）；真人说话录 mic 待补录（录制脚本 §3） |
| 5 | 支持标准回放流复现 | ✅ | `data/replay/01~04_*.jsonl`（229 条，带 `meta.gold`）+ `python -m pa51.cli gen-replay`；`docs/schema-and-replay.md` |
| 6 | 回放评测基准 | ✅ | `docs/experiment-report.md` §3（数据集 + 指标口径 + 核对脚本）；魔搭数据集 <https://modelscope.cn/datasets/w1234561huu/pa51-benchmark>（4 个 configs / 229 条） |
| 7 | 对比实验：低并发（concurrency=1）+ Token 降 80%+ | ✅ | 真实 `qwen2.5-3b:latest`：50,445 → **7,936 Token（−84.3%）**、调用 229 → 18、关键召回 100%、准确率 19.2% → 79.5%、误提醒 59 → 4 条；跨模型对照 `qwen2.5-7b:latest`：8,150 Token（−83.8%）、准确率 86.5%、误提醒 1 条（延迟约 1.6—3 倍）；`data/runs/compare_b0_vs_v02_v03_v04.md`、`data/runs/compare_3b_vs_7b.md` |
| 8 | 结果可核对 / 防作弊 | ✅ | `python scripts/verify_runs.py --only real` → **PASS=16 FAIL=0**；`python -m unittest discover -s tests` → **31 OK**；真实数据 `data/runs/`，Mock 旧结果单独归档 `data/runs_mock_backup/` |
| 9 | Demo 演示视频 | ✅（口播版） | `docs/assets/pa51-demo.mp4`（4:22，1280×720，5.2 MB）：由 `scripts/make_demo_video.py` 生成——幻灯片 + Windows 中文配音，数字与终端片段取自真实运行结果；真人录屏版可选替换（脚本 `docs/demo-recording-script.md` + `scripts/showcase_live.ps1`） |
| 10 | 设计文档 / 实验报告 | ✅ | `docs/experiment-report.md`（评测基准/消融/Chat/live/误提醒优化/误差分析/复现） |
| 11 | 魔搭 ↔ GitHub 双向互链 | ✅ | 魔搭卡片内已写 GitHub 仓库、实验报告、schema 链接；GitHub README 已挂 `Open in ModelScope` 徽章并链到数据集页 |

## 二、人工/账号侧待办（你来做）

| 事项 | 说明 |
|---|---|
| **报名** | <https://modelscope.cn/events/455/signup>（截止 2027-01-10 18:00），越早越好 |
| **组队** | 2—3 人（含你）；队友分工记录留档 |
| **Mentor** | 把 `D:\WebData\竞赛备赛\魔搭5.1-开题Proposal.md` 发给 Mentor 确认 |
| ~~魔搭数据集上传~~ | ✅ 已完成（2026-12-22）：<https://modelscope.cn/datasets/w1234561huu/pa51-benchmark>，33 文件全部上传，GitHub 侧徽章已同步 |
| ~~录 Demo 视频~~ | ✅ 口播版已生成：`docs/assets/pa51-demo.mp4`（`scripts/make_demo_video.py`，4:22，幻灯片 + 配音）；可选：按 `docs/demo-recording-script.md` 录真人版替换 |
| **GitHub 隐私设置** | Settings → Emails 勾选 Keep my email addresses private（一次设置长期有效） |

## 三、提交前质量自检（每次发版/最终交付前跑一遍）

```powershell
cd D:\Projects\pa51
python -m unittest discover -s tests              # 期望: Ran 31 tests ... OK
python scripts\verify_runs.py --only real          # 期望: PASS=16 FAIL=0
python scripts\verify_runs.py --dir data\runs_7b --only real   # 期望: PASS=4 FAIL=0（7B 对照）
python scripts\build_modelscope_dataset.py        # 期望: 隐私扫描: 通过，生成 33 文件
python scripts\analyze_false_notify.py             # 看当前误提醒分布
git status --short                                 # 期望: 干净（或只有预期改动）
```

人工检查：

- [ ] README 里的数字（Token 7,936 / −84.3% / 准确率 79.5% / 误提醒 4 / 31 tests）与 `data/runs/*.summary.json` 一致；
- [ ] 没有个人信息、密钥、`C:\Users\...`、本机用户名（Windows 登录名）进入任何提交（`scripts/build_modelscope_dataset.py` 会自动按当前系统用户名扫描；手动 `git log --all --format='%ae'` 确认 noreply 邮箱）；
- [ ] 没有提交 `*.sqlite`、`*.wav`、`__pycache__`、`dist/`（`.gitignore` 已覆盖）；
- [ ] GitHub main 已推送且 CI 无关（本地测试通过即可）。

## 四、已知缺口与风险（如实记录）

| 项 | 现状 | 影响 / 应对 |
|---|---|---|
| mic 真人实录 | 只有 TTS wav 验证通路，没有真人说话进事件流 | 录 Demo 时顺带补录；若仍不行，用 `PA51_MIC_DEVICE` 换设备、靠近麦克风 |
| 魔搭数据集未发布 | 材料已备，只差上传 | 截止前上传即可；先建 `pa51-benchmark` 再批量传 |
| 误提醒残余 3 条（+1 口径） | 2 条 im 短句（「哈哈」「明天上午有空吗」）、1 条群通知 | 可接受；不影响关键召回 100% |
| 基准是合成数据 | `pa51/synth.py` 规则生成 + gold 标注 | 已在报告 §10 写明；live 为真机行为对照（无 gold） |
| 模型覆盖 | 已做 qwen2.5-3b / 7b 两个规模的同版本对照（7B：8,150 Token、准确率 86.5%、误提醒 1 条、延迟 1.6—3 倍） | 未测云端更大模型 / API 模型 / GPU 推理（报告 §10 已写明） |
| Demo 视频 / 答辩 | 口播版视频已完成（`docs/assets/pa51-demo.mp4`，4:22）；真人录屏版可选；决赛 3 月下旬现场答辩 | 用户偏好线上评审；如进决赛再准备答辩材料 |
| 魔搭社区其他板块 | 创空间 / Notebook 未做 | 指南列为加分项，非硬性；时间够再评估 |
