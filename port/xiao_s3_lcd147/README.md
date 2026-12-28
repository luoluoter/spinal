# port/xiao_s3_lcd147 — 首板

[本板线协议与能力映射](PROTOCOL.md)

板:Seeed XIAO ESP32-S3 + 1.47" 320×172 触摸扩展板。

## 固件功能全景

基座固件管理硬件、连接和前台。板载 ELF 可以在没有主机会话时运行，脊髓和脑层 App 可以通过 Body 会话使用屏幕和传感器。两条路径共用硬件，由基座分配使用权。

```mermaid
flowchart TD
    BOOT["上电／重启"] --> PREF["读取板上配置<br/>连接方式 · 开机项 · 语言 · 蓝牙"]
    BOOT -->|"按住 USR1 开机"| MAINT["本次走 USB 维护<br/>跳过自启，保留原配置"]
    MAINT --> NERVE
    PREF -->|"决定本次连接"| NERVE["USB 串口／Wi-Fi STA／SoftAP<br/>每次启动只激活一种"]
    PREF -->|"无开机项或 ELF 启动失败"| MENU["Board Apps"]
    PREF -->|"开机项为 SYSTEM"| SYS["SYSTEM 管理页"]
    PREF -->|"开机项为 ELF"| RUN["ELF 运行时<br/>先停止旧 App 并释放资源，再启动新 App"]

    HOST["主机 · 脊髓／脑层 App"] <-->|"发现、握手、命令和事件"| NERVE
    NERVE <--> SESSION["Body 会话<br/>共享画布 · 传感器上报 · 状态 · App 管理"]
    SESSION -->|"上传 ELF，校验后发布"| STORE["板载应用仓<br/>多个 ELF 共存，安装受余量和单包上限约束"]
    SESSION -->|"远程启动／停止／切换"| RUN
    SESSION -->|"签名固件更新"| OTA["A/B OTA<br/>写非运行槽 → 试启动 → 确认或回滚"]
    OTA --> BOOT

    STORE -->|"列出已安装项"| MENU
    MENU -->|"打开 SYSTEM"| SYS
    MENU -->|"打开所选 ELF"| RUN
    MENU -->|"保存开机项"| PREF
    STORE -->|"提供容量、余量和应用占用"| SYS
    SYS -->|"修改语言、蓝牙和开机项"| PREF
    SYS -->|"确认后卸载 ELF"| STORE
    SYS -->|"确认切换连接后重启<br/>Wi-Fi 试连失败回 USB"| BOOT

    INPUT["触屏 · USR1／USR2"] --> DISPATCH["输入分发<br/>普通输入交给当前所有者"]
    DISPATCH --> MENU & SYS & RUN & SESSION
    DISPATCH -->|"系统手势优先"| GUARD["系统覆盖层<br/>退出确认 · 童锁 · USB 恢复"]
    GUARD -->|"双键约 2 秒，松开后确认退出"| MENU
    GUARD -->|"双键继续按满约 5 秒<br/>确认锁定／解锁前台"| RUN
    GUARD -->|"USR1 约 5 秒，松开<br/>再按 USR2 约 3 秒"| BOOT

    RUN --> APPS["画布槽 · 声谱 · HWCheck<br/>Pointer／Touch Trigger · Camera Preview"]
    APPS -->|"蓝牙获准时发送 HID"| BLE["电脑／手机"]
    CAMERA["外部相机发送端"] -->|"独立 JPEG TCP 数据流"| APPS
    RUN -->|"申请屏幕及所需输入"| OWNER["基座分配硬件使用权<br/>本机占屏时，远端画布返回忙"]
    SESSION -->|"共享模式下收发画布与事件"| OWNER
    MENU & SYS --> OWNER
    GUARD -->|"覆盖当前画面"| OWNER
    OWNER <--> HW["LCD／背光 · 触屏／按键 · IMU · 麦克风 · 电池 ADC"]
    HW -->|"电压采样 → 曲线估算百分比"| BAT["电量读数<br/>状态页／SYSTEM · HWCheck · 远端上报"]
```

- **连接和前台分别管理。** 板载应用占屏期间，主机仍可查设备状态。主机断开时，固件释放远端画布并清理未完成的 ELF 安装，本机 ELF 可以继续运行。
- **设备身份独立于连接方式。** SYSTEM 设备详情显示芯片固定的硬件 ID，切换 USB、Wi-Fi 或 SoftAP 时沿用该 ID。
- **电量是电压估算值。** 固件约每两秒采样并按曲线换算百分比。这个读数无法判断是否正在充电。

命令、应答及安装权限见[板型协议](PROTOCOL.md)，通用 ELF 生命周期见[板载 ELF 应用](../ELF-APPS.md)。

## 板卡事实(全部继承 openring 真机验证值,勿凭感觉调)

