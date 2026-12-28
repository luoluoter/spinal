# Watcher 适配器

运行在持有 Watcher USB 串口的主机。依赖 body SDK、pyserial、Pillow 和 jsonschema。启动时传入私有 JSON 配置，由部署方填写 `host`、`port`、`cert`、`key`、`token` 和 `device`。串口使用稳定的 `/dev/serial/by-id/` 路径。

```sh
PYTHONPATH=sdk/py python3 adapters/sensecap-watcher/server.py /path/to/config.json
```

按 [器官能力契约](../../spinal-cord/CAPABILITY-CONTRACT.md) 在脊髓登记 `sensecap-watcher`。固件完成握手后能力才显示为可用。

- `display.image@1` 接收 `image_base64`，等比例缩放至 412 × 412 画布并等待设备回执。
- `display.patch@1` 接收 `image_base64`、`x` 和 `y`，按原尺寸更新屏幕内的矩形并等待设备回执。
- 支持压缩刷屏的固件会在握手时声明 codec 2。适配器按最多 32 行发送 zlib 压缩的 RGB565-BE，板端解压后交给 LCD DMA。旧固件和压缩收益不足的区域仍走原始像素。
- `input.events@1` 接收 `{"session":null,"cursor":null}` 或上次返回的 `session` 和 `cursor`。响应包含滚轮、按钮和触屏事件。遇到 `reset:true` 时应用应清理旧输入状态，再消费返回的事件。

## 显示、输入与语音

按登记的实例 ID 查询 `list_capabilities`，下发 412 × 412 测试图。核对 Canvas 块回执，再检查实际画面、触摸和滚轮事件。

支持语音的固件在松开滚轮后发送一次录音。输入流中的 `voice` 事件带录音 ID。用 `audio.utterance@1` 和该 ID 取回 16 kHz 单声道 WAV。录音只可领取一次，30 秒未领取会过期。

`audio.play@1` 接收 `wav_base64`，音频格式为 16 kHz / 16 位 / 单声道 PCM，最多 12 秒。新版固件先在板端收齐每段 PCM，再由独立任务连续播放并回执，录音期间返回忙。

## 板载 App

`board.app@1` 管理两个签名 ELF 槽，`app` 取 `heartbeat`（默认）或 `canvas`（RGB565 画布槽，ID 2）。`operation` 为 `list`、`status`、`start`、`stop`、`switch`、`install`、`identity`、`metrics`、`trust_status`、`trust_update`；改动状态的操作要带 `boot_id` 和 `generation`。回执里的 `apps` 按已安装位列出名称，`active_app` 是运行中的名称。`metrics` 返回 `generation`、`unload_us`、`load_us`、`ready_us`、`first_flush_us`。

`heartbeat` 运行时每 3 秒发布一条 `app_message` 输入事件。`canvas` 槽的应用运行期间持有屏幕和触摸，`display.image@1` 和 `display.patch@1` 返回 409 `busy`。连接保持，触屏事件不再上行。停止后设备重画此前的 Body 画面。可用兼容的画布 ELF 验收首帧和触摸响应。

## 相机和板载外设

- `camera.capture@1` 拍一张新的 Himax JPEG。静态照片使用 Seeed 的 640 × 480 模式，保留同一次上电取样中最近一张有效帧。也可沿用 body MCP 的 `camera_snapshot`，指定 `organ_id=sensecap-watcher`、`max_age_ms=0`。
- `vision.infer@1` 请求 Himax 当前模型推理，返回设备元数据。结果取决于 Himax 已加载的模型。
- `device.settings@1` 读当前音量和亮度，`audio.volume@1` 设音量百分比，`display.backlight@1` 设亮度。新版固件保存音量和非零亮度。
- `power.battery@1` 读电池在位和电压。 `display.backlight@1` 调背光。 `light.rgb@1` 设置 RGB。
- `clock.rtc@1` 返回时钟字段和低压标志，`clock.rtc_set@1` 写入本地日期时间。
- `storage.sd@1` 检查插卡和可选容量。 `storage.sd_selftest@1` 创建独立临时文件，写入、读回对比并删除。
- `grove.scan@1` 扫描外部 I²C 地址，`grove.i2c_read@1` 读取外设寄存器。 `gpio.read@1` 读取扩展 GPIO 19 或 20 的电平。
- `wifi.scan@1` 和 `bluetooth.scan@1` 做按需被动扫描，body 交互仍使用 宿主的 USB 串口。

