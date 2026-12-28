# 板载 ELF App

板载 App 是一份可单独安装到器官上的程序。底座固件继续管理驱动、连接、资源和应用生命周期，应用可以独立发布、更新和切换。例如，LCD147 的七彩声谱在板上采音和绘制，省去逐帧往返主机的开销。

## 共享签名槽

以下入口的标准签名 ELF 传输共用 [body_elf_slot_command](esp32/components/body_elf_slot/body_elf_slot.c)。板型先检查启动标识、代次、连接归属与本地限制。共用组件检查目标槽、正在运行的应用、签名和内容版本，只有新传输的 BEGIN 返回 applied 时才继续发送分片。

| 板型入口 | 仍由本板处理 |
| --- | --- |
| [EE05](xiao_s3_ee05/main/ee05_apps.c) | 物理认主、访客许可、传输会话与刷新 |
| [LCD147](xiao_s3_lcd147/main/board_app.c) | 童锁、存储与菜单。画布槽（ID 2）保留独立安装通道 |
| [XIAO Cam](xiao_s3_cam/main/camera_app.c) | 相机资源与旧传输通道隔离 |
| [Watcher](sensecap_watcher/main/watcher_app.c) | 运行中应用、显示与资源切换 |
| [Sticky](reterminal_sticky/main/sticky_apps.c) | 单应用槽、断开清理与屏幕状态 |

