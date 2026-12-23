# 魔搭数据集发布指南（PA-51 回放评测基准）

目标：把 PA-51 的 229 条回放评测基准发布到魔搭社区 Datasets，并在 GitHub 与魔搭之间互相挂链接，满足课题 5.1「同步开源到魔搭社区与 GitHub 并互附链接」的要求。

> **状态（2026-12-22）：已完成发布** → <https://modelscope.cn/datasets/w1234561huu/pa51-benchmark>（4 个子集、33 个文件、约 157 KB；GitHub README 已挂 `Open in ModelScope` 徽章）。以下步骤保留作复现/更新参考。

## 0. 发布材料（已备好）

发布目录由脚本从仓库既有文件组装，不手改数字：

```powershell
cd D:\Projects\pa51
python scripts/build_modelscope_dataset.py
```

产物在 `D:\Projects\pa51\dist\modelscope_dataset\`（27 个文件，约 125 KB，脚本已做隐私扫描：无本机用户名 / 邮箱 / 密钥 / C 盘用户目录）：

```
dist/modelscope_dataset/
├── README.md                  数据集卡片（含 YAML 卡头 + 4 个 configs 子集）
├── LICENSE                    MIT
├── data/01_daily_low.jsonl    33 条
├── data/02_burst_storm.jsonl  117 条
├── data/03_duplicate.jsonl    41 条
├── data/04_urgent_insert.jsonl 38 条
├── schemas/schema-and-replay.md
└── results/                   对比表、16 个 summary、Chat 规则测试、prompt A/B
```

`dist/` 已在 `.gitignore` 里（产物可随时重新生成，不进 GitHub 仓库）。

## 1. 在魔搭创建数据集仓库

1. 打开 <https://modelscope.cn> 并登录；
2. 页面右上角个人头像 → **创建数据集**；
3. 填写：
   - **数据集名称（英文）**：建议 `pa51-benchmark`（完整 ID 即 `<你的魔搭用户名>/pa51-benchmark`）；
   - 中文名 / 简介：`PA-51 回放评测基准：事件驱动 Personal Agent · 4 场景高频信号流`；
   - 可见性：公开（赛题要求开源）；
   - License：MIT。
4. 提交后得到一个空白数据集仓库。

> 如果想改英文名（比如 `pa51-replay-benchmark`），记得同步改卡片里所有 `<namespace>/pa51-benchmark` 占位符（`docs/modelscope-dataset-card.md` 里只有「使用示例」里的 SDK 加载那一行是占位）。

## 2. 上传（四种方式任选一种）

### 方式 A：网页上传（最省事，推荐）

1. 进入刚创建的数据集页 → **文件** 标签页 → 上传文件；
2. 把 `D:\Projects\pa51\dist\modelscope_dataset\` 里的**全部内容**（`README.md`、`LICENSE`、`data\`、`schemas\`、`results\`，注意是文件夹里面的东西而不是外层文件夹）拖上去；
3. 提交。平台网页上传当前限制为单次最多 1000 个文件、总计 500 MB 以内——我们只有 27 个文件、约 125 KB，没问题。
4. `README.md` 必须在**仓库根目录**，页面才会渲染卡片。

### 方式 B：Python SDK（官方推荐的 HTTP 上传接口）

```powershell
pip install modelscope
modelscope login --token <你的访问令牌>   # 令牌在 https://modelscope.cn/my/myaccesstoken 获取
```

```python
from modelscope.hub.api import HubApi

api = HubApi()
api.upload_folder(
    repo_id="<你的魔搭用户名>/pa51-benchmark",
    folder_path=r"D:\Projects\pa51\dist\modelscope_dataset",
    repo_type="dataset",
    commit_message="init: PA-51 replay benchmark (229 events, gold labels)",
)
```

（`upload_folder` 的参数名以 `help(HubApi.upload_folder)` 为准；若 `login` 已执行过可不再传 token。）

### 方式 C：CLI（modelscope 命令行）

```powershell
cd D:\Projects\pa51\dist\modelscope_dataset
modelscope upload <你的魔搭用户名>/pa51-benchmark . --repo-type dataset
```

（参数名以 `modelscope upload --help` 为准；当前版本可能显示为 `dataset` 或 `dataset` 别名。）

### 方式 D：Git 克隆后推送

```powershell
git clone https://www.modelscope.cn/datasets/<你的魔搭用户名>/pa51-benchmark.git
# 把 dist\modelscope_dataset 里的全部内容复制进克隆目录（含 README.md）
git add . ; git commit -m "init: PA-51 replay benchmark (229 events, gold labels)" ; git push
```

认证用魔搭账号 + 访问令牌；所有文件都远小于 5 MB，无需 Git LFS。

## 3. 发布后验收

- [ ] 数据集页面正确显示 README 卡片（标题、关联链接、参考结果表）；
- [ ] 文件页能看到 `data/` 下 4 个 jsonl，点击有行级预览；
- [ ] 下载通路可用：
  `modelscope download --dataset <你的魔搭用户名>/pa51-benchmark --local-dir ./pa51-benchmark`
- [ ] 卡片里 GitHub 仓库、实验报告两个链接可点开。

## 4. 双向互链（发布完做，我来收尾）

- **魔搭 → GitHub**：卡片里已写好 GitHub 仓库、实验报告、schema 三个链接，发的时候不用再改；
- **GitHub → 魔搭**（发布后把数据集地址发我，我来改 README 并推送）：
  1. 把 README「开源地址与许可」里的 `魔搭社区：待发布` 改成真实链接；
  2. 在 README 标题下加「Open in ModelScope」徽章：

     ```markdown
     [![Open in ModelScope](https://img.shields.io/badge/Open%20in-ModelScope-624aff?logo=modelscope&logoColor=white)](https://modelscope.cn/datasets/<你的魔搭用户名>/pa51-benchmark)
     ```

     或按魔搭指南推荐，用官方 `modelscope-badge` skill 生成标准徽章（`https://modelscope.cn/skills/VoyagerX/modelscope-badge`）。

## 5. 注意事项

- **访问令牌绝不进仓库**：`modelscope login --token` 只在本地终端里输，别写进脚本、README、聊天截图或提交记录；
- 上传前别往 `dist/modelscope_dataset` 里乱塞文件——重新跑一次 `python scripts/build_modelscope_dataset.py` 就是干净的标准版本；
- 若以后数据有变更（比如加场景），更新 `docs/modelscope-dataset-card.md` 里的场景表并重新生成、重新上传即可；
- 可选加分项：**灵感流 Notebook 已备好** `notebooks/pa51_replay_demo.ipynb`（在魔搭 Notebook/灵感流里打开即可运行：自动 clone 仓库 → 跑 31 个单测 → Mock 流水线 → 展示真实对比结论；需联网访问 GitHub）；魔搭创空间在线回放 Demo 暂未做。
