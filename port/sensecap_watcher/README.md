# SenseCAP Watcher

此固件通过 Watcher 底部 USB 数据口接收 body Canvas，向 USB 接入主机回传触屏、滚轮和滚轮按钮，同时承载签名 ELF 槽和固件 A/B 更新。LCD 为 412 × 412，使用 RGB565。命令、回执和板载 App 的资源所有权见 [Watcher 协议](PROTOCOL.md)。

板级驱动来自 CodeCraft AI Hardware 的提交 `2eebaf6e4f0af1652502c7a09ab8b093ae1be54b`，来源分别为 `devices/sensecap-watcher/targets/bsp` 和 `platforms/esp-idf/components/esp_lcd_touch_spd2010`。驱动按随附许可证分发。

## 构建与写入

当前构建验证使用 ESP-IDF 6.0.1 和依赖锁。激活 ESP-IDF 后从 body 根目录运行。

```sh
idf.py -C port/sensecap_watcher -D IDF_TARGET=esp32s3 build
```

构建时可分别注入固件更新和 App 发布公钥，私钥留在发布端。未配置 OTA 公钥时，`0x30` 的 INFO 返回 denied。共用签名槽保留以 OTA 公钥验旧 App 的兼容路径，也支持独立发布公钥。

```sh
idf.py -C port/sensecap_watcher -D IDF_TARGET=esp32s3 \
  -D BODY_OTA_PUBLIC_KEY_FILE=/absolute/path/to/ota-public.der \
  -D BODY_APP_RELEASE_PUBLIC_KEY_FILE=/absolute/path/to/release-public.der build
```

`BODY_OTA_PUBLIC_KEY_FILE` 和 `BODY_APP_RELEASE_PUBLIC_KEY_FILE` 都是 91 字节的 P-256 SPKI DER 公钥，前者验固件更新，后者验 App 发布清单。

固件的目标是只有线烧录一次，之后靠 OTA 换固件、靠签名槽换 App。因此第一次写入要把以后改不了的三样一次写齐：带回滚的 bootloader、含 A/B 应用槽的分区表、注入两把公钥的固件。标准 Body A/B 布局的表在 `0x10000`，OTA 槽位于 `0x20000` 和 `0x420000`，写入内容即 `idf.py build` 结束时打印的四项（bootloader、分区表、otadata、应用）。

多接口 Watcher 需先按 USB 序列号核对实物，找到能与 ESP32-S3 ROM 通信的串口，再通过启动日志核对生效的分区表。若日志显示 `milo_seed`、`factory` 和 `wordstore`，则是 word-card 布局，分区表在 `0x8000`。word-card 布局只有一个应用槽，收不了 OTA；换成标准布局会覆盖 `0x10000` 起的词卡数据，写入前先备份并确认词卡数据是否还要。

word-card 布局仍可单独构建。备份原固件后，只写生成的应用镜像到 `0x20000`，保留 bootloader、分区表和词卡数据。

```sh
idf.py -C port/sensecap_watcher -B /tmp/watcher-factory-build \
  -D SDKCONFIG=/tmp/watcher-factory-sdkconfig \
  -D 'SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.word-card' \
  -D BODY_APP_RELEASE_PUBLIC_KEY_FILE=/absolute/path/to/public.der build
```

## 独立语音对话

在启动或构建前设置 `BODY_HOME_AI_URL_FILE`，指向仓库外的私有文本文件。首行填写以斜杠结尾的 API 根地址，建议使用 HTTPS。不要把服务凭据写进文件。

启用 `CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE=y` 构建独立语音固件。该配置使用 Watcher 的 Wi-Fi、麦克风和扬声器，直接调用家庭 AI 的 Whisper、Qwen 和 Kokoro 接口。录音最长 12 秒，支持上一轮上下文。家庭 AI 的 API Key 由用户配网时输入，设备将其与 Wi-Fi 配置存入 NVS。服务连接使用根地址指定的协议。请用 HTTPS 保护 API Key 和对话内容。