验收时连续请求两张新 JPEG，分别解码并核对采集时间。独立验证推理结果与电池状态，空检测框不能证明识别正确。
BLE 修订后，被动扫描返回 32 个可见设备（达到本次扫描上限），随后的扬声器播放回归通过。

## 无线、唤醒与主动视觉

Watcher 可通过 body 的 USB 通道保存 Wi‑Fi 配置，随后作为 STA 连入现有热点，并主动连接 宿主的 TCP 7788。宿主继续通过原来的 HTTPS 器官 API 服务 body。适配器 `/v1/describe` 的 `transport` 显示 `wifi-tcp`、`usb` 或空值。宿主的私有配置支持 `wifi_token`（32 字节 ASCII）和 `allow_usb`。测试 Wi‑Fi 重连时关闭 USB 回退，并用 `wifi.reconnect@1` 触发 Wi‑Fi 断开。可通过 USB 重新配网。

`clock.wake@1` 接收 `seconds`，调用后设备进入深睡，使用 ESP32-S3 RTC 域计时器唤醒。 `clock.wake_status@1` 返回原因和跨深睡保留的序号。PCF8563 继续提供壁钟时间。

`vision.watch@1` 接收 `interval_seconds` 和 `mode`。间隔 0 停止。 `detection` 在从无结果转为有检测时发布 `vision` 输入事件，`sample` 每次成功推理都发布样本事件，适合链路验证。同一时间只有一个 Himax 操作，配置在重启后需重新设置。

`bluetooth.advertise@1` 发布可连接的 `BODY-WATCHER`。GATT 服务 `41ea4310-e251-5bbd-4d44-2369709c6ea1` 提供特征 `41ea4310-e251-5bbd-4d44-2369709c6ea2`，支持读取和订阅，负载为版本、滚轮按键状态、有符号累计计数和 Wi‑Fi 在线位。图片、音频和控制继续走 body 的 Wi‑Fi TCP 链路。

验证无线链路时关闭 USB 回退，检查断网重连和定时唤醒后的新会话，重新取图确认链路可用。

## Himax 模型

- `vision.models@1` 查询 Himax 槽位、当前模型和 body 首选模型。旧版 Himax 可能把大小报告为 0，表示大小未知。
- `vision.model.select@1` 的 `model_id` 取自槽位列表。适配器通过 Himax 读回确认后保存首选项，下一次相机上电会自动载入。传 0 清除 body 首选项，使用 Himax 自己保存的选择。
- `vision.infer@1` 和主动视觉事件返回实际的 `model_id`，便于确认正在运行哪个模型。
- `flash_himax.py` 在 宿主上使用稳定 USB 标识找到同一台 Watcher 的 Himax 口。加载范围固定为 Seeed 的自定义槽 4，目标文件必须是 Watcher/WiseEye2 编译的 TFLite，并校验 SHA-256。槽已存在时需要原模型和哈希，以便失败时回退。设备 OTA 模式会与取图和推理互斥。

```sh
python3 flash_himax.py /path/to/adapter-config.json --probe
PYTHONPATH=/path/to/model-deps python3 flash_himax.py /path/to/adapter-config.json \
  --model /path/to/new.tflite --sha256 NEW_SHA256 \
  --rollback /path/to/previous.tflite --rollback-sha256 PREVIOUS_SHA256
```

安装主机依赖为 pyserial 和 xmodem `0.4.7`。`--probe` 检查加载器，应在任何写入前执行。实际安装会检查槽位、选择模型并运行一次新推理。

切换模型前记录当前槽，切换后用新的 `model_id` 回执核对推理。没有可恢复的原始产物时不要覆盖自定义槽。

静态取图和端侧推理可以使用不同分辨率，分别核对返回尺寸和画面质量。
