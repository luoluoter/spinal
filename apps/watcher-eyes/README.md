# Watcher 双眼

Mac App 通过 body 把一对眼睛画在 Watcher 屏幕上。顺逆转滚轮会让眼睛朝两侧看，按住滚轮时睁眼聆听。触屏时视线跟向触点，松开后眨单眼。空闲时视线缓慢移动并间歇眨眼。眼球位置和眼睑开度随时间插值。

依赖 Pillow 和已上线的 `sensecap-watcher` 器官。App 首次发整屏，表情切换时只发送变化矩形到 `display.patch@1`。目标更新频率为 12 帧/秒，实机速度取决于更新区域和 Wi-Fi 往返时间。

```sh
python apps/watcher-eyes/run.py
```

只生成静态预览时使用 `--preview /tmp/body-watcher-eyes.png`。实机只启动一个 App 实例。

按住滚轮说话，松开后由 Mac 的 `speech.transcribe@1` 转写，再发给 OpenClaw 的 `agent:watcher:voice`。聆听时眼睛变成暖金色，等待回复时变成紫色并显示跳动圆点。开始播报时显示声波，完整回复到达后显示分页文字。滚轮可翻页。每次录音最多 12 秒。适配器只在内存里暂存音频，取走后立即删除。

App 用 macOS 的 Tingting 声音合成中文。每段最多 12 秒，Watcher 收齐一段后连续播放。

验收时分别检查滚轮输入、转写结果、表情切换、实际播报和松开后的恢复。通过局部刷新回执核对传输效果，另外观察屏幕是否有残影。

流式语音使用 Mac 回环地址上的 OpenClaw Chat Completions 接口和原有 Watcher 会话。Eyes App 收到第一句就交给独立播报队列，完整回复结束后仍保留屏幕分页。网关未提供该接口时，App 沿用一次性获取完整回复的方式。

屏幕底部的「设置」可打开音量和亮度菜单。点选项目后转滚轮每格调 5%，点滑条可直接设定。音量 0% 静音，菜单亮度最低 10%。点「返回」退出菜单，按住滚轮也可直接退出并开始录音。设置由 Watcher 持久化。

OpenClaw 的 Watcher Agent 可以调用 `watcher_vision__look`。此 MCP 工具用 body 的 `camera_snapshot` 取新图，再调用为该工具配置的 Ollama 视觉模型。视觉结果以文本返回 OpenClaw，由语音会话组织并交给播报队列。

## 家庭 AI 接口

在启动或构建前设置 `BODY_HOME_AI_URL_FILE`，指向仓库外的私有文本文件。首行填写以斜杠结尾的 API 根地址，建议使用 HTTPS。不要把服务凭据写进文件。

在运行 Watcher Eyes 的主机上设置环境变量 `AI_API_KEY`，确保 PATH 上有 `ffmpeg`，再运行：

```sh
python apps/watcher-eyes/run.py --home-ai
```

按住滚轮说话，松开后请求 Whisper 转写、Qwen 回答和 Kokoro 合成。应用在内存中保留最近四轮上下文，退出后清空。服务返回的 24 kHz WAV 转为设备支持的 16 kHz 单声道 PCM，通过现有 Body 音频能力分段播报。服务连接使用根地址指定的协议。请用 HTTPS 保护 API Key 和对话内容。

这个入口需要已上线的 Watcher 器官，语音后端从现有 Body 连接取录音。现有九格扫描入口用于 Watcher 与 LCD147 的相机配对。手机 App 开热点并显示九格的语音配网流程尚未接入。

## OpenClaw 部署

- 在 Mac 回环网关启用 `gateway.http.endpoints.chatCompletions.enabled`，使用现有 Gateway token 认证。保留 `watcher` Agent 和会话 `agent:watcher:voice`。为该会话配置其实际可访问的推理服务。上文的模型、隧道和端口是验收样例。
- 注册 `mcp.servers.watcher_vision` 为 stdio 服务。命令用有 MCP SDK 和 Pillow 的 Python，参数为本目录 `vision_mcp.py` 的绝对路径。工具过滤只包含 `look`，超时 110 秒；在 `watcher` Agent 的 `tools.alsoAllow` 加入 `watcher_vision__look`。
- 相机路径使用 Mac 上脊髓的 `http://127.0.0.1:8767/mcp`。工具结果附带图片尺寸、哈希、取图耗时和模型调用状态。过暗时工具直接返回看不清，跳过视觉模型。

### 本地配置

`run.py` 的 `--openclaw` 仍可指定可执行文件，服务管理器也可设置 `BODY_WATCHER_OPENCLAW`。默认查找 PATH 中的 OpenClaw，并兼容当前用户在自家目录下安装的 Miniforge OpenClaw。

`vision_mcp.py` 可用 `BODY_WATCHER_VISION_MCP`、`BODY_WATCHER_VISION_CAMERA`、`BODY_WATCHER_VISION_GENERATE` 和 `BODY_WATCHER_VISION_MODEL` 分别设置 MCP 地址、相机 ID、推理地址和模型。原有本机地址、器官 ID 和模型默认值仍可用。真正运行取图前先核对配置的推理服务。
