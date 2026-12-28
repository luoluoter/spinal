# LCD147 语音采集

固件通过 AUDIO 事件发送 16 kHz 单声道 PCM，宿主做 VAD 分段与 faster-whisper 转写。选用支持 ear 模式的固件，并确认串口空闲。

```sh
python3 apps/ear/ear.py --serial "$PORT" --model small --lang zh --once --ui-bind 127.0.0.1
```

用一段真实语音验证采音、分段和转写。分段回归在 tests/test_ear_segmenter.py。
