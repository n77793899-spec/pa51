# PA-51 Demo 演示视频录制脚本

目标：录一段 **2.5—3 分钟** 的录屏 + 口播，展示课题 5.1 的三件核心事：**回放对比省 Token、真机四源 live、Chat 自然语言改规则**。
录制时按本文顺序操作即可，命令都可直接复制。

## 一、录制前检查（约 5 分钟）

1. **清桌与隐私**：关闭微信/QQ/个人邮箱等窗口；浏览器只留需要的页面（或开无痕窗口）；开启专注助手（Win+A → 专注）避免弹通知；桌面不放含个人信息的文件。
2. **确认模型服务**：Ollama 在运行，`ollama list` 能看到 `qwen2.5-3b:latest`。
3. **确认终端环境**：打开 PowerShell 7 窗口，放大终端字号（Ctrl+滚轮）到 14—16 号，宽约 120 列；窗口标题栏或背景尽量干净。
4. **环境变量**（已在 `scripts/showcase_live.ps1` 里带了默认值，手动跑时需要设）：
   ```powershell
   cd D:\Projects\pa51
   $env:PYTHONPATH = "D:\Projects\pa51"
   $env:PA51_LLM_BASE_URL = "http://127.0.0.1:11434/v1"
   $env:PA51_LLM_MODEL = "qwen2.5-3b:latest"
   $env:PA51_LLM_API_KEY = "ollama"
   $env:PA51_WHISPER_DIR = "D:\Cache\faster-whisper"
   ```
5. **确认麦克风能拾到你的声音**：`python scripts\probe_mic_devices.py`（看哪台设备 rms 高；默认设备不行就设 `PA51_MIC_DEVICE=2` 之类的索引），并先做一次 5 秒快速验证：
   ```powershell
   python scripts\probe_mic_whisper.py
   ```
   确认输出里出现「语音：…」再开录。**对着麦克风清晰、稍慢地说**，例如：「支付服务崩溃了，请马上处理。」
6. **录屏工具**：Windows 11「截图工具」→ 录制（Win+Shift+S → 摄像机图标），记得开麦克风；或 Xbox Game Bar（Win+G）；或 PowerPoint 录制。分辨率 1080p 即可，音频用系统麦克风。
7. **先彩排一遍**（不录）：确认 mic 事件出现在终端明细里、Chat 显示「已生效」、终端正常打印汇总。

## 二、分镜与旁白（总长约 2 分 40 秒）

### 第 1 段 开场（0:00—0:15）

- **画面**：终端窗口，位于 `D:\Projects\pa51`，输入光标停顿。
- **操作**：无（或展示 `ls` / `Get-ChildItem` 目录）。
- **旁白**：
  > 这是 PA-51，一个面向低并发本地模型的事件驱动 Personal Agent 框架，对应魔搭 AI 公开赛 2027 课题 5.1。
  > 目标就一句话：多源高频信号进来，该提醒的不漏、不该打扰的不吵、聊天永不阻塞，Token 比逐条直调降 80% 以上。

### 第 2 段 回放对比（0:15—0:50）

- **操作 A**：打开对比表（VS Code 或记事本）：
  ```powershell
  Get-Content data\runs\compare_b0_vs_v02_v03_v04.md
  ```
- **操作 B**：跑一致性核对和单元测试：
  ```powershell
  python scripts\verify_runs.py --only real
  python -m unittest discover -s tests
  ```
  画面停在「核对完成：PASS=16 FAIL=0」和「Ran 30 tests ... OK」。
- **旁白**：
  > 先看回放评测：4 个场景、229 条合成事件、同一个本地 qwen2.5-3b 模型、并发只有 1。
  > 基线 B0 每条事件直接问一次模型，花了 5 万多 Token；最终版本只用 7,939 Token，降了 84.3%，调用次数从 229 次压到 18 次。
  > 关键事件召回保持 100%，路由准确率从 19.2% 提到 78.2%，误提醒从 59 条压到 6 条。
  > 16 个真实运行的核对全部 PASS，30 个单元测试全部通过。

### 第 3 段 真机四源 live（0:50—1:50）

- **操作**：运行一键脚本（或手打 `demo-live` 命令）：
  ```powershell
  pwsh -File scripts\showcase_live.ps1
  ```
  等价命令：
  ```powershell
  python -m pa51.cli demo-live --seconds 30 --sources screen,system,camera,mic --llm openai --chat-at 12 --chat-text "把「崩溃」加进紧急关键词" --out-dir D:\Projects\pa51\data\live\demo_video
  ```
