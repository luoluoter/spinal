---
name: spinal-organs
description: 需要观察或作用于现实世界时，通过 Body MCP 发现并使用在线器官；也用于接入设备和维护固件。
---
需要看、听、发声、显示或感知现实世界时，先用 `list_organs` 和 `list_capabilities` 看当前有哪些在线器官和能力。按用户意图、指定目标及实际可用能力选实例，直接调用 MCP，依据返回的观测或回执说明结果。缺少所需能力时，说明缺什么。

用户问「能做什么」或需要一个现实交互示例时，读 [MCP Runbook](RUNBOOK.md)，结合当前发现的器官给出可直接尝试的话术。

用户想看电量或待机情况时，优先用 `organ_power_status` 查已有回报，说明过期或缺失的证据。用户要求暂停某个器官的后台访问时，核对目标和受影响任务后按期限调用 `organ_rest`。不要用主动扫描验证休眠。软件静默不能证明硬件睡眠，解除静默也不会自动恢复被阻止的任务。见[电量与后台静默](../../spinal-cord/README.md#电量与后台静默)。

需要持续观察 JPEG 或 IMU 时，先检查是否有 `signal_subscribe`，用 `signal_subscription_status()` 核对当前负载。优先复用已有采样，默认被动。只有用户已授权主动取图或读取传感器时才设置正数 `interval_ms`，按任务选择尽量长的间隔、短的有效期和所需样本数。只等一次用 `max_samples=1`。等待新数据传入上次序号和 `wait_ms`，避免频繁查询。需要原始内容再用 `history_get`。结束时用 `signal_unsubscribe` 关闭本任务创建的订阅，保留其他任务的订阅。见[按需订阅信号](../../spinal-cord/README.md#按需订阅信号)。

偶尔取样且已获采集授权时，优先使用正数间隔配合 `on_demand=True`，只在需要时调用 `signal_request_next(subscription_id, after_sequence)`。首次序号为 0，后续传上次返回的 `sequence`。检查序号已前进且 `latest` 有值。时效敏感时设置 `max_age_ms`，按业务可接受的最长间隔设置 `deadline_ms`。分别报告漏交、读取失败、过期和消费者跳过，勿据此推断硬件丢帧。见[信号质量](../../spinal-cord/README.md#怎样识别过期和漏交)。

接入设备时，从 `list_organs` 开始，按实例 ID 选设备。用户指定算力主机为中继大脑时，调用 add_relay_brain(target)，使用本机已信任且可免密登录的 SSH 目标。远端需要 Python 3、pyserial、fuser 和串口权限。读取后续快照确认 SSH 观测以及各个 USB 实例；能力网关配置见仓库 spinal-cord/README.md。

接入新设备时，按 [接入决策](RUNBOOK.md#接入决策) 先查型号、可达链路、已有能力和权限。如果可行方式在部署位置、离线能力或维护成本上有实际差别，问用户一次并给出推荐项。用户已指定方式、跳过或无偏好时，选满足需求且改动最少的方案继续，并说明理由。跳过接入偏好不等于授权安装、刷写或提权。

已有兼容固件时直接验证能力。确需刷写时，核实板型、Flash 容量、实际接线主机、稳定串口路径及目标分区，向用户说明将覆盖的内容。按对应工程 README 的 ESP-IDF 配置、构建与写入流程执行，避开其他板子的串口和正在占用串口的进程。

| 硬件 | 接入或固件入口 | MCP 验收 |
|---|---|---|
| LCD147 | port/xiao_s3_lcd147/README.md | lcd147_imu 读取新样本；lcd147_audio 返回三秒 16 kHz 单声道 PCM |
| XIAO Cam | port/xiao_s3_cam/README.md | camera_snapshot 返回新 JPEG |
| EE05 | port/xiao_s3_ee05/README.md | ee05_display 返回设备回执，必要时用可观察该屏幕的相机复核 |
| SenseCAP Watcher | [板端工程](../../port/sensecap_watcher/README.md) · [适配器](../../adapters/sensecap-watcher/README.md) | 取图、显示与输入事件 |
| reCamera 2002 | [取图网关](../../spinal-cord/README.md#recamera) | 复用原厂预览，验证新 JPEG |
| Mac 内置媒体设备 | [macOS 适配器](../../adapters/macos/) | 分别发现并验证摄像头、麦克风、扬声器 |
| SO-ARM 原型板 | [原型固件](../../port/xiao_s3_hand/README.md) | 固件可读舵机状态，尚未接入 MCP |

SSH 发现器官后，按实际部署的网关验证能力。两台同型号硬件分别使用各自的 organ_id。用途由用户决定，保留已有绑定。 设备试用成功后，问用户准备用它做什么。确认后用 `set_organ_role` 保存用途，`expected_role` 填 `list_organs` 中当前的用途（未设置时传空字符串）。此操作保留原器官 ID 和连接配置。

用户希望把一台已发现的主机用作神经节时，从 list_organs 的 topology.hosts 选其 host_id，再调用 bind_gateway(organ_id, host_id)。协议类型为 gateway。用 list_organs.gateway_organs 检查当前下游及链路，host_id 为 null 可解除角色。拓扑依据真实观测标注有线和无线链路。

EE05 可通过 `ee05_switch_link` 切换到已登记的 `wifi`、`ble` 或 `serial`。串口试切需要 v4 固件和已接入网关的 USB 线。`switch=complete` 或 `unchanged` 表示目标链路可用，`rolled_back` 表示已恢复到返回值中的 `nerve`。

reCamera 2002 可复用原厂预览，通过接线主机上的 [取图网关](../../spinal-cord/README.md#recamera) 接入并验证 JPEG。

macOS 可将系统默认摄像头登记为 `kind=mac-camera`、`organ_id=mac-camera`。需要 FFmpeg 和运行脊髓的进程具有 macOS 摄像头权限。调用 `camera_snapshot(organ_id="mac-camera")` 验证取图；拓扑将该器官标为本机来源，经 AVFoundation 接入。

包装已有 HTTP 服务时，先读 spinal-cord/CAPABILITY-CONTRACT.md。开发者部署适配器后，在脊髓设置旁登记 adapter-sources.json 的 HTTPS 地址和信任配置。通过 list_capabilities 发现能力，用 invoke_capability 校验实际结果；长任务再查 capability_job。参考实现见 `adapters/local-inference`。

Mac 媒体器官通过 list_capabilities 自动发现。使用 invoke_capability 调用 mac-camera 的 camera.capture@1、mac-microphone 的 audio.record@1 或 mac-speaker 的 audio.play@1。先按当前系统默认输入输出核对设备，再向用户确认 macOS 弹出的隐私授权已完成。

SenseCAP Watcher 使用 [板端工程](../../port/sensecap_watcher/README.md) 和 [USB 适配器](../../adapters/sensecap-watcher/README.md)。用 `display.image@1` 发图，再用 `input.events@1` 核对滚轮、按压与触屏。两路 USB 串口归属按实机确认。

将已核对的 Watcher 实例 ID 记为 `target_id`。内置相机使用 `camera_snapshot(organ_id=target_id, max_age_ms=0)` 取得新 JPEG。端侧推理走 `vision.infer@1`。其余硬件接口按 `list_capabilities` 发现，多台同型设备在线时按登记和实际连接核对目标，不从型号推断实例 ID。
