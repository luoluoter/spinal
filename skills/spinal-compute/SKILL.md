---
name: spinal-compute
description: 按需为脊髓部署或登记算力器官，包括本地语音转写（STT）、语音合成（TTS）和 YOLO 对象检测。当用户想让 Agent 听懂录音、生成语音或识别画面目标时，先复用现有能力，再为用户安装缺少的服务并实测。
---

1. 先调用脊髓 MCP 的 `list_capabilities` 与 `scan_nervous_system`，确认所需输入格式、语言、设备和实际宿主。如果已经有满足需求的健康器官，直接调用一次真实样本。只有缺少能力才部署。
2. 选对应的落地入口。
   - **STT（录音转文字）**：按 [声音文字理解 Skill](../spinal-speech/SKILL.md) 探测并登记 Mac 的 `mac-speech-understanding / speech.transcribe@1`。Linux 已有推理宿主时可复用 [local-inference adapter](../../adapters/local-inference/README.md) 的 ASR 能力。从目标语言录音核对文字。
   - **TTS（文字转语音）**：在 Mac 用 `/usr/bin/say -v '?'` 选已安装的目标语言声音，先用 `say -v <声音> -o <临时文件.aiff>` 生成一句短样本，再用 `afconvert -f WAVE -d LEI16@16000 -c 1` 转换，验证 16 kHz、单声道、16-bit PCM WAV。将 `{"voice":"实际声音名称"}` 原子写到运行中脊髓设置同目录的 `mac-tts.json`，按当前进程管理方式重载。调用 `mac-speech-synthesis / speech.synthesize@1` 验证 WAV。用户需要发声时再将 WAV 交给目标 `audio.play@1`。
   - **YOLO（检测图片中的对象）**：按 [YOLO 部署说明](../../apps/yolo-preview/README.md) 在实际推理宿主启动独立进程，复用可用的模型与 CUDA 环境。在脊髓设置同目录登记 `yolo-organ.json`，重载后用 `list_capabilities` 找到 `yolo-detector / vision.detect@1`，用 `invoke_capability` 传一张含已知目标的 Base64 JPEG。核对类别、置信度、原图尺寸和像素框。单张 JPEG 最大 256 KiB、约 4 百万像素，过大时先缩放或重编码。图传是可选的，接入后另外验证实时检测路径经过 YOLO 节点。
3. 把登记和模型位置留在用户配置中。设备、板载配对身份及凭证由用户配置提供。能独立调用的服务有自己的器官 ID，同一个已部署的多能力适配器可以以一个节点发布多个能力。宿主和软件器官是拓扑的归属关系，外接设备各有自己的节点。
4. 回报已登记的器官、宿主、能力和测试结果。缺少目标语言模型、GPU 或权限时，说清缺项及当前可用的替代能力。
