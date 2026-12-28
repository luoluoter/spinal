---
name: voice-speaker
description: 在 Apple Silicon Mac 上运行和验收本地智能音箱，用 Apple 语音识别、Ollama 和系统语音合成完成唤醒、回复和打断。
---

从仓库根目录构建并打开菜单栏应用。

```sh
sh apps/voice-speaker/build-app.sh
open "$HOME/Applications/Body 智能音箱.app"
```

打开后默认关闭麦克风，通过菜单栏麦克风图标或转录窗口开关监听，首次开启按 macOS 提示授权。实时转录保存在当前应用会话内，退出后清除，重新开启监听也会清空上一轮。CLI 可用于回声和打断的专项验收。

运行前检查 macOS 26+、支持 SpeechAnalyzer 的 Swift SDK、已安装的简体中文转写模型和本机 Ollama `/api/tags`。默认模型是 `qwen3.5:4b-mlx`，可传其他已经装载的 Ollama 对话模型。确认默认音频设备及静音状态。

```sh
build_dir=$(mktemp -d)
xcrun swiftc -parse-as-library apps/voice-speaker/Speaker.swift -o "$build_dir/voice-speaker"
"$build_dir/voice-speaker"
```

按 Ctrl+C 停止。只有应用运行期间才监听，待机音频在内存里处理，应用日志记录状态而不记录转写。回复由 macOS 中文声音合成，临时文件会在本轮结束后清理。语音识别和对话模型均在本机运行。

如语音处理引擎报错，单独运行 `"$build_dir/voice-speaker" --standard-audio` 可做功能测试；此模式关闭系统回声消除。先说「小罗小罗，请讲一个机器人的故事」，播放时再说「小罗小罗」，确认日志到达 `wake interrupted_playback=true playing=false`，然后验证下一句能得到新回复。没有现场声音证据时只报告程序状态，文件注入只验证下游逻辑。

文件测试可使用 `--self-test command.wav wake.wav`，两个文件分别包含带唤醒词的命令与单独的唤醒词。测试需要脊髓设置目录中的 Apple 转写助手以及默认 Ollama 模型。此路径使用真实播放器和本机 Ollama，通过文件向 Apple 转写提供音频。

用 `"$build_dir/voice-speaker" --echo-test` 做回声测试。保持内置扬声器有声，它会经正常播放路径连续播三次唤醒词，同时运行麦克风监听，结束后检查 `echo_test_passed`。回声测试和正常监听分开运行。

需要现场反馈时在可见的 Terminal 里用 `"$build_dir/voice-speaker" --live-transcript`。识别中的一行会随 Apple 的临时结果更新，确认的句子留在窗口，唤醒和播放另有状态提示。此模式不要重定向到文件，窗口滚动区仍可看到已确认的句子。

唤醒匹配接受「小罗小罗」的同音字及实测误识别「小龙小龙」，中间可有标点或空格，仍须连续出现两次称呼。
