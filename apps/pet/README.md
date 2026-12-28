# 水獭邮局

对支持 Skill 的 Agent 说「帮我启动水獭邮局」。首次可把仓库地址一起发给它。开发者可在仓库根目录运行：

```sh
python3 apps/pet/start.py
```

使用 Python 3.10+。系统 Python 较旧且安装了 uv 时，启动器会使用 uv 创建 Python 3.12 环境，也可以手动用 `uv run --no-project --python 3.12 apps/pet/start.py`。安装器会启动或复用同机脊髓，并打开浏览器。用 USB 数据线把已刷兼容固件的 LCD147 接到**运行脊髓的主机**。两个物理输出按器官 ID 排序，页面同时列出左右屏的绑定。缺少实体屏时，电脑上的对应视口继续运行。EE05（固件 HELLO fw ≥ 2）收取任务完成和求助摘要。

点击小路或按方向键可以走动，点「看它走路」开始循环。Agent 用 `pet_task` 提交真实任务事件，或在页面输入摘要并点「送到信箱」。展开「截图选区」拖出多个矩形，可导出同一场景帧的 PNG。

[Agent 安装和验收步骤](../../skills/otter-post/SKILL.md)

## LCD147 按屏对话

在实际持有 LCD147 连接的主机运行脊髓。为该服务设置 `BODY_PET_STT_MODEL`
（本地 faster-whisper 模型目录）及 `BODY_PET_CHAT_MODEL`（本机 Ollama 模型名），
再带 `?walk=1&hardware=1` 打开水獭页面。LCD 固件须支持 PCM 上行。
轻触屏上的水獭后，等待「在听」再开口。说话后静音超过一秒结束录音，
转写和推理期间显示「在想」，随后显示最多十个字的回复。录音与转写不写盘。

LCD147 切到 Wi-Fi 后，在脊髓中更新同一个 `organ_id` 的 `endpoint` 为板子的
`IPv4:7788`。保留 USB 身份作为原器官标识。清空端点可恢复 USB。TCP 模式由同一个
长连接送帧、收触摸与 PCM；断线会重新握手并重发首帧。切换时正在录制的语句需要重新说。

### 验收与诊断

切换 USB 和 TCP 时，核对同一设备的最后一帧和重连后的首帧回执。首次配网可能需要重启。
在进程输出中按 `pet voice:` 筛选对话状态、音频时长、回复字数与异常类型。分享日志前移除身份信息、录音和对话正文。

画布下可切换水獭、黑白猫和戴红领巾的小狗，浏览器会记住选择。
LCD147 的预览与实体推帧都使用当前角色。也可用 `?pet=cat` 或 `?pet=dog`
指定打开时的角色。

### 用语音办事

- 「进度呢」读取本次对话开始时的任务。屏上显示短摘要，浏览器状态栏显示全文。
- 「告诉 Agent 先重跑第一项」把留言记到该任务。Agent 用
  `pet_task_messages` 和原 `task_id` 读取后再决定怎么处理。留言保存在运行进程内。
- 「打开项目目录」「打开项目日志」由 Mac 助手执行，收到回执后才显示「已打开」。
  其他语音按日常对话处理。

水獭服务在远端运行时，将其端口转发到 Mac，再在 Mac 运行
`python3 apps/pet/desktop.py --port <本地转发端口> --log-host <运行水獭服务的 SSH 目标>`。
通过本机启动参数 `--log-path` 指定远端日志绝对路径。省略时兼容旧目录 `~/.local/share/body-otter-voice/runtime.log`。语音指令不能改变目标文件。打开日志会在 Mac 的 `~/Library/Logs/Body/pet-runtime.log` 保存最近 120 行快照。

### 指定会话的语音验收

设置 `BODY_PET_AGENT_THREAD` 后，宠物把转写原文排入该会话的请求队列。
运行中的 harness 必须调用 `pet_agent_pending` 取请求，通过自己的会话接口交付，
再调用 `pet_agent_update` 报告 `running`、`attention`、`complete` 或 `failed`。
没有 harness 接手时屏幕显示「等待送达」。队列只保留一轮，服务重启会清空。

点角色或按 USR1 开始说话，USR2 重看或收起上一轮气泡。长结果显示在网页
状态栏及原会话，屏上的结果气泡最多十字。

Mac 常驻方式使用 `codex_bridge.py` 和编译后的 `codex_composer.swift`。
启动参数依次为水獭 API 基址、绑定会话的 Codex JSONL 路径、会话 ID、
窗口标题、辅助功能程序路径。Mac 需保持登录，并在 ChatGPT 桌面端打开绑定会话。
桥接进程只在目标窗口唯一、输入框无草稿且没有执行中的轮次时提交。
只有在绑定会话的日志里同时匹配到原文和该轮完成事件，才回传结果。
转写原文作为普通用户消息保存于 Codex 会话历史。

### Mac OpenClaw 桥接

Mac 上可运行 `openclaw_bridge.py` 接替 Codex 桥接。参数依次为宠物 API
基址、与 `BODY_PET_AGENT_THREAD` 一致的队列标识、`openclaw` 可执行文件路径、
OpenClaw 会话键。运行一个队列消费者即可。桥接通过本机 Gateway RPC 把转写原文交给
指定会话，处理完成后回传文字。宠物屏显示首行的前十个字。语音原文和回复留在
OpenClaw 会话历史，桥接日志只记请求 ID、状态和错误类型。