- **时间线（30 秒窗口内）**：
  | 时间 | 你要做的动作 | 画面会出现的 |
  |---|---|---|
  | t≈1—8 s | **对着麦克风清晰说一句**：「支付服务崩溃了，请马上处理。」 | 3 秒录音 + whisper 转写（CPU 上要等几秒）→ 终端出现 `mic/utterance` 事件 |
  | t≈5 s | 切换到 VS Code / 浏览器窗口再切回来 | 屏幕事件：窗口标题变化、`画面变化 100%` |
  | t≈10 s | 对着摄像头挥一下手或遮挡一下 | 摄像头事件：`有明显变化` |
  | 任意时刻 | 不用管 | whisper/qwen 推理会推高 CPU，出现 `system/threshold_alert → notify (threshold)` 行（CPU 超 90% 时自动触发，没触发也不影响） |
  | t=12 s | 不用操作 | Chat 注入：「已生效：紧急词追加: 崩溃」，`wait` 只有几毫秒 |
  | t=30 s | 等终端打印完整汇总 | 数据源事件数 / 决策分布 / 路由分布 / 事件明细 / 结果目录 |
- **旁白**：
  > 接下来是真机 demo：屏幕、系统、摄像头、麦克风四个源同时在采。
  > 屏幕记录前台窗口和画面变化；摄像头用帧差判断有没有明显变化；系统采样 CPU、内存、电量——**CPU 超过 90% 会自动升级成阈值报警，直接提醒，零 Token、零等待**；麦克风用 faster-whisper 在本地把语音转成文字。
  > 我刚才说了一句「支付服务崩溃了，请马上处理」——可以看到它被转写成文字，并且命中了「崩溃」这个紧急词，作为急事单独判定；同时本地推理把 CPU 推高，系统源自动触发了阈值报警，走的是确定性直判，不花一点 Token。
- **备注**：
  - 麦克风必须在**前 8 秒内**说完（whisper 转写占 CPU，太晚说完这一轮就结束了，`t.join(timeout=2)` 等不到事件）；
  - 说出声时离麦近一点；已实测 tiny 有时会把「紧急」听成「近极」，用「崩溃」「马上」这类词更稳。

### 第 4 段 Chat 改规则 + 优先级（1:50—2:20）

- **操作**（可选，快速证明不阻塞，Mock 约 2 秒跑完）：
  ```powershell
  python -m pa51.cli demo-chat --llm mock --delay 0.12
  ```
  画面停在输出里的 `[1, 20, 1, 1, 1]` 和「规则直判 42 / 批量事件 64」。
- **旁白**：
  > 第 12 秒那句 Chat 是自然语言改规则：把「崩溃」加进紧急关键词——注意它的等待只有几毫秒，没有阻塞事件流，规则立刻生效。
  > 这里是同一段风暴场景的优先级对照：Chat 的优先级是 20，高于批量的 1，三个排队中的批量不用等它；真实模型下 Chat 等待从 14.5 秒降到 6.5 秒，总耗时从 16.6 秒降到 8.5 秒；规则生效后 12 条「图片/表情」消息直接零调用忽略。

### 第 5 段 收尾（2:20—2:40）

- **画面**：浏览器打开 GitHub 仓库 README（可切到「魔搭社区」数据集页面）。
- **旁白**：
  > 所有代码、对照实验报告、测试和复现脚本都在 GitHub 仓库，回放评测基准也发布在魔搭社区数据集，两侧互相挂了链接。MIT 开源，欢迎复现和提 Issue。

## 三、录完之后的落地

1. 用「照片」或剪映剪掉等待空白（尤其第 3 段 whisper 转写的几秒可保留 1—2 秒画面即可），导出 mp4；
2. 命名为 `pa51-demo.mp4`，放到 `docs/assets/pa51-demo.mp4`（小于 100 MB 可直接进仓库），或上传视频网站后记下链接；
3. 更新 README：在顶部或「文档」节加一行「Demo 视频：[链接 / 文件路径]」，顺手把路线图里「录 Demo 视频」打勾；
4. 如果 `data/live/demo_video` 的 30 秒实录数据效果不错，也可以把 `live_summary.json` 和 `raw/` 一起提交进仓库当证据（sqlite 已被 .gitignore 忽略）。

## 四、常见问题

| 现象 | 处理 |
|---|---|
| mic 没有事件 | ① `python scripts\probe_mic_whisper.py` 看通路；② `python scripts\probe_mic_devices.py` 找 rms 高的设备并设 `PA51_MIC_DEVICE=<索引>`；③ 说话离麦近一点、在前 8 秒内说完 |
| 没出现 threshold_alert | 正常现象（CPU 没到 90% 就不触发）；口播时说「超过 90% 才触发」即可，不要硬说已触发 |
| `--chat-at 12` 没打印 Chat | 脚本默认就是 12 秒；如果手动命令漏了 `--chat-at/--chat-text`，补上 |
| 终端输出太快来不及看 | 录制后剪辑时把关键行放大/加停顿，或重录前把字号调大 |
| 网络/模型报错 | 确认 Ollama 端口 11434 可访问：`curl http://127.0.0.1:11434/v1/models` |