1. 首次启动后，在手机 Wi-Fi 设置连接 `Watcher-Setup`。热点密码是 Watcher 屏幕上的 8 位字符。
2. 在手机浏览器打开 `http://192.168.4.1/`，填写 2.4 GHz Wi-Fi 的名称、密码和家庭 AI API Key。提交后 Watcher 自动重启。
3. 屏幕显示「按住滚轮说话」后长按滚轮录音，松开后等待回复。数字人显示「聆听中」「思考中」「说话中」，并显示识别文本和回复字幕。播报时嘴巴随播放音量变化。顶部显示电量估算、Wi‑Fi 信号和扬声器音量。
4. 更换网络时按住滚轮开机，出现密码后松开并重新配网。连接 Wi-Fi 超时也会重新打开设置热点。

配网页不会清除上一次保存的 SSID、密码或 AI Key。有历史配置时，在配网页短按滚轮，或从手机点「用已保存的 Wi‑Fi 重连」。自动回到配网页且热点无人连接时，设备也会重新尝试历史网络。主动要求更换网络时，可留在配网页输入新配置。

松开滚轮时转动可调音量，每格 5%，范围 0–100%。设定保存在设备上，重启后恢复。字幕字库由 Noto Sans SC 矢量字体生成，授权说明见 `assets/OFL-watcher-caption.txt`。

连上 Wi‑Fi 后，闲置 90 秒关闭屏幕、音频电源和 Wi‑Fi。短按滚轮唤醒，等屏幕提示后再按住说话。设备优先使用硬件唤醒的深睡。若中断线未释放，则进入轻睡并短暂醒来检查滚轮。待机时远程更新会等到设备唤醒后再检查。

验收时断开 USB 和主机语音服务，确认 Watcher 仍有电，再按住滚轮说一句可辨识的话，松开后听扬声器回复。

<a id="watcher-media"></a>
### 角色与提示音 · Reproduce the assets

[柯基原图和许可](../../THIRD_PARTY_NOTICES.md)随源码提供。固件按平静、警觉、思考、说话的顺序读取四帧，每帧 196 × 196，RGB565 小端。语音失败时的三声提示音由脚本合成，格式为 16 kHz 单声道有符号小端 16 位 PCM。

在本目录用已安装 Pillow 的 Python 执行以下命令，逐字节核对固件素材。去掉 `--check` 会重新写入对应的二进制文件。常规固件构建直接使用随附文件。

Run here with Python and Pillow to compare the packed frames and audio byte for byte. Omit `--check` to rebuild the corresponding binary. Firmware builds use the bundled files.

```sh
python3 make_watcher_frames.py --check
python3 make_watcher_bark.py --check
```

### 独立远程 OTA

启用 `CONFIG_BODY_WATCHER_REMOTE_OTA=y`，并用 `BODY_WATCHER_OTA_CONFIG_DIR` 指向提供 `watcher_ota_deployment.h` 的目录。该部署头文件配置 `WATCHER_OTA_BASE`、`WATCHER_OTA_TOKEN` 和 `WATCHER_OTA_CERTIFICATE`，分别对应 HTTPS OTA 根地址、独立设备令牌和服务证书。按设备已确认的实际分区布局构建。首次通过 Android USB 安装签名固件。联网后，在 Watcher 菜单里手动检查版本并确认安装，或由已授权的神经节下发指定版本的升级指令。设备唤醒并联网后才接收远程指令。

使用 `publish_remote_ota.py` 生成签名清单。清单限定目标 MAC、当前与候选固件指纹、镜像长度和 SHA-256。发布工具先写以摘要命名的镜像，最后原子替换清单。签名服务配置 `WATCHER_OTA_DIR` 后提供带设备令牌的清单、镜像和状态接口。USB 升级访问令牌与设备令牌独立。

设备验签后才写备用槽，校验镜像和应用指纹后再切换。候选固件在 Wi-Fi、显示和音频初始化通过后回报 `booted`，包含运行槽和固件指纹。应用启动后检测到上一次试启动未完成，或试启动的健康检查超时，会尝试切回原槽。原厂 bootloader 对进入应用前故障的回滚能力仍需单独验收。