| 事实 | 值 | 备注 |
|---|---|---|
| 面板 | **JD9853A**(非 ST7789),Seeed_GFX2 官方初始化 | rot1 横屏 MADCTL=0x28,colstart 0 / rowstart 34 |
| SPI PCLK | **20MHz**(40MHz 在此玻璃出坏点) | 分块 4092B 同步事务 |
| 字节序 | 帧缓冲 LE,面板线序 MSB-first,推屏逐行交换 | |
| microSD | 与 LCD 共用 SPI2 的 SCK/MOSI，各用各的片选 | 卡的 CS 为 GPIO43，MISO 为 GPIO8 |
| 触摸 | AXS5106L @0x63(I2C SDA=5 SCL=6),reg 0x01 报告 | 横屏映射 (lx,ly)=(ry,rx) |
| PSRAM | 八线 @80M,16MB QIO flash;canvas 110,080B malloc 一次入 PSRAM | SPIRAM_USE_MALLOC 阈值 16K |
| 冷启动 | 上电 350ms 余量;RST 150/150;init 后全 GRAM 扫黑 | 雪花前科 |
| 官方文档 | [Seeed wiki: 1.47" touch display getting started](https://wiki.seeedstudio.com/getting_started_1.47_inch_touch_display_esp32s3/) | 引脚占用表/I2C 总线共享(D4,D5)/D16 电池 ADC 禁外用/背光 D18 PWM——排查硬件前先对照;RF/天线细节在其 XIAO ESP32-S3(S3 Plus)主控 wiki |

## microSD 只读

关机后插入 FAT32 卡，把书放在 `/books`，例如 `BOOK.TXT`。LCD147 启动时尝试挂载一次，再初始化屏幕。没插卡或挂载失败时，照常启动屏幕。当前版本换卡后需重启。

Agent 通过现有脊髓连接调用 `lcd147_sd_status` 查询挂载结果，调用 `lcd147_sd_read` 按偏移读取最多 512 字节。访问限于 `/books` 下的 8.3 短文件名，字母用大写。需要更长的内容时按读取字节数推进偏移，直到 `eof`。

## 构建与更新

载入 ESP-IDF 后在本目录构建。先核对实物容量、设备分区表和串口，确认 ota_0 可覆盖且布局与 partitions.csv 一致。

```sh
idf.py build
python -m esptool -p "$PORT" -b 460800 write_flash 0x300000 build/body_xiao_s3_lcd147.bin
python "$IDF_PATH/components/app_update/otatool.py" -p "$PORT" switch_ota_partition --slot 0
```

## 查看固件与恢复 USB

- 新会话的首条输入发送 `STATUS\n`（文本配网窗口，支持 USB 和 TCP）。读取以 `BODY:STATUS ` 开头的一行，包含固件版本、构建指纹、运行分区、当前通道和自启动以来的音频丢块数。连接中也可能收到二进制 HELLO。
- 开机或重启前按住 USR1，等状态页显示 serial 后松开。本次只启用 USB 串口，原有 Wi-Fi 设置保存在 NVS。需要持续走 USB 时，在文本窗口发送 `NERVE:serial\n`。

### 两键恢复到 USB

运行中的 LCD147 可从任意通信模式进入 USB 恢复流程：

1. 单独长按 **USR1**，右上角显示 5 秒倒计时。看到 \`SWITCH TO USB SERIAL\` 后松手。
2. 在确认画面出现后的 12 秒内，单独长按 **USR2** 3 秒。看到 \`USB SERIAL SAVED\` 后，设备自动重启并使用 USB 串口。
3. 同时按两键或超时会取消。切换只保存启动通道，已保存的 Wi-Fi 配置可以继续用于随后切回 Wi-Fi。

复位已确认的 LCD147 串口可使用本目录的 `bash rescue.sh "$PORT"`。

## 开源硬件外壳

[外壳设计与打印文件](enclosure/README.md)包含 LCD147 前壳、电池快拆后盖、四个一体打印按键和免支撑打印方向。

## A/B OTA

### 云端拉取

LCD147 的 cloud OTA 构建使用 `CONFIG_BODY_LCD147_CLOUD_OTA=y`。将 `BODY_LCD147_CLOUD_OTA_CONFIG_DIR` 指向包含 `lcd147_ota_deployment.h` 的目录，提供 `LCD147_OTA_BASE`、`LCD147_OTA_CERTIFICATE` 和 `LCD147_OTA_TOKEN`。当设备以 Wi-Fi STA 模式联网且 IMU 初始化通过，才开始轮询。USB 和自持热点模式继续提供维护入口。

使用 `../esp32/publish_cloud_ota.py --board lcd147`，为指定设备和当前固件发布下一版。目录格式、签名和备用槽处理由 Watcher 共用组件实现。验收依次核对一次正常更新、下载中断后旧固件继续运行，以及健康检查失败后的回滚。真机还须检查显示、触摸和 IMU。

仅对已通过 USB 引入 OTA 固件的设备启用。首次引入前通过 USB 备份分区表和 OTA 启动元数据，核对现有 bootloader 已启用 rollback 且旧槽仍可启动。只写空闲应用槽，保留 factory。后续使用 OTA 工具更新。

构建时传 `-D "BODY_OTA_PUBLIC_KEY_FILE=/path/to/public.der"`，设备内仅包含 P-256 DER 公钥。对应私钥由发布端保管。未配置公钥的固件拒绝 OTA 操作。配置公钥的设备只接受 USB 上的旧文本 `SLOT:`，Wi-Fi 切槽通过签名 OTA 命令完成。

```sh
python3 port/xiao_s3_lcd147/ota.py LCD147_IP:7788
python3 port/xiao_s3_lcd147/ota.py LCD147_IP:7788 --key /path/to/private.pem \
    --expect CURRENT_BUILD --image /path/to/body_xiao_s3_lcd147.bin
```

上传经当前设备会话独占执行。固件校验签名和 SHA-256，按序写入非运行槽，验证应用镜像，再经独立签名授权切槽。试启动后验证新构建指纹、运行槽和三帧新 IMU 数据，再发送签名确认。试运行 90 秒未确认时，固件自动回滚并重启。传输中断不改变启动槽。

验收时还可指定 `--outcome interrupt`（上传首块后断开，验证旧构建继续运行）或 `--outcome rollback`（试启动后不确认，等待并验证旧构建恢复）。完成验收后恢复原会话所有者，并重新检查触摸、显示和 IMU。公钥签名保护此 OTA 协议，硬件安全启动与防降级需由设备部署策略单独配置。


## 板载应用

标准 LCD147 底座支持声谱、蓝牙鼠标、触摸扳机、图传取景器、HWCheck 以及独立的 RGB565 画布槽（ID 2，`canvas`）。蓝牙 HID 的宿主由底座提供，Pointer 和 Touch Trigger 仍单独发布为带签名的 ELF。

各应用可同时保存在 `board_apps` 的 192 KiB 文件分区内，按板端可用空间判断是否能安装。旧共享槽里的应用继续可用，画布槽的历史文件原地保留。安装和切换复用 USB、Wi-Fi STA 或 SoftAP 的 Body 会话。已安装的应用可通过板载菜单或 MCP 启动。

### 在屏幕上启动和切换

首次开机显示板载应用菜单，菜单列出设备状态和已安装的 ELF。SYSTEM 首页和空闲诊断页都可以短按上键进应用列表，短按下键进设置。长按上键约 0.8 秒松手可为已连接的主机授权安装，长按下键进入 USB 恢复向导。

主机发起需要实体授权的安装时，屏幕会提示「按住上键 0.8 秒」。看到「松手授权」后松开，再在主机重试安装。安装时会显示接收进度、验证和结果。

App 占用输入时，同时按住 USR1 和 USR2 约 2 秒，看到 `EXIT APP` 后松开。按 USR2 退出并返回菜单，按 USR1 取消。继续按满 5 秒进入童锁确认。童锁开启时先通过原有 5 秒手势解锁。

- 触摸一行选中，点「打开」启动，点「设为开机项」保存。用实体键时，上键和下键短按分别上移、下移，长按上键选中，长按下键返回。选中后，短按上键选左侧「打开」，短按下键选右侧「设为开机项」，长按上键确认，长按下键取消。
- 菜单右侧的 `>` 表示短按，`>>` 表示长按。按住时先点亮短按提示，约 0.65 秒后点亮长按提示，松手执行。
- 选 `SYSTEM` 保存开机项后，下次开机直接进入本机管理页。保存的 ELF 无法启动时显示菜单。
- `SYSTEM` 首页显示电量、蓝牙、连接和应用仓。点「设置」进入列表，从屏幕中间上下滑选项目，点中间进入编辑，再左右滑选择值，点中间确认。实体键在浏览时短按上键或下键移动，长按上键进入编辑，长按下键返回。编辑时短按选择上一个或下一个值，长按上键确认，长按下键取消。
- 设置包含连接方式、蓝牙、中英语言、应用与存储和设备详情。使用已保存的 Wi-Fi 凭据入网，试切 Wi-Fi 时 30 秒未拿到 IP 则保存 USB 模式并重启。切换连接和卸载应用需要单独确认。
- 上电时按住 USR1 会跳过本次自启动，并进入 USB 维护模式。开机项保存在设备上，独立运行的 ELF 可以仅用电池启动。

- [七彩声谱与童锁操作](../../apps/spectrum/README.md)
- [板载应用的签名发布和切换](../ELF-APPS.md)
- [板载应用协议](PROTOCOL.md#lcd147-板载应用协议-v1)

中文界面使用 Noto Sans CJK SC 位图字形子集，许可见 [SIL OFL](../../apps/sticky-wordcards/assets/OFL.txt)。
