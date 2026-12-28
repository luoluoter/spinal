# LCD147 协议适配

[通用设备协议](../../core/PROTOCOL.md) · [板型说明](README.md)

启动时的文本通道选择与低级维护入口见 [ESP32 板型通用维护命令](../esp32/README.md#启动维护命令)。

## USB 六轴原始采样

串口的 Body 帧会话中发送 CMD 载荷 `79 49 4d 55 31 30 34`（`0x79` 加 ASCII `IMU104`），每 450 ms 续订一次。1.5 秒未续订或串口会话结束时关闭 FIFO。Wi-Fi 不接受此指令。原来的 `0x03` 事件仍沿用原有单位和频率。

每次转换产生一条 EVENT，载荷为 25 字节，小端 `<BIQ3h3h`。依次为 `0x79`、32 位序号、设备时间（微秒）、加速度 XYZ 和角速度 XYZ。六轴均为有符号 16 位原始计数，每计数分别对应 0.061 mg 和 8.75 mdps。标称采样率为 104 Hz。

时间轴以首个 FIFO 样本出队时的 ESP 单调时钟为起点，后续按每帧 24 位硬件计数器差值（每格 25 µs）累加。首帧仅作基准。主机按相邻设备时间差积分，不能使用 USB 或网络到包间隔。序号按 32 位回绕，重启采样、溢出或总线异常会产生序号间断。发现间断时应重新建立起点，间断长度不代表实际丢样数。硬件格式参见 [ST AN5130 第 8.8 节](https://www.st.com/resource/en/application_note/dm00472670-lsm6ds3tr-c-always-on-3d-accelerometer-and-3d-gyroscope-stmicroelectronics.pdf#page=94)。

若传感器必须重启采样，先发送 10 字节 EVENT `<BB4sI`。依次为 `0x7a`、原因码、FIFO 状态寄存器原值和附加信息。原因码 1 到 5 分别指 FIFO 溢出、数据未对齐、状态读取失败、样本读取失败和时钟间隔异常。原因码 5 的附加信息是原始计数差。USB 会话退出时不保证能上报原因，仍需校验序号与时钟。

原因码 6 是经相邻样本验证的时间戳修正，不重启采样。此时 `0x7a` 的最后八字节换为两个小端 `uint32`，保留连续两帧的原始 24 位计数差。仅当两项分别加减相同的 256 或 65536 后都落在 370–415 个计时单位，才修正中间时刻。两帧总时长和六轴原始值不变。正常帧不等待下一帧。无法验证的异常间隔按原因码 5 处理。

## LCD147 板载应用协议 v1

**现行行为。** 下文的应答版本指板载 App 应答格式。

| 操作 | 当前条件 |
|---|---|
| 查询清单及状态 | 可在童锁开启时查询 |
| 远程启动、停止或切换 | USB 和 Wi-Fi 均可发起。使用当前启动标识和代次，童锁开启时返回 `locked` |
| 安装签名 ELF | 板端校验签名、摘要和发布序号；匹配当前启动标识和代次。Wi-Fi 无需实体按键授权 |
| 画布槽（ID 2）手动安装 | USB 可直接发起；Wi-Fi 单独按住 USR2 约一秒后松开，授权随会话断开而清除 |
| 本机切换 | 单按 USR2 至少 2.2 秒后松开，在共享画面和当前共享槽 App 之间切换；受童锁和实体键所有权约束 |

命令和应答均使用子命令 `0x31`。命令走 CMD，应答走 EVENT，各字段为小端。

- 命令共 15 字节，依次为 `id u8 · op u8 · request_id u32 · expected_boot_id u32 · expected_generation u32 · app u8`。
- 应答共 19 字节，依次为 `id u8 · op u8 · request_id u32 · result u8 · boot_id u32 · generation u32 · active_app u8 · authorized u8 · app_count u8 · version u8`。
- 操作 `0=LIST`、`1=STATUS`、`2=ACTIVATE`、`3=RELEASE`。前两项只读，后两项依赖当前启动标识和代次。应用 ID 1 为声谱，状态中的 ID 0 表示共享模式。相同会话最近一次完全相同的切换命令复用原应答。
- 结果 `0=applied`、`1=busy`、`2=stale`、`3=unsupported`、`4=denied`、`5=failed`。旧固件忽略该命令，主机可探测后回退。收到超时先查询状态。
- 在板载占屏或画布批次被切换中断时，CANVAS_RET 状态 `2` 表示繁忙，批内只返回汇总应答。繁忙不计入拒帧重连阈值。旧 AUDIO_CTRL 和 BACKLIGHT 无回执，在器官被板载应用占用时忽略。
- v1 旧固件曾将 Wi-Fi 切换和本地会话授权绑定。新固件的条件以上表为准。恢复手势优先于 App。

画布槽（ID 2，`canvas`）使用 `0x31` 独立安装，应用数量在安装确认后增加。应用安装以 `4=BEGIN` 开始，`5=APPEND` 在 15 字节命令头后追加一个传输块，`6=COMMIT` 验证可加载性和 ABI 后发布，`7=ABORT` 删除暂存包。安装要求匹配的启动标识和代次，签名和手动安装分别按上表处理。连接结束清理暂存包。

- `8=METRICS` 返回 `id u8 · op u8 · request_id u32 · generation u32 · unload_us u32 · load_us u32 · ready_us u32 · first_flush_us u32`。
- `9=IDENTITY` 返回 `id u8 · op u8 · request_id u32 · boot_id u32 · firmware_elf_sha256 bytes[32]`。

LCD147 的实体授权手势完成后，设备应在自身界面明确反馈授权结果。成功表示当前连接获准发起画布槽手动安装，断开即撤销。未连接时应提示先连接主机。实体按键、字样、提示时长和恢复覆盖层由设备适配层实现。提示不改变当前应用和器官使用权。

### microSD 只读

沿用 `0x31` 命令的 15 字节请求头，`expected_boot_id`、`expected_generation` 和 `app` 填零。应答前缀为 `id u8 · op u8 · request_id u32 · "SD"`，其中 `"SD"` 是两个 ASCII 字节。

| 操作 | 请求追加字段 | 应答追加字段 |
|---|---|---|
| `16=SD_STATUS` | 无 | `mount_error i32 · capacity_bytes u64`。成功时错误码为零，失败时容量为零 |
| `17=SD_READ` | `offset u32 · size u16 · filename ASCII`。大小为 1–512，偏移最大 2³¹−1 | `result u8 · offset u32 · file_size u32 · data`，数据长度由帧长度确定 |

读取只接受 `/books` 下的大写 8.3 文件名，字母、数字和下划线有效。结果码依次为 `0=applied`、`1=unmounted`、`2=invalid`、`3=not_found`、`4=io_error`。偏移等于文件大小时，返回成功和空数据。

### 前台童锁 v2

LCD147 的 0x31 状态应答在 v2 保持 19 字节。第 16 字节（从 0 起）是位标志，bit0 表示允许切换已安装应用，bit1 表示童锁开启，bit2 表示当前连接有 ELF 安装权限。ACTIVATE 和 RELEASE 在锁定时返回 6=locked。状态仍可读取。童锁切换会推进代次，并使之前的切换请求失效。

LCD147 通过两个实体键同时按满五秒进入确认，必须先松开两键，再按任意一个实体键。当前应用为空时不启用童锁。解锁使用同样的手势。锁定不随连接结束而解除。设备重启时回到未锁定的共享模式。签名安装和画布槽手动安装的条件见上表。

### 安装进度和签名清单 v3

v3 的 BEGIN 接受四字节总长度。附带签名时依次传入总长度 u32、发布版本 u32、
32 字节 ELF SHA-256 和 DER ECDSA 签名。画布槽的签名覆盖 [`CANVAS_SIGNATURE_DOMAIN_V1`](main/canvas_elf.c) 的 ASCII 字节（不含末尾空字符）与前 40 字节清单。设备使用固件内置发布公钥验证，
对签名发布检查单调版本，并在 COMMIT 校验完整文件摘要后才更换应用。
本地可信 USB 或实体授权的手动安装保留。已安装的应用切换继续遵守童锁。
旧客户端省略总长度时，设备只显示已写入字节数。

LCD147 蓝牙鼠标实验构建在 v3 应答的 `authorized` 字节中设置 bit 3，表示支持应用 ID 3（`pointer`）。`app_count` 继续记录声谱与画布应用的数量，接收端根据 bit 3 额外列出鼠标。

标准 LCD147 底座支持应用 ID 1（`spectrum`）、2（`canvas`）、3（`pointer`）、4（`touch_trigger`）、5（`camera_preview`）、6（`hwcheck`）。v6 应答的 bit 3–7 依次指示 Pointer、Touch Trigger、Spectrum、Canvas、Camera Preview 是否已安装，`app_count` 包含已安装的 HWCheck。画布槽沿用上文的独立签名清单。其余应用的安装使用操作 4–7，头部 App ID 随整个传输保持一致。清单为 `size u32 · release u32 · sha256 bytes[32] · DER signature`，签名域是 ASCII `BODY-APP-HID-SLOT-V1`、一字节 App ID 和前 40 字节清单。多应用仓按 App 分别保存发布号，安装完成后递增 generation。

操作 13 返回应用仓容量。应答前六字节为 `APP_CMD · op · request(u32 LE)`，随后五个 u32 LE 分别表示已挂载、可用预算总量、已占用、剩余预算和单包上限。

操作 14 使用当前 boot ID 和 generation 打开本机 SYSTEM 概览。操作 15 查询 SYSTEM 状态。两者返回同样的 26 字节格式，随后五个 u32 LE 分别为结果、是否显示、是否中文、已提交的 SYSTEM 帧数和 generation。帧数用于验证页面正在刷新。

### 时停与 v8 清单

App ID 7（`time_stop`）使用多应用仓的签名安装流程。LIST 和 STATUS 可将命令头的 App ID 设为 7 请求扩展应答。使用 App ID 7 的普通状态应答为 20 字节，保留 v6 布局，将 byte 18 设为 8，byte 19 的 bit 0 表示时停已安装，byte 17 的应用数量包含时停。其余 App ID 保留原 v6 应答。

### LCD147 实体键所有权

运行时由板端一处采样并消抖。共享会话收到原有 BUTTON 边沿，前台 HID App 持有实体键时，边沿交给该 App。系统恢复和双键童锁手势优先，占用期间暂停向共享会话和 HID App 分发按键。系统接管或 App 切换时，已按住的按键会取消。两键都释放后，新所有者从下一次按键开始接收事件。取消前已经送出的 HID 按下会释放以避免粘键。

### LCD147 JPEG 取景器

板载应用协议 v6 分配应用 ID 5 给 camera_preview，安装状态字节 bit 7 表示已安装取景器。操作 10 返回 26 字节，前六字节沿用 APP_CMD · op · request(u32 LE)，随后为五个 u32 LE，依次是 TCP 已连接、收到帧、上屏提交帧、解码失败、被新帧替换的待上屏帧。每次启动清零计数。

JPEG 数据面使用 TCP 8091。接收端先发送 32 字节配对口令，发送端随后连续输出 length(u32 BE) · JPEG。每帧独立编码，当前尺寸为 320×240，单帧最大 64 KiB。发送端、接收端各维护最新帧缓冲。控制和低频统计仍走板载应用协议。

### Pointer 启动诊断

`CMD 0x31` 子操作 `18` 使用原有 15 字节请求，回显请求 ID。17 字节 EVENT 的偏移 6 为最近一次 Pointer 启动阶段（0 无记录、1 读槽、2 初始化 ELF、3 重定位、4 ELF reset、5 BLE、6 完成），偏移 7 为 i32-LE ELF 错误码。偏移 11 为 BLE 阶段（0 成功、1 禁用、2 初始化栈、3 设置名称、4 统计服务、5 注册服务），偏移 12 为 i32-LE BLE 错误码，偏移 16 为板端蓝牙开关。读取不启动应用。BLE 阶段与错误码仅在 Pointer 启动阶段为 5 时适用。