## 镜头模式

在构建的 SDK 配置中启用 `CONFIG_BODY_WATCHER_LENS_ENABLE=y`，用设备实际分区表构建。这个配置将 Watcher 的 Himax 摄像头和 Wi-Fi 分配给 LCD147 相机，滚轮按下可开启 120 秒的未配对扫描，USB 管理接口继续可用。标准构建保留 Watcher 原有网络和视觉命令。

在 LCD147 打开相机并显示九格。如果已绑定 XIAO Cam，先关闭旧镜头，再在 LCD147 配对页点右下角「重置」。按一下 Watcher 滚轮，把其摄像头对准整个九格，完整识别一次即发起握手，等待 LCD147 显示画面。LCD147 短按 USR1 拍照，保存下一张 416×416 JPEG。取景速度取决于 Himax 的 SPI 出图速度。LCD147 待机后暂停传感器出图，恢复取景会重新启动传感器。取景时每转动一格滚轮，补光调整 5%，LCD147 同步显示实测设置值。

## 上线验收

启动 [USB 适配器](../../adapters/sensecap-watcher/README.md)，确认 Canvas 回执后看屏幕核对测试图。分别正反转滚轮、按下和释放滚轮按钮、点触屏幕，对照每一个回传事件。断开并重连 USB，确认器官状态恢复和输入会话更新。

语音、扬声器和相机沿用 [Watcher 协议](PROTOCOL.md) 的定义；相机和板载外设的操作参数见适配器说明。

固件经 `board.app@1` 提供两个签名 ELF 槽。槽 1 为 `heartbeat`，示例工程见 [watcher-message](../../apps/watcher-message/)。槽 2 为 `canvas`，可安装符合 [Watcher RGB565 画布 ABI](main/watcher_canvas_abi.h) 的应用。

以下为 0.3.0 的完整验收流程。实测覆盖以文末记录为准：

1. **固件更新。** 用 `port/esp32/ota_transport.py --board sensecap-watcher` 查询，应为 `pending=0`；发过一张图后 `board_ready=1`。依次跑上传中断、不确认回滚、正常升级。正常升级要求候选构建接受角落那块画布后才签名确认；回滚后仍是原构建。
2. **heartbeat 不受影响。** `board_app(operation="list")` 列出已安装 App，启动 `heartbeat` 后每 3 秒收到一条 `app_message`。
3. **画布首帧。** 向 `canvas` 槽安装兼容的 ELF 和签名清单，启动后核对首屏。`metrics` 返回的 `first_flush_us` 记录首帧整屏耗时。
4. **画面与触摸。** 用支持触摸反馈的画布应用验证按下、移动和松手。应用占用触屏时，滚轮和滚轮按钮照常上行。切换时按住手指，应先结束主机已有的触摸，手指抬起后重新按下才开始新手势。
5. **停止后恢复。** 画布应用运行期间由主机发图，应收到繁忙回执，连接保持。停止 `canvas` 后，屏幕回到最后一张 Body 画面。再发一张图，确认画布回执和画面正常。
6. **切换与重装。** 在 `heartbeat` 与 `canvas` 之间往返切换。停止画布应用，安装新版本后再次启动，确认运行的是新包。

### USB 验收与分区差异

部分原厂设备分区表位于 `0x8000`，应用槽起址为 `0x110000` 和 `0xd10000`，各 12 MiB。此布局与标准和 word-card 布局不同。升级前必须读取实际分区并核对镜像，保留原分区表、Bootloader 和恢复路径。

- 从板端 ACK 核对固件和协议版本，从 OTA INFO 核对双槽布局。
- 分别验证 RAW、ZLIB565 落图和 Heartbeat 事件。画布应用占屏时宿主写入应返回繁忙，停止后应重新获得画布回执。
- 单独验证触摸、持续帧率、颜色、签名 OTA 断传和试启动回滚。
