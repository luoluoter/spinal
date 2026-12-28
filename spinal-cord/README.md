# 脊髓 MCP

[安装与 harness 接入](../skills/spinal-install/SKILL.md) · [硬件接入](../skills/spinal-organs/SKILL.md)

[器官接入与拓扑](ORGAN-ADAPTERS.md) · [能力契约](CAPABILITY-CONTRACT.md) · [固件标准](../port/README.md)

每套机体在控制主机上使用一个脊髓运行时和一份器官登记表。Agent 统一连接本机 MCP，默认端点为 `http://127.0.0.1:8767/mcp`。通过 `list_organs` 查看设备、会话、宿主与链路。神经节的设备网关负责接入和转发，其下游器官都登记到这套脊髓上。接入中继使用 `add_relay_brain`，远端发现与网关能力分别验证。

## 首次接入

macOS 和 Linux 可从仓库根目录运行。安装器需要 Python 3.12 或 uv，首次运行联网安装依赖。

| 目标 | 命令 |
| --- | --- |
| 只验证，不连接硬件，完成后自动退出 | `python3 spinal-cord/install.py --check` |
| 本机使用 Codex | `python3 spinal-cord/install.py --codex` |
| 使用其他 Agent | `python3 spinal-cord/install.py`，用输出的 MCP 地址登记 |
| 仅有 uv，没有系统 Python | `uv run --no-project --python 3.12 spinal-cord/install.py --check` |

正常安装会启动本机后台服务，打印虚拟屏体验链接。重复执行会复用当前身份匹配的服务。电脑重启后重新执行安装命令即可连接。自动启动和隔离测试见[安装 Skill](../skills/spinal-install/SKILL.md)。

## 运行时边界