重传同内容不会创建新授权。已安装、低版本和签名错误按[协议回执](../core/PROTOCOL.md#板载应用控制和签名清单)区分。旧固件可能仍只返回 failed。固件 OTA 继续走独立验签、试启动与回滚流程。

## 固件生命周期与本机退出

支持板载 ELF 的固件复用核心的应用切换、自启结果及本机退出确认规则。ESP32 通过共享 ELF 组件保存开机应用 ID。未设置、应用不可用或启动失败时进入板型定义的安全界面。维护启动跳过自启，并保留以前的设置。已有设备可逐步接入这套规则，迁移前仍按本机原有行为运行。

系统保留的手势先由固件处理。进入系统手势后取消应用按键状态，退出确认与取消产生的按下和松开都由固件消费。应用的输入处理与固件退出操作分离。具有双键和屏幕的 LCD147 支持同时按住两键 2 秒后松手，USR2 确认返回菜单，USR1 取消。继续按到 5 秒时优先进入原有童锁流程。

### 多应用仓的容量与运行约束

LCD147 的目标是按剩余空间安装多个 ELF，列表数量由实际安装记录决定。现有共享槽留作迁移来源，保留已安装的画布应用和 HWCheck。优先复用现有 `board_apps` 文件分区，实际确认空间和更新需求后再评估扩容。

安装预检读取板端的总容量、已占用和可用空间，将新包、资源、文件开销和更新所需的临时空间纳入判断。安装过程中保留正在使用的版本，候选包通过签名和完整性校验后再更新安装记录。空间不足时返回所需和可用字节，由用户选择卸载哪些应用。

菜单只读取安装元数据，按需翻页。启动应用时才加载 ELF 和它需要的资源，退出后回收内存。Flash 安装容量与运行所需的 RAM、PSRAM 和资源占用分别检查。应用 ABI 支持范围和签名校验继续由板端实施。

## 先决定代码跑在哪

| 要做的事 | 优先放在哪里 | 为什么 |
|---|---|---|
| 声谱、触摸触发 | 同一块板的 ELF | 输入、计算和输出都在本地，延迟和带宽开销低。 |
| 相机拍一张照片给墨水屏 | Agent 通过 MCP 调两件器官 | 低频任务可以直接复用已有能力，通常无需另做常驻程序。 |
| 连续图传 | 相机端输出 JPEG，屏幕端解码上屏，中继按连通性选择 | 设备必须交换画面。中继尽量转发压缩数据，避免每帧都到主机解码、重编码和刷画布。 |
| 要求板端跑不动的模型 | 把推理放到算力器官，采集和显示留在各自端侧 | 为缺的算力跨设备，仍按实际需求选择帧率和分辨率。 |

选择顺序是先检查设备已有能力，再看板端能否满足延迟、内存和功耗目标，最后决定要跨链路传什么。比较图传时固定画面尺寸和画质，同时测帧率、延迟和丢帧。LCD147 经中继接收 JPEG 并板载解码已实测全屏 **6.61 FPS**，板对板 Wi-Fi 直连尚无端到端验收；详情见[图传 Benchmark](../apps/camera-preview/BENCHMARK.md)。

## 仓库如何维护

| 位置 | 职责 |
|---|---|
| [应用目录](../apps/README.md) | 每个应用维护源码、资源、板载入口、构建方式和验收步骤。 |
| [公共生命周期](../core/app_runtime.c) | 验证目标可用、停止旧 App、释放旧占用、启动新 App 并公布实际状态。 |
| [ESP32 安装槽](esp32/components/body_elf_slot/) | 共享槽安装的签名、分块、摘要和发布序号校验。LCD147 的画布槽由板型单独实现。 |
| [板型固件](README.md) | 定义 App ID、槽、硬件权限和 ELF 装载入口，处理板级恢复。 |
| [脊髓 MCP](../spinal-cord/runtime/mcp_bus.py) | 使用已登记器官的当前连接所有者查询、部署、启停和切换。 |

二进制 ELF 由对应应用工程构建，例如 [LCD147 硬件自检](../apps/hwcheck/README.md) 的产物是 `lcd_hwcheck.app.elf`。Git 保存源码和构建配置，发布时记录对应源码提交、目标板型、ABI、App ID、发布序号和 SHA-256。签名私钥和本地网络配置留在发布环境。

**固件版本**跟踪底座镜像，**ABI**约束固件与 ELF 调用接口，**发布序号**用于判断对应签名槽是否接受更新。调整声谱配色可以只换 ELF。修改触摸采样、硬件驱动或装载器需要更新底座固件。

## 安装与切换

```mermaid
sequenceDiagram
    participant H as Agent / MCP
    participant O as 设备连接所有者
    participant B as 目标板固件
    H->>O: 查询已安装与运行状态
    O->>B: LIST / STATUS
    B-->>H: 板端状态回执
    H->>O: 提交 ELF 和签名清单
    O->>B: BEGIN → APPEND → COMMIT
    B->>B: 验签、校验摘要和发布序号
    B-->>H: 安装结果
    H->>O: 请求启动或切换
    O->>B: ACTIVATE
    B->>B: 校验条件、释放旧资源、启动目标 ELF
    B-->>H: 结果与当前活动 App
```

1. 查 `board_app(operation="list")` 或 `board_app_report`，确认目标实例、已安装 App 和当前运行状态。
2. 按板型工程构建，使用匹配签名公钥的发布账号生成清单，再通过 `board_app(operation="install")` 安装。连接中断或校验失败时，重新读取板端状态再决定是否重试。具体槽格式和分块规则见[设备协议](../core/PROTOCOL.md)。
3. 调用 `start`、`switch` 或 `stop`。LCD147 和 EE05 的修改操作使用最新 `boot_id`、`generation`，避免在设备重启或另一个调用已经改动状态后应用过期操作。LCD147 的童锁限制远程启停和切换。
4. 用设备对应的证据验收。LCD147 可读首屏提交耗时和活动 App，图传读上屏计数，EE05 等实际刷新票据。若要确认物理效果，再做现场观察。

停止 App 会释放前台资源，已安装包仍在。当前 MCP 支持安装、启停和切换，通用删除接口尚未提供。板载 ELF 与固件共享地址空间，适合部署可验证来源的签名程序，安全边界仍由底座与板级接口承担。

## 板型和验收入口

| 板型 | 已有实现与验收 |
|---|---|
| LCD147 | 画布槽（ID 2）独立保存。声谱、鼠标类和取景器使用公共签名安装流程，实际容量按板端回报核对。见[七彩声谱](../apps/spectrum/README.md)与 [LCD147](xiao_s3_lcd147/README.md)。 |
| XIAO Cam | 源码支持图传及省流两个签名槽，复用采集回调和 USB 会话所有者。两个槽独立安装与切换的验收以实际板端回报为准；板对板无线直连待验证。见[相机固件](xiao_s3_cam/README.md)和[图传 App](../apps/camera-preview/README.md)。 |
| EE05 | [月历](../apps/ee05-calendar/README.md)、[壁纸](../apps/ee05-wallpaper/README.md)和[阅读器](../apps/ee05-reader/README.md)以及今日大字日历使用独立签名槽，App ID 为 34、35、36、37。 |
| Watcher | `heartbeat` 和 `canvas` 两个签名 ELF 槽，各自安装、启停和切换。`heartbeat` 启动后每 3 秒通过 `input.events@1` 发布一条 `app_message`。`canvas` 槽的应用持有屏幕和触摸，停止后重画 Body 画面。见 [Watcher 板型说明](sensecap_watcher/README.md)。 |
| XIAO Hand | 板载 ELF 生命周期尚未接通。 |

## 从构建到发布、授权与撤销

### Mac 上的 Pi 画稿与认主

**签名证明谁发布了这份内容，认主决定设备是否长期信任这个身份。** 同主省去额外授权，仍要逐包验签。ChatGPT 登录、模型 API Key、Mac 应用签名和器官主人密钥相互独立。

1. Pi 只生成受限的画稿文本。Flutter 在 Mac 本地编译 ELF，预览和写入使用相同的编译结果。签名助手随客户端打包，通过独立进程的输入管道调用。它按硬件号优先使用机体已登记的主人身份，否则首次检查时在当前机体的 `hippocampus/app-owner.pem` 初始化 P-256 密钥。不会向模型、MCP 或网关交出私钥。
2. `ee05_ink_plan` 核对板端启动号、代次、运行应用、固件和 USB 主人回执。仅支持 EE05 的 34、37 两个画稿槽。旧的发布者授权不能推断为已认主。App 将已签名作品加入本机应用库，保留原有导入和发布者验证。
3. `ee05_ink_install` 只接收本机库条目及与审批对应的设备、版本、摘要和归属快照。若原应用正在运行，按界面告知的计划先停止。首次认主或异主单次授权由设备核对按键，单次授权直接续写已批准的传输。同主和完成认主的设备走常规应用库预检与安装。
4. 每次写操作核对状态代次，启动后读取目标版本和前台应用。缺少回执时只读回状态，不重复写入。运行态回执无法代替墨水屏物理显示验收。

### 手动打包与分享

App 使用两份签名。板端签名清单绑定 App 槽位、发布序号、ELF 大小和摘要；分享声明再绑定包 ID、兼容固件及包内容。公钥指纹是 P-256 SPKI DER 的 SHA-256。LCD147 的兼容值是固件完整构建指纹，EE05 的兼容值是实际固件版本。发布序号在同一个槽内递增。签名工具在仓库根目录运行。

```sh
python3 spinal-cord/runtime/app_publish.py publish \
  --kind ee05 --app calendar --id example-calendar --release 42 \
  --firmware '<已验证的固件版本>' --name '日历' --description '墨水屏月历' \
  --elf calendar.elf --key /path/to/publisher-private.pem --out calendar.spinalapp
```

发布方把 `.spinalapp` 给使用者，首次合作时也通过独立可信渠道提供公钥指纹。使用者导入包后，可在本地 App 库查看指纹、授权指定器官并安装。

### 官方发行配置

设备供应方可在构建底座时用 `-DBODY_APP_RELEASE_PUBLIC_KEY_FILE=/path/to/release-public.der` 内置发布公钥，同时把**同一个**公钥以 PEM 配置到宿主 App 库的 `lcd147-release-public.pem` 或 `ee05-release-public.pem`（设备旧发布公钥仍使用 `*-public.pem`）。旧版固件原有的内置密钥继续兼容已经签发的 App。项目仓库没有统一发行密钥，构建方需为自己的发行配置发布公钥。底座内置发布公钥的更换走固件更新。发布私钥与设备管理私钥分别保存。

```sh
openssl pkey -in /path/to/publisher-private.pem -pubout -outform DER -out release-public.der
openssl pkey -pubin -inform DER -in release-public.der -out ee05-release-public.pem
```

### 所有者授权

在 App 库下载授权或撤销请求后，持有该设备的固件管理信任根私钥的一方执行下面命令。命令会显示器官硬件 ID 与指纹，再要求输入硬件 ID 确认。签好的许可文件可以交给操作方从页面导入。硬件 ID、启动标识、App 代次和授权代次都参与验签，器官重启或 App 状态变化后应重新生成请求。

```sh
python3 spinal-cord/runtime/app_publish.py authorize \
  --request publisher-request.json --key /path/to/device-owner-private.pem \
  --out publisher.spinaltrust
```

LCD147、EE05 与 XIAO Cam 需使用支持发布者指令的底座，连接所有者和 SDK 同步更新，EE05 的显示网关也需更新。每台器官最多授权一个额外发布者。更换或撤销会使旧授权代次下的已安装 App 失效，并释放其占用的前台。EE05 的墨水屏会保留上一帧，直到再次刷新。此机制只覆盖本地 App 库和共享签名槽，LCD147 画布槽（ID 2）沿用独立安装流程。板载 ELF 与固件共享地址空间，确认发布者和确认包来源是授权者的责任。

## 从已配置的 HTTPS 发布源取 App

发布者用现有的签名发布工具输出 `<发布项 ID>.spinalapp`，并将文件放到 HTTPS 发布目录。由部署者通过独立渠道核对发布公钥指纹，再在脊髓设置同目录创建 `app-release-sources.json`：

```json
{
  "demo-apps": {
    "base_url": "https://releases.example.com/board-apps/",
    "publisher_sha256": "<已核对的 64 位小写十六进制公钥指纹>"
  }
}
```

`app_release_sources` 列出已配置的来源 ID 和指纹。调用 `app_library_fetch(source_id, item_id)` 会拉取指定发布包，核对发布项 ID、发布者指纹、ELF 与分享签名，然后放进本地 App 仓。重新取同一包不会产生重复条目。该调用只负责取包。部署仍通过 `app_library_check` 和 `app_library_install`，设备所有者按板端信任规则确认授权。

发布者可用同一把发布密钥生成浏览用的签名目录，再把它与各 App 包放在同一个 HTTPS 目录：

```sh
python3 spinal-cord/runtime/app_publish.py index preview.spinalapp --key release-private.pem --out index.json
```

Agent 用 `app_release_list` 浏览指定发布源，按用户确认的发布 ID 和 `expected_release` 取包。发布源只面向支持包摘要的运行时，可给 `index` 加 `--pin-digests`。目录列出的 `package_sha256` 是实际 `.spinalapp` 文件的摘要，取包时传 `expected_sha256`。面向旧运行时时沿用默认目录格式。目录和 App 包分别验签，取包后仍需通过目标板的安装预检和发布者授权。
