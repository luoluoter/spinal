---
name: spinal-speech
description: 在 Mac 上探测 Apple 原生转写和 faster-whisper，按优先级装载脊髓的「声音文字理解」脑区，并使用 speech.transcribe@1 转写录音。
---

1. 查 `list_capabilities` 和本机 OS、架构、可用内存。Apple Silicon Mac 首装或升级时，优先探测 Apple 原生转写；其他主机复用符合语言和数据位置要求的现有能力。默认转写本机录音，默认语言为 `zh-CN`，也可按实际录音语言配置。
2. macOS 26 及以上且 Swift SDK 支持 SpeechAnalyzer 时，用 `xcrun swiftc -parse-as-library adapters/macos/AppleTranscriber.swift -o /绝对路径/apple-transcriber` 构建助手，存放在脊髓设置目录下。先运行 `apple-transcriber zh-CN --probe`，它检查系统能力与目标语言模型是否已安装。探测不可用时继续 Whisper 路线。
3. 用 macOS `say` 生成「你好，今天天气很好，我们一起去公园散步」，再转成 16 kHz 单声道 16-bit PCM WAV。运行 `apple-transcriber zh-CN sample.wav`，核对「天气很好」「公园散步」，记录耗时。探测 Whisper 时找能导入 `faster_whisper` 的绝对 Python 解释器路径，运行 `python adapters/macos/transcribe.py < sample.wav`，核对同一短语及 JSON 的 `peak_rss_bytes`。简繁等价。按峰值与可用内存判断 Whisper 是否适合；首次安装优先复用已有模型，有实际转写需求时才在独立 venv 准备多语言 `Systran/faster-whisper-base`。Apple 验收目标低于 12 秒，Whisper 低于 42 秒。
4. 在服务实际 `--settings` 同目录原子更新 `mac-speech.json`。Apple 验证通过时写 `"apple": "/绝对路径/apple-transcriber"` 和 `"locale": "zh-CN"`，Whisper 验证通过时写 `"python": "/绝对路径/python"`。两者都通过就登记两者，现有已验证的 Whisper 可保留。运行时先试 Apple，执行失败或超时才回退 Whisper。仅有 `python` 的旧配置可直接沿用。
5. 新装先配置再启动，已启动的服务在当前操作完成后用原进程管理器重载。用 `list_capabilities` 发现 `mac-speech-understanding`，再从脊髓调用预检 WAV 并核对响应 `model` 和转写。两种方案均不可用时，报告原因并继续使用其他本机器官。
6. 输入 `wav_base64`，格式与 Mac 麦克风器官一致，最多 30 秒。长录音先转换格式并按静音处分段，逐段转写后按顺序合并。空文本表示没有识别结果，保留原音频。