[共用接口](../docs/reference/protocol.md#organ-contract) · [代码索引与测试](../docs/contribute/codebase.md#runtime)

- [器官视图与路由](runtime/organ_contract.py)只从当前快照生成。登记、实时可用、已授权是三种独立状态。
- [神经节代理](runtime/ganglion_agent.py)维持独立部署。SSH 探测须匹配本次挑战、神经节 ID 和协议版本才视为已验证。服务监听信息不能证明下游器官就绪。
- [远端连接](runtime/relay.py)仅在唯一的直接连接所有者仍有效时把 LCD147 请求送往远端。观测有效期 40 秒。本机设备已就绪、不同板型重名、USB 身份不符、端口改变或多个来源冲突时不采用该远端路由。
- [应用库](runtime/app_library.py)在写入前重做预检。任何旧确认都应通过重新预检刷新，禁止自动沿用或手工拼接。

## 用户海马体

首次启动自动初始化，旧用户沿用原登记。用 `python3 spinal-cord/command.py hippocampus_status` 核对服务身份、端口和历史模式。在本机神经地图点「海马体」或通过 MCP 调用 `hippocampus_overview` 查看用量。详见[个人记忆、数据与加密备份](HIPPOCAMPUS.md)。

## 添加设备

[脊髓通用设备配网规范](DEVICE-ONBOARDING.md)定义扫码入网和器官登记，并为音频与光波预留同一个配网入口。

## 网关

相机、EE05 和 LCD147 的网关分别是 runtime/camera_gateway.py、runtime/display_gateway.py 和 runtime/imu_gateway.py。在实际接线的 Linux 主机运行相应脚本，通过各脚本的 --help 查看配置参数。使用有权限访问对应串口的账号，每台设备使用稳定的 USB by-id 路径和专用端口。

默认登记目录见[海马体](HIPPOCAMPUS.md)。可用 `SPINAL_PROFILE_DIR` 指定独立机体目录，或用 `--settings` 指定设置文件。camera-sources.json、display-sources.json、imu-sources.json 与登记文件同目录。每个文件以实际 organ_id 为键，配置 host、port、cert（本机信任证书路径）、token、usb_device（远端稳定路径）和可选 gateway（宿主显示名）。网关端使用自己的证书、私钥与匹配的令牌。 客户端可用 `token_env` 引用脊髓服务进程中的环境变量；配置 `token_env` 时省略 `token`。新电脑仍需在本机服务环境配置该令牌，并配置可信网关证书。配置文件限制为当前用户可读。修改来源配置后重启运行时并通过实际工具验证。

EE05 的 `display_gateway.py` 可用 `target` 配置 USB、Wi-Fi TCP 或 BLE。可切换的网关在同一配置中登记 `wireless` 对象，包含 `hardware_id`、`wifi`（设备 `IP:端口`）和 `ble`（`ble:设备地址`）。`ee05_switch_link` 完成后，拓扑根据网关实测链路更新。共用射频的专用树莓派可选填 `pi_wifi_profile`（NetworkManager 热点名），以太网上联须常通，服务账号需有非交互执行 `nmcli` 射频与热点管理、`hcitool` 连接参数设置的权限。通过可信 SSH 转发访问 HTTPS 网关时，可用 `forwarded_port` 指定本机转发端口，网关证书须覆盖该地址。 [EE05 无线接入](../port/xiao_s3_ee05/README.md)

`wireless.serial` 可登记网关本机的稳定串口路径，或登记 `ssh:<别名>`。远程串口由接线主机的 `serial_relay.py <Unix socket> --device <串口>` 独占，通过受限 SSH 密钥调用同脚本的 `<Unix socket>` 模式转发。网关使用 `serial_ssh_config` 中的固定主机密钥和别名，`serial_route` 登记 `serial_relay_host`、`serial_relay_name` 和 `device_endpoint`。拓扑据此显示实际的 SSH 与 USB 两段。

`ee05_display` 的 `timing_ms.transfer` 是画布开始传输到设备收图回执的耗时，`refresh_wait` 是之后等待设备确认刷新完成的耗时。

测试运行命令（仓库根目录，已安装 SDK 和 MCP 依赖）：

```sh
PYTHONPATH=spinal-cord/runtime spinal-cord/.venv/bin/python -m unittest discover -s spinal-cord/tests
```


### reCamera

接入方式见[器官适配](ORGAN-ADAPTERS.md#原厂设备怎么包装)。本页的真机验收记录用于复测。

### 调用与协调

Agent 通过 MCP 使用脊髓。诊断或脚本可使用 `python3 spinal-cord/command.py list_organs`，两条入口共用同一份器官登记与执行函数。同一器官有调用在执行时，重复调用返回忙，结束或异常后释放占用。Agent 负责选择设备、编排任务和验证实物结果。当前协调范围为单次调用；多步骤任务租约和跨后端进程协调尚未实现。每台控制主机应复用同一个后端。

### Mac 本机媒体器官

Mac 运行脊髓后可在 `list_capabilities` 查到三个本机器官。它们使用当前系统默认设备，接入 AVFoundation 或 Core Audio，沿用其他适配器的能力调用格式。枚举不会启动摄像头、麦克风或播放。

| 器官 ID | 能力 | 输入和结果 |
|---|---|---|
| mac-camera | camera.capture@1 | 空参数，返回一张 JPEG 及尺寸 |
| mac-microphone | audio.record@1 | duration_ms（250–5000），返回 16 kHz 单声道 PCM WAV |
| mac-speaker | audio.play@1 | wav_base64（最长 5 秒），返回播放时长 |

摄像头使用 FFmpeg，录音使用原生 AVFoundation。首次录音需要 macOS Command Line Tools 编译本地助手，播放使用 macOS 的 afplay。摄像头和麦克风各自遵循系统隐私授权。首次调用需在 Mac 上允许负责运行脊髓的应用访问设备。拓扑上的 verified 来自实际调用成功。播放器回执确认系统完成播放，音量和静音仍由 Mac 的系统输出设置决定。

### 代码归属

- core/ 定义线协议，port/ 实现固件和模拟器，sdk/py/body/ 提供可复用的直连设备读写。
- adapters/ 放独立部署的适配器。runtime/ 负责登记、调用、拓扑和资源协调；mac_media.py 是随本机运行时启动的设备提供者，gateway_client.py 集中管理跨主机鉴权 HTTPS。
- apps/ 放应用自己的行为和入口；skills/ 放 Agent 的启动和工作说明。应用按能力使用脊髓，也可在独占器官时使用 SDK 直连。

### LCD147 远端所有者与实时输入

本机脊髓可通过可信 SSH 登录读取远端脊髓的设备状态。确认屏幕接在哪台主机、远端脊髓在哪个回环端口后，用 `add_relay_brain` 提供 `target` 和 `spinal_port`。也可以给已登记但尚无端口的中继补上此项，本机服务无需重启。已登记的不同端口需要先核对现有设备连接。`list_organs` 的拓扑会显示远端屏幕服务的应答状态，经过核对的屏幕所有者会出现在 `organ_routes`。

LCD147 音频流仍由设备连接所有者提供。在其脊髓上调用 `lcd147_audio_stats`，可观察当前或上一轮音频订阅的队列深度、发送前丢帧、分发间隔和同时发生的显示耗时。升级前保留上一个运行目录及启动命令，备用端口验收时使用隔离配置；切换设备所有者后核验现有应用入口、画面交还和真实音频，再保留新版本。

### 全神经链路扫描

调用 MCP `scan_nervous_system`，或运行 `python3 spinal-cord/command.py scan_nervous_system`。本机可打开 `http://127.0.0.1:8767/nervous-system/`，点击「扫描」，页面按扫描所得的链路逐层绘图。

扫描刷新已登记网关和中继的观测，纳入本机设备发现、既有 LCD 会话和中继器官。已绑定的离线器官仍有节点。缺少地址、USB 身份或网关绑定的登记放在「待接入」，不会出现在主图。主图连线只画已核验、可达或已检测的连接，配置中的离线路径放在节点详情。网关 TCP 可达、协议验证与器官可用分别记录。海马体作为脊髓的进程内组件呈现。本机媒体权限以实际调用为准。没有登记且无法从已知链路发现的设备，需要先接入脊髓。

拓扑链路保留原有 `protocol`。macOS 扫描通过系统路由和硬件端口观察本机出口，能确认时额外返回 `transport_medium`、`local_interface` 和 `medium_evidence=local-route`。Wi‑Fi 或有线 LAN 样式表示该跳的源端出口。两个已登记远端宿主间存在路由边时，也会经现有 SSH 登录分别核对两端 Linux 的路由和网卡，返回 `source_interface` 与 `medium_evidence=remote-route`。VPN 或无法确认的接口保留未知。点击连线可查看各方向的协议、状态、源网段、下一跳和已报告的 BLE 地址。源网段取自出口接口的地址配置，区别于远端设备所在网段。LCD147 板载鼠标另画 BLE HID 输入链路，需板端回报鼠标 ELF 在前台，且 macOS 回报鼠标已连接，公开蓝牙地址与该板 USB 身份匹配。

reCamera 的局域网 WebSocket 预览可直连。在现有 `camera-sources.json` 器官条目中添加 `"direct_preview_url": "ws://相机局域网地址:8090"`，重启脊髓并扫描。器官 ID 保持一致，取图、板载推理和 `vision.observe@1` 使用同一路径。移除该字段并重启可切回原 HTTPS 网关。


远端主机通过稳定 USB 序列号回报实体接线位置。已登记给网关使用的串口仍纳入枚举；扫描保留连接所有者，设备有物理接线证据但缺少 ACK 时显示已检测。

拓扑扫描对接入统一探测的设备要求本次板端 `PROBE_ACK`。主机和网关可达、设备路径存在、历史会话仍在时，可以作为排查线索。没有本次 ACK 的候选设备显示待验证。部署时一起更新板端固件、持有连接的 SDK/运行时和扫描端。XIAO Cam 独占串口的网关需要安装当前 SDK；图传占用串口时配置图传中继的探测套接字。

reCamera 直连时，拓扑显示 Mac 进程内的遥感适配器和 Mac 边框外的 reCamera 异体器官。适配器与设备之间显示原厂 WebSocket 链路；设备链路的核验依据是本次有效预览。

#### reCamera OS 能力覆盖

2026-12-02 在 `Basic WiFi 8G (OV5647)` 上验证。原厂 Supervisor 回报 reCamera OS `0.2.3`，Node-RED 管理接口回报 `4.1.0`。当前部署配置有一个启用的 Dashboard，包含 camera、model 和控制/显示节点。启用是流程配置状态，执行效果由独立的媒体或推理证据确认。原厂 WebSocket JPEG 与推理已接入脊髓；本机探测的 RTSP 554 未连通。

| 所属层 | 覆盖范围 | 脊髓接入与验收 |
|---|---|---|
| Supervisor | 设备型号、板端 OS、发现、资源、日志、时间、网络、账号、OTA 和电源 | `recamera_runtime_status` 已读取设备型号和 OS。后续按实际 OS 接口登记资源、存储、服务状态和日志。修改网络、账号、系统升级或重启通过维护入口，验收要重连并核对板端版本与业务恢复。 |
| Node-RED | Dashboard、自定义流程、事件触发、流程打包和部署 | 已读取 Node-RED 版本及有限的流程清单。下一阶段以登记的流程 ID 管理启停和切换，写入前校验修订，写入后读回配置，并验证该流程产生的数据或事件。 |
| SSCMA / 相机 | JPEG、采集配置、编码、RTSP、板端模型推理、模型与阈值管理 | 已有 `camera_snapshot`、`recamera_inference`、`vision.observe@1`。补流订阅、检测事件、模型查询，之后再接控制。视频以解码新帧验收，推理以实际模型和新结果验收。 |
| 音频、存储和 I/O | 2002 系列的麦克风、扬声器、补光/指示灯、SD 卡与板型相关扩展 | 逐项探测本机型号、驱动和现有接口。录音与播放分开验收，录像核对片段能播放，灯光核对板端状态，SD 登记前检查挂载。 |
| Linux 原生服务 | 原厂接口未覆盖的数据面或本地自主流程 | 有明确需求时部署受限服务，以应用包与服务状态管理。避免和当前 SSCMA 流程同时争抢同一个摄像头管线。 |

Mac 的遥感适配器负责 MCP 调用和格式转换。Supervisor、Node-RED、SSCMA 和新增本地服务归在 reCamera 设备内。拓扑中的媒体链路和管理链路各自按自己的证据更新。OS 版本、Node-RED 版本、流程修订和脊髓适配版本分别显示。

读取 `GET /flows` 前，先核对目标 Node-RED 实例的鉴权要求。MCP 只输出流程 ID、名称、配置是否启用和节点类型。接入写操作前，应通过有权限限制的管理接口写入受管流程，完整流程写入应携带配置修订。 [Node-RED Admin API](https://nodered.org/docs/api/admin/methods/) · [Node-RED 部署与修订](https://nodered.org/docs/api/admin/methods/post/flows/) · [Seeed OS 架构](https://wiki.seeedstudio.com/recamera_os_structure/) · [Seeed 硬件规格](https://wiki.seeedstudio.com/recamera_2002_series_hardware_and_specs/)

#### reCamera 异构器官真机验收

这次在原厂 reCamera OS 上完成。Mac 脊髓遥感适配器通过原厂 WebSocket 读取新 JPEG 和推理，并通过 `recamera_runtime_status` 读取 Supervisor 与 Node-RED 清单。拓扑把 Mac 内的适配器和外部 reCamera 器官分别显示。

声光使用经身份验证的 SSH 做硬件验收。板载扬声器播放 4.5 秒中文招呼，白色补光灯按音频包络完成三次亮灭，板端亮度读回与请求一致，结束后恢复关闭。板载麦克风同时录回 6 秒波形，Mac 转写识别出「你好」和「很高兴见到你」。声光暂未登记为 MCP 能力，也没有部署新的 Node-RED 流程或替换原厂 OS。

#### reCamera 声光能力

Mac 遥感适配器登记 `audio.record@1`、`audio.play@1` 和 `light.set@1`。配过声光接入的 reCamera 在主动扫描时检查录音与播放端点和白灯权限。调用播放时提供 16 kHz 单声道 PCM16 WAV，可选 `sync_light: true` 让白灯随音量包络变化，返回亮度读回序列及恢复后的亮度。录音与播放各有独立锁，白灯和播放共用输出锁。录音 WAV 可以交给已登记的 STT。

部署时将 `adapters/recamera/av_worker.py` 安装到 reCamera 用户目录 `~/.spinal-recamera/av_worker.py`，在设备的 `authorized_keys` 中给专用公钥配置 `restrict,command="/usr/bin/python3 /absolute/path/to/device-user/.spinal-recamera/av_worker.py"`。该命令只接受受限 JSON 音频、灯光请求。Mac 本地的 `camera-sources.json` 在已登记的 reCamera 项下加入 `av_ssh`，字段为 `target` 和私钥绝对路径 `identity_file`。凭据保存在部署侧，重载脊髓后主动扫描一次。

### Linux 神经节自报

支持用户服务的 Linux 主机可运行 [神经节代理](runtime/ganglion_agent.py)。在目标账号创建权限为 `0700` 的 `~/.local/share/spinal-ganglion`，将代理与 `config.json` 放入该目录。在 `~/.config/systemd/user/` 安装 [服务单元](../ganglions/lan/spinal-ganglion.service)，执行 `systemctl --user daemon-reload` 和 `systemctl --user enable --now spinal-ganglion.service`。目标主机需有 Python 3、curl 和 iproute2 的 `ss`。需要注销后继续运行时，为该用户启用 systemd lingering。

代理的 `config.json`：

```json
{"ganglion_id":"my-relay","spinal_protocol_version":"1.0.0","services":{"display-relay":8174}}
```

在脊髓设置文件同目录登记 `ganglions.json`。地址用于合并拓扑中的同一宿主，SSH 目标使用已验证主机密钥的登录配置，`wireless` 标记该主机承担无线接入。

```json
{"my-relay":{"name":"无线神经节","address":"192.0.2.10","ssh_target":"my-relay","wireless":true}}
```

每次扫描经现有 SSH 访问目标账号的私有 Unix 套接字，请求 `GET /v1/probe/<challenge>`。代理回显本次挑战值、稳定 ID、代理和脊髓协议版本及端口观测。脊髓核对挑战值和登记 ID，分别显示神经节自报与下游器官回执。端口监听只表示本机有监听，下游连通和实际数据仍由各自的 ACK 或业务调用验证。

### 神经节就地执行

让神经节在大脑断线后完成一次[反射弧](#反射弧)，需要在神经节主机上运行脊髓。代理默认只回答探测。用 `python3 examples/ganglion_demo.py` 可以先在本机体验。演示创建临时海马体，关闭边缘端 MCP 和设备工作线程，用私有套接字连接两个进程。控制端断开后，虚拟屏完成两次显示。重连后核对图片摘要，再次发送同一启动请求也只执行一轮。跨主机 SSH 和真机需另行验收。

1. **在神经节准备环境**。用同一账号和独立的 `SPINAL_PROFILE_DIR` 运行脊髓和 `python3 spinal-cord/command.py hippocampus_status`。可用 `--no-mcp` 启动脊髓，保留本机命令接口。核实身份后，将返回的 `port` 和 `profile_id` 放入代理 `config.json` 的 `reflex_runtime` 对象，重启代理。例如 `"reflex_runtime":{"port":8767,"profile_id":"<本机海马体 UUID>"}`。扫描结果中的 `reflex_enabled` 表示代理已配置，实际调用时还会核对本机身份和端口。
2. **在神经节授权一轮**。先用 `workflow_app_save`、`workflow_app_prepare` 和 `workflow_run_start` 建立就绪记录。确认每步动作和本地器官后调用 `ganglion_reflex_authorize(ganglion_id, run_id, expected_revision, confirm_bindings, valid_ms=60000)`。绑定是槽名到器官 ID 的完整映射，纯虚拟屏传 `{}`。没有 MCP 时可用 `python3 spinal-cord/command.py ganglion_reflex_authorize -` 从标准输入读 JSON。通过受信连接将结果中的 `permit_id` 交给控制端，避免写入聊天、日志或命令行参数。
3. **从控制端启动或停止**。用 `ganglion_reflex(ganglion_id, operation, permit_id)` 访问已登记的神经节。操作仅有 `execute`、`status`、`stop`。接口只返回进度、模拟标记和已验证步数。断线后用原授权先查 `status`，详细回执在神经节本地用 `workflow_run_status` 核对。

授权最长 5 分钟，覆盖等待和后续动作。授权过期、设备换绑或链路改变时阻止新动作。停止无法撤回已发出的操作。授权仅在本次脊髓进程内有效，重启后先查本地运行记录。授权不包含主动采集、任意脚本、固件升级或转交其他中继。

## 架构术语

| 名词 | 一句话解释 |
|---|---|
| Agent（大脑） | 听懂你的要求，决定调用哪些工具完成任务。 |
| Harness | Agent 的工作环境，例如 Codex，负责加载 Skill 和连接 MCP。 |
| 脊髓 | 管理设备和服务，把它们的能力提供给 Agent 调用。 |
| MCP / 脊髓设备协议 | MCP 连接 Agent 和脊髓。设备协议规定脊髓与底座或神经节如何交换命令和回执。 |
| 机体与宿主 | 机体是一起工作的整套设备和服务。宿主是某个进程实际运行的机器。 |
| 器官 | 能做一件实际事情的硬件或服务，例如相机、扬声器、屏幕。 |
| 本体器官 | 由脊髓直接接入的器官，例如运行脊髓固件的 LCD147。 |
| 异体器官 | 自己运行原厂系统或独立服务，通过适配接入，例如 reCamera。 |
| 遥感适配器 / 网关 | 把设备原有接口接到脊髓，也可代管串口、网络或蓝牙连接。 |
| 神经节 / 无线神经节 | 帮多个器官接入或转发数据的节点。无线神经节可经 Wi-Fi 或 BLE 接入设备。 |
| 中继大脑 | 现有实现中对运行远端脊髓服务、代管器官连接的主机的称呼。 |
| 守护进程 | 持续在后台运行，负责应答扫描或提供一项服务。 |
| 算力器官 | 把算法变成 Agent 可调用的能力，例如语音转文字、文字转语音、YOLO 识别。 |
| [海马体](HIPPOCAMPUS.md) | 在用户设置目录保存个人部署资料，按留存策略保存器官信号。 |
| 神经链路与拓扑 | 链路是信号经过的路径。拓扑是根据扫描结果画出来的连接图。 |
| 扫描与 ACK | 扫描发起探测，ACK 是目标对这一次探测的确认回执。 |
| 底座固件、Core 与 SDK | 固件在板上管理硬件，Core 提供共享协议实现，SDK 供宿主程序调用。 |
| App、板载 App 与 ELF | App 执行一项任务，板载 App 在设备上运行，ELF 是可单独安装的板载程序格式。 |
| 组合型 App | 一项任务分布在多个设备或进程上，例如相机发送、主机中继、屏幕显示。 |
| OTA | 经现有设备连接更新底座固件。 |
| 器官控制权与童锁 | 控制权决定谁能用屏幕等资源，童锁由用户从设备上开启以限制远程切换。 |
| Skill 与 Runbook | Skill 教 Agent 何时怎么做，Runbook 收录可直接尝试的话术和操作步骤。 |
| 能力与能力版本 | 器官对外提供的具体操作及接口版本，例如 `speech.transcribe@1`。 |
| 器官 ID 与链路别名 | ID 用来找回同一器官；别名帮助合并从 USB、Wi‑Fi 等不同路径重复看到的设备。 |
| 板端与宿主端 | 板端是设备本身，宿主端是通过 USB 或网络管理它的电脑。 |
| 本机代理与远端代理 | 分别运行在脊髓所在机器和远端宿主，处理设备访问或状态回报。 |

### 反射弧

在装好脊髓依赖的源码环境运行 `python3 examples/reflex_demo.py`。它用临时海马体启动虚拟屏，发出任务后关闭 MCP 会话，再开新会话核对微笑、比心两帧和 PNG 摘要。不会扫描硬件或改动现有配置。

普通工作流继续由 Agent 逐步执行。想让脊髓独立完成一组预先约定的动作时，用 `workflow_app_templates` 里的 `reflex-demo`。保留步骤的 `action` 和 `verify` 供人阅读，每个步骤都加上结构化的 `reflex`。运行时只解释结构化字段。以下示例等待相机的新照片，然后让 LCD147 显示比心。

```json
{
  "name": "拍照后比心",
  "purpose": "收到一张新照片后给拍摄者一个提示",
  "inputs": {},
  "slots": {"camera": {"kind": "xiao-cam"}, "screen": {"kind": "lcd147"}},
  "steps": [{
    "action": "拍照后在屏幕上比心",
    "verify": "LCD147 确认收到画面",
    "reflex": {
      "on": {"slot": "camera", "signal": "jpeg", "timeout_ms": 30000, "max_age_ms": 2000},
      "show": {"slot": "screen", "mood": "love"}
    }
  }]
}
```

- **触发**。每步等待一次。可用 `{"delay_ms": 1000}` 代替信号条件。等待时间为 1 到 300000 毫秒。只接收开始等待后经脊髓新采集的 JPEG 或 IMU 样本，忽略缓存、历史回放和不同来源。脊髓不会为此主动打开摄像头或轮询传感器。要有其他应用或调用通过 `read_signal`、`camera_snapshot` 或 `lcd147_imu` 产生新样本。IMU 需要配置读取网关。
- **时效**。示例最多等 30 秒，只允许采集开始后 2 秒内的照片触发动作。信号条件可选 `max_age_ms`，取值 1–300000。渲染后、登记真机动作前再次核对。过期就丢弃，继续等到原截止时间，不主动补采。已经发送的命令无法撤回。
- **输出**。`mood` 可选 `happy`、`love`、`sleep`。省略 `show.slot` 使用虚拟屏。真机必须绑定 LCD147 或 EE05。运行时检查 LCD 应答或墨水屏刷新完成票据。回执无法证明肉眼看到的效果。
- **执行**。先保存、预检并用 `workflow_run_start` 建立记录。核对结构化步骤及目标后用 `workflow_run_execute(run_id, expected_revision, confirm_bindings)` 执行。真机的 `confirm_bindings` 须和本轮绑定完全一致。最多同时运行 8 条。每次启动只执行一轮，执行前重新检查版本与设备绑定。
- **停止和恢复**。用 `workflow_run_status` 查询，按最新修订号用 `workflow_run_report` 提交 `stop` 可取消等待和后续步骤。已下发动作仍可收到回执。MCP 会话断开不影响任务。脊髓进程重启后，`interrupted` 要用原运行 ID 显式恢复。尚未触发的步骤重新计时，已登记的下发动作只查原回执。结果不明时停在 `blocked`，查明后才允许人工核对或重试。

### 按需订阅信号

只看一次现状可继续用 `read_signal`。连续观察时，让订阅共享同一个来源。订阅只保存在本机脊髓的内存里，MCP 断开后仍按约定期限运行，服务重启后失效。反射弧和订阅有各自的生命周期。要停止一项同时用了两者的任务，分别停止运行和订阅。

| 需要什么 | 调用方式 | 设备负载 |
| --- | --- | --- |
| 等已有应用采到一张新照片 | `signal_subscribe(organ_id, "jpeg", max_samples=1)` | 默认被动，不开摄像头，不启动采样线程 |
| 点击预览才需要一张照片 | `signal_subscribe(organ_id, "jpeg", interval_ms=5000, on_demand=True, max_age_ms=2000)` | 有主动采集权限时使用。创建后保持空闲，收到 `signal_request_next` 才安排读取 |
| 在用户授权的时段内观察 IMU | `signal_subscribe(organ_id, "imu", interval_ms=1000, duration_ms=30000)` | 共享主动读取，需 IMU 网关 |
| 等待新样本 | `signal_subscription_status(subscription_id, after_sequence=0, wait_ms=10000)` | 最多等 10 秒，后续传上次的 `sequence`。收到数据、错过交付期限或订阅结束时提前返回。查询不会要求设备重采 |
| 看当前订阅或提前停止 | `signal_subscription_status()` 或 `signal_unsubscribe(subscription_id)` | 最后一个主动订阅结束就不再发起新采样。已发出的设备请求可能仍会执行到结束 |

**按需请求**。用 `signal_request_next(subscription_id, after_sequence=0, wait_ms=10000)` 请求一次。下次传上次返回的 `sequence`。同一订阅的并发请求共享第一次请求的等待期，传旧序号只查已有结果。超时后未完成的读取不能交付到下一次请求。只有序号前进且 `latest` 有值时才取内容。按需订阅空闲时没有采样任务，也不计算漏交。等待上限是 10 秒，采集间隔和退避仍然有效。

**调度**。每条订阅独立计算下次采样时间，同来源只为已经到期的需求读取一次。快订阅退出不会重置慢订阅的间隔。JPEG 至少间隔 5 秒，IMU 至少 1 秒，从采集结束算起。器官忙时仍可接收前台结果。失败后加倍退避，额外退避最长 60 秒。短期内反复退订重订也要遵守同源冷却。订阅默认 30 秒，最长 5 分钟。同时最多 32 个订阅和 4 个采样线程。`max_samples` 默认为 0，表示仅受时限约束。达到指定有效样本数后自动完成。

### 怎样识别过期和漏交

例如希望每秒取一次 IMU，可设 `interval_ms=1000, max_age_ms=500, deadline_ms=1500`。一次读取花了 700 毫秒，会被判为过旧。持续 1.5 秒仍未收到有效样本，记一次漏交。两个限制都可省略或设为 0，启用时取值 1–300000 毫秒。交付期限要给采集本身留出时间。

| 状态字段 | 能确认什么 |
| --- | --- |
| `sample_age_ms`、`freshness` | 从脊髓发起采集到现在的年龄，包含采集耗时。尚无样本为 `empty`，未设上限为 `unbounded`。设上限后为 `fresh` 或 `stale`。过期后 `latest` 为空，序号保留 |
| `stale_drops` | 送到订阅前就已超龄的样本数，不计入 `max_samples` |
| `deadline_misses`、`overdue` | 未交付有效样本的完整期限数，以及当前是否超期。收到有效样本后重新计时，保留累计值。无查询时不启动计时线程 |
| `errors` | 该订阅应当读取时发生的采集错误次数。器官忙和取消不计入 |
| `skipped` | 传入 `after_sequence` 后，已交付但消费者跳过的中间样本数。主动降频不算跳过 |

这些指标衡量脊髓收到和交付的信号。当前 JPEG 和 IMU 读取接口没有连续的设备帧号，无法据此推断硬件丢帧率。需要原图或 IMU 数据时用 `history_get(sample_id, max_age_ms=...)`，按[海马体接收时间](HIPPOCAMPUS.md#信号历史的请求语义)再次检查。缓存和历史回放不计作新样本。设备换绑后原订阅不跟随新设备。

独立的摄像头健康检查也会产生请求。本机器官登记表对在线网络摄像头每 30 秒自动探测一次，连续失败后按 30、60、120 秒重试。发现断线或恢复也会相应延后，另计扫描轮次和网络耗时。手动扫描与拍照仍可立即发起。单路取图成功会更新探测时间。双路预览独立检查。USB 原有视频流、外部网关和适配器的后台活动不受订阅控制。

在源码环境运行 `python3 examples/signal_budget.py`，对比四个消费者各取三次模拟 IMU 的请求量，并检查保留按需订阅时的空闲状态、超龄拒收和漏交检测。测量范围是主机请求和采样线程，设备功耗需另用真机测量。

### 电量与后台静默

`organ_power_status(organ_id)` 只查当前机体的已有数据。电量来自已获授权的设备读数。待机、唤醒和开机状态来自已登记并匹配设备的本机 OTA 回报。超过 90 秒的证据标为 `stale`。醒着的证据过期后状态变为 `unknown`。最后一条是 `standby` 时继续保护设备，直到收到匹配的 `woke` 或 `booted`。没有回报时不推测电量或睡眠状态。

| 想做什么 | 操作和影响 |
| --- | --- |
| 暂停后台访问十分钟 | `organ_rest(organ_id, 600000)`。暂停自动探测和主动采样，阻止等待中的反射弧继续操作该器官。最长 24 小时，运行时重启后清除临时静默 |
| 看能否恢复 | 查 `rest_remaining_ms` 和 `background_blocked`。前者只表示软件静默剩余时间，后者也考虑设备待机回报 |
| 提前解除静默 | `organ_rest(organ_id, 0)`。保留设备待机保护。已阻止的订阅和反射弧不会自行重启 |

静默不会向设备发送休眠或唤醒指令。手动访问仍可用，被动订阅仍可接收已有来源的信号。已经发出的操作、现有 USB 视频流和独立网关仍可能工作。要测续航还需要在真机上记录电流。

### 本地 App 库

神经链路图里的「应用仓」挂在脊髓上，点击可导入、搜索和分享本地 App。拖放 App 到器官，或先点 App 再点器官。图上会核对目标资格，确认卡显示同槽替换影响。部署时目标节点亮起，有明确的已核验路径时沿路径播放传输动画。安装回执到达后，打开器官的 App 卫星节点，可启动、停止或切换。应用仓是本地软件节点。

| 库里看到的状态 | 你可以做什么 |
|---|---|
| 已配置来源 | 目标器官已经内置对应发布公钥时，选中、拖放、确认即可安装。 |
| 第三方签名 | 可以浏览和分享。先核对发布者提供的指纹，由设备所有者授权到要安装的器官，再拖放安装。 |
| 未签名草稿 | 可以导入裸 `.elf` 后查看，发布者完成签名后导入签名包才能安装。 |

**首次安装第三方 App。** 放到器官上时，落点会提示需要所有者确认。下载确认单，请所有者核对来源指纹并签名，上传签好的文件后页面自动回到安装检查。每台器官可允许一个第三方来源。应用仓里的「已允许的第三方来源」提供撤销入口，撤销后该来源的 App 会停止运行，旧安装失效。签名命令见 [ELF 发布指南](../port/ELF-APPS.md)。

**分享给其他用户。** 选中已签名的发布项，点击「导出所选」下载 `.spinalapp`。包内包含 ELF、清单、签名兼容声明和发布公钥，收件人按自己的器官授权。签名包里只应放可公开的构建，设备密钥和本机配置留在原环境。旧分享包可能未附公钥，由接收方的本地预配置公钥验证。

App 库位于脊髓设置文件同级的 `app-library/`。目前 LCD147、EE05 和 XIAO Cam 新底座支持第三方发布者协议，连接所有者、网关和器官底座需同时支持；其它板型的签名安装入口见 [ELF 机制与发布命令](../port/ELF-APPS.md)。

Agent 使用 `app_library_list`、`app_library_import`、`app_library_export`、`app_library_check`、`app_library_install`。设备所有者可用 `app_library_trust_prepare` 生成请求，再由 `app_library_trust_apply` 提交已签名的授权文件，由器官自己验证。
