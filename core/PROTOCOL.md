# body 协议 · PROTOCOL.md

本文定义脊髓运行时与设备之间的线协议。Agent 入口和适配器能力接口分别见 [脊髓 MCP](../spinal-cord/README.md) 与 [能力契约](../spinal-cord/CAPABILITY-CONTRACT.md)。**改动先改此文件,后改码;双端各自对着本文测试向量测。**
状态:§1 帧层 M1 已实现(core/frame.c);§2 消息层 M2 已实现(core/msg.c);§3 流式重组已实现(core/stream.c)。

核心帧可承载于 TCP、USB 等字节流。字段默认小端，具体端点、传输适配与扩展见文末板型索引。

## 脊髓设备协议版本

当前版本为 `1.0.0`。它表示脊髓 MCP 与板端共享的设备协议契约，独立于 MCP 标准传输协商版本、帧头编码版本和各板型固件版本。每次协议变化更新 `core/protocol_version.h` 和 Python SDK 的 `SPINAL_PROTOCOL_VERSION`，不兼容改动升主版本，向后兼容的新增能力升次版本，兼容修正升补丁版本。

MCP 的 `spinal_protocol_info` 和扫描结果提供主机期望的 `spinal_protocol_version`。新板端在 49 字节 ACK 后增加三个字节，依次是协议的主、次、补丁版本，取值 0–255。收到本次 ACK 后逐字段比较，相同为 `aligned`，不同为 `mismatch`，缺少回报为 `unknown`。版本对齐只说明声明一致。固件产物版本和构建指纹分别用于发布与 OTA 验证。

## 1. 帧层(M1 实现)

```
0   2  magic = 'b''o'(0x62 0x6F)
2   1  version = 0x01          不识别即断连 —— 协议漂移防线
3   1  type  0x41 EVENT(设备→agent) 0x42 CMD(agent→设备) 0x43 RET(设备→agent 回执)
4   2  length u16-LE(payload 字节数)
6   n  payload
6+n 2  crc16 u16-LE,覆盖字节 [0, 6+n)
```

- 帧总长 ≤ **4104B**(2026-11-23 重审:912 时代块级 RET 往返主导帧延迟,放大预算减块数;
  接收环 8KB 承载,host/设备/sim 三侧同步)→ payload ≤ **4096B**
- CRC = CRC-16/CCITT-FALSE(多项式 0x1021,初值 0xFFFF,无反射,无异出)
- 任一字段不符(魔数/版本/长度越界/CRC)→ 整帧丢弃

**测试向量**

| 输入 | 输出 |
|---|---|
| CRC(`"123456789"`) | `0x29B1`(标准校验值) |
| 帧 CMD payload=`"Hi"` | `62 6F 01 42 02 00 48 69 1A 8E`(机器生成,C/Python 双实现交叉验证) |

**预算推导**(canvas 用):4096 payload − 9 消息头 = 4087B → 每帧 ≤ **4086 像素字节**(2043 px RGB565)。

## 2. 消息层(M2 定稿 · 已实现 core/msg.c)

payload 首字节 = 子命令 id。字节序小端。

| type | id | 名称 | 方向 | 载荷(继 id 之后) |
|---|---|---|---|---|
| EVENT | 0x01 | HELLO | 设备→agent,TCP 建立后立即 | devid 8B · fw u32 · w u16 · h u16 · codecs u8 |
| EVENT | 0x02 | TOUCH | 设备→agent | x u16 · y u16 · phase u8(0 down / 1 move / 2 up) |
| CMD | 0x01 | CANVAS | agent→设备 | seq u16 · x u16 · y u16 · w u16 · h u16 · codec u8 · 像素 |
| CMD | 0x03 | BACKLIGHT | agent→设备 | percent u8 |
| CMD | 0x04 | FRAME_BEGIN | agent→设备 | 复活(2026-11-23 撕裂修复):`[4, w u16, h u16]` 开批 —— 块落设备内存攒脏区,压逐块 RET |
| CMD | 0x05 | FRAME_END | agent→设备 | 复活(2026-11-23):`[5]` 原子提交本帧(脏矩形合并一次上屏)+ 汇总 RET(seq=最后块,status=本帧最坏) |
| CMD | 0x06 | ~~TAKEOVER~~ | 已裁撤(D1) | 同上;锁体系随单路激活消亡 |
| CMD | 0x07 | ~~BYE~~ | 已裁撤(D1) | 同上;断开即会话结束 |
| CMD | 0x08 | AUDIO_CTRL | agent→设备 | **2026-11-26 新增**:`{mode u8}` 1=开 PCM 上行(ear 模式),0=关;旧固件吞咽不回执 |
| EVENT | 0x07 | AUDIO | 设备→agent | **2026-11-26 启用**(原 TAKEN 墓碑让位):PCM 16k/16bit/mono 原始样本,每块 ~640B(20ms),ear 模式下行 |
| RET | 0x01 | CANVAS_RET | 设备→agent | seq u16 · status u8(0 ok / 1 rejected) |


**画布锁/TAKEOVER 体系(2026-11-18 定稿)→ 2026-11-21 D1 裁撤**:单路激活后设备同一时刻只有一条神经、一个会话,画布单写者由结构保证 ——
owner 锁、TAKEOVER 协商/抢占/密码、TAKEN 通知、BYE 全部退役。历史定稿
原文见 git(this commit^)。host 侧残留调用(sdk takeover()/BEGIN/END)
发出的 0x04-0x07 被新固件吞咽,不回执、无副作用。

**批量模式与汇总回执:2026-11-21 D2/D3 裁撤 → 2026-11-23 复活(修正案)**。
裁撤依据(RET 风暴/四处竞态)由单路激活 + per-session ctx + 设备批状态复位结构性消除;
复活依据 = 真机撕裂实证:"即收即刷"在面板扫描中写入产生新旧条带拼贴(2026-11-23 用户肉眼确认,
浏览器 sim 同帧干净对照)。现行语义:

- **非批量 CANVAS**(老 host/sim e2e):即收即刷 + 一帧一 RET(不变)
- **批量帧**(BEGIN..END):块落设备内存攒脏区,压逐块 RET;END 原子提交
  (脏矩形合并一次上屏)+ **一条汇总 RET**(seq=最后一块,status=本帧最坏)
  主机应为每个完整批次读取一条汇总回执。
- 整屏重绘仍推荐一条 RLE16 大帧(codecs bit1;sdk 自动分带),批量帧用于
  脏矩形流，例如一帧有多个局部更新的画面。

- **codecs 位**:bit0 = raw RGB565-LE;bit1 = RLE16(run u16 LE + value u16 LE 对,
  恰好填满矩形;固件与模拟器均支持,sdk 自动分带 + 单行 raw 兜底)。
  caps 位不置即不存在 —— 能力协商即契约
- **CANVAS 约束**:w,h ≥ 1;codec 0 时 pixlen == w·h·2;越界矩形/坏长度 → RET status=1,不断连
- **seq**:agent 全局自增,设备原样回执 —— 丢帧对账用
- 连接即会话:单 TCP,设备同时只服务一个 agent;断开 = 会话结束
- 无心跳/无认证/无 ROTATE(M3 真机有旋转需求时先改本 spec)

**测试向量(机器生成,C/Python 双实现交叉验证)**

| 消息 | 字节 |
|---|---|
| HELLO(devid="BODYSIM1", fw=1, 320×172, codecs=0x01) | `01 42 4F 44 59 53 49 4D 31 01 00 00 00 40 01 AC 00 01` |
| TOUCH(160, 86, down) | `02 A0 00 56 00 00` |
| CANVAS(seq=7, rect 0,0,2×1, codec0, px=BEEF,1234) | `01 07 00 00 00 00 00 02 00 01 00 00 EF BE 34 12` |
| CANVAS_RET(seq=7, ok) | `01 07 00 00` |

**预算更新(2026-11-23)**:CANVAS 消息头 12B(id+seq+x/y/w/h+codec)→ 每帧像素 ≤ 4096−12 = **4084 像素字节(2042 px,恰好整)**。

## 3. 流式重组(已实现 core/stream.c)

TCP 是字节流,帧无分隔。接收侧规则:

- 累积缓冲,凑齐 `8+length` 字节即验帧(魔数/版本/CRC),通过则上抛,整帧消费
- 魔数不匹配或长度字段非法:逐字节滑动扫描重新对齐(垃圾流可重入)
- 魔数对但版本/CRC 错:丢弃该整帧,继续
- 半帧留在缓冲,等后续字节;缓冲上限 = 2×BODY_FRAME_MAX

## 板端存活探测（PROBE / PROBE_ACK）

主机在当前连接发出 `CMD 0x3E`，后跟本次随机生成的 16 字节挑战。板端从同一连接以 `RET 0x3E` 回显挑战。带版本的回复在原 17 字节后追加 ESP 应用描述符中运行镜像的版本字段（32 字节，NUL 结尾）。主机也接受 17 字节的早期回执，版本留空。仅本次时限内收到相同挑战才算核验成功。无响应、旧挑战或坏帧均不构成核验。该命令由 core 会话处理，不申请应用、屏幕、麦克风或其他资源。中继仅透传，不能代答；连接所有者负责串行化与其他板端操作。

## 板载应用控制和签名清单

共享 `app_runtime` 定义控制顺序与操作编号。在使用 Body 帧的标准应用控制路径上，CMD 和 EVENT 的首字节为 `0x31`。板型决定支持的操作、槽位、App ID、状态版本、资源占用和兼容格式。

- 标准命令头为 15 字节，依次为 `command u8 · op u8 · request_id u32 · expected_boot_id u32 · expected_generation u32 · app u8`。
- 标准状态头为 19 字节，依次为 `command u8 · op u8 · request_id u32 · result u8 · boot_id u32 · generation u32 · active_app u8 · flags u8 · app_count u8 · version u8`。标志按板型及状态应答版本解释。
- 操作为 `0 LIST`、`1 STATUS`、`2 ACTIVATE`、`3 RELEASE`、`4 BEGIN`、`5 APPEND`、`6 COMMIT`、`7 ABORT`。有状态的控制和传输使用板端提供的启动标识及代次。先取状态，再决定是否重试。
- 结果为 `0 applied`、`1 busy`、`2 stale`、`3 unsupported`、`4 denied`、`5 failed`、`6 locked`、`7 already_installed`、`8 older_release`、`9 bad_signature`。
- 共用签名槽在 BEGIN 检查已授权的现有记录、发布序号与内容摘要。相同内容返回 7，不进入写入阶段，也不证明本次提交的签名有效。未超过最低发布序号返回 8，签名不受信任返回 9。旧底座可能只返回 5。未知结果按失败处理，重新读取清单后决定下一步。
- 共用 ESP32 签名槽的清单为 `size u32 · release u32 · sha256 bytes[32] · DER signature`。签名覆盖 ASCII 域 `BODY-APP-HID-SLOT-V1`、一字节 App ID、清单前 40 字节，按此顺序拼接。域名是线协议字面值；应用类型由板型定义。发布序号按实际存储槽比较，提交前校验暂存 ELF 的摘要及板型兼容性。

### 板载签名槽的发布者授权

- `11=TRUST_STATUS` 用 15 字节标准命令头读取，无附加负载。成功返回 46 字节 `id u8 · op u8 · request_id u32 · hardware_id bytes[6] · publisher_epoch u16 · publisher_sha256 bytes[32]`。硬件 ID 使用裸 eFuse MAC 字节，指纹按 DER 公钥计算，全零表示没有额外发布者。旧底座可能返回 `unsupported` 或超时。
- `12=TRUST_UPDATE` 在标准头后附加 `action u8 · expected_publisher_epoch u16 · public_key bytes[91] · signature bytes[variable]`。动作 `1` 绑定 P-256 SPKI DER 公钥，`0` 撤销并省略公钥。签名是 P-256 ECDSA DER，覆盖 ASCII `SPINAL-APP-TRUST-V1`、硬件 ID 6 字节、命令头中的 `expected_boot_id u32` 与 `expected_generation u32`、签名前的附加字段，按顺序拼接并做 SHA-256。设备使用固件管理公钥验证。两项操作均忽略命令头的 `app` 字段。
- 修改使用标准状态回执。传输中的写操作返回 `busy`，旧启动标识或 App 代次返回 `stale`，错误签名或授权代次返回 `denied`，存在并启用了前台童锁的实现可返回 `locked`。成功会持久化并递增授权代次，推进 App 代次，停止因变更失效的活动 App。主机应重新读取 `TRUST_STATUS` 确认。
- 签名槽优先验证固件预置公钥，再验证已授权公钥。后者的安装记录绑定授权代次，撤销、更换或固件回退均不会继续承认旧安装记录；回退后的固件通过保留的槽 ID 高位拒绝识别第三方记录。发布者记录在设备 NVS，断开连接不改变授权。

### 电脑签发的设备归属和单次安装

LCD147 的通用签名槽、Watcher、XIAO Cam、Sticky 显式启用。旧固件或仅接受实物确认的板型不可降级为长期授权。EE05 不开启下列签发入口。

- 11 请求 app 字段设为 0xfe 时，支持的板型在 46 字节回执后增加 owned u8。0 表示没有主人，1 表示已认主。旧回执没有此字段。普通请求仍返回原长度。
- 12 增加 2 认主、3 解绑。2 与 1 字段相同，管理密钥签发，已认主时拒绝。3 与 0 字段相同，仅接受当前主人签名。签名仍覆盖动作、MAC、启动 ID、应用代次、授权代次和可选公钥。已认主期间拒绝 0 和 1。变更后重读 11 核对授权代次、归属标志及指纹。
- 单次安装先由签发端校验原始分享包和发布者签名。保留原安装清单的前 40 字节，替换后续签名为主人对以下内容的 P-256 ECDSA SHA-256 签名，DER 编码。依次拼接 ASCII `BODY-APP-ONCE-V1`、MAC 6 字节、boot u32、generation u32、epoch u16、槽 ID u8、清单头 40 字节。整数小端。仍走 BEGIN、APPEND、COMMIT，提交成功后代次推进，同一许可不能再次安装。未成功提交且代次未变时允许重试。此许可不授予签发人其他权限。

### EE05 的本地认主与单次许可（0.5.36 候选）

只接受 USB 会话，沿用 15 字节命令头和小端序。不要把 11 返回的额外发布者直接当成主人。21 不可用时提示升级，禁止降级到 12 自动授权。

| 操作 | 请求 | 成功回执 |
| --- | --- | --- |
| 21 OWNER_STATUS | 无负载 | 55 字节，依次为 id、op、request_id u32、boot u32、generation u32、MAC 6 字节、epoch u16、发布者 DER 的 SHA-256 32 字节、owned u8 |
| 22 OWNER_REQUEST | app 字段为动作，附下述数据 | 标准状态，applied 仅代表开始等待按键 |
| 23 OWNER_COMMIT | 与 22 同会话、启动、代次、动作和数据，可换 request_id | locked 时继续等待，stale 时结束。成功消费请求，不得复用 |

- 动作 1 认主，数据为槽 ID u8、P-256 SPKI DER 91 字节、该槽的签名安装清单。仅写入发布者归属。已认主时禁止覆盖，12 也不能修改。官方密钥不参与个人认主。
- 动作 34 至 37 为异主应用，仅携带 DER 和安装清单。成功等价于该包的 BEGIN，继续 APPEND、COMMIT，不保存异主公钥。同主与官方应用走原安装协议，版本防回退仍生效。
- 动作 2 抹除血契，动作 3 恢复出厂，均无数据。2 递增授权代次，使旧个人应用和异主应用失效。3 成功只代表清除标记已落盘，重启后先清除用户存储、应用及网络配置，再清标记。失败时保留标记供重试。
- 60 秒内需等屏幕刷新并松键，重新长按 B2 两秒，恢复出厂需五秒。B1 或 B3 取消。会话结束清除等待状态。主机在认主或解绑后重读 21，核对设备、代次及公钥指纹。

## 板型协议索引

- [LCD147](../port/xiao_s3_lcd147/PROTOCOL.md)
- [EE05](../port/xiao_s3_ee05/PROTOCOL.md)
- [XIAO Cam](../port/xiao_s3_cam/PROTOCOL.md)
- [SenseCAP Watcher](../port/sensecap_watcher/PROTOCOL.md)

## 器官说明书（DESCRIBE v1）

主机在收到 HELLO，且本连接的 PROBE 成功后，可发 `CMD 0x3F`，负载为 opcode 与本次请求 ID（u32-LE）。支持的板端返回 `RET 0x3F`，回显请求 ID，随后附 UTF-8 JSON，最多 1024 字节。版号 1 保持现有 HELLO、PROBE 和 board_app 不变。旧固件可忽略该请求。

- 顶层含 `schema:1`、与 HELLO 一致的 `board`、显示名 `name`、签名包板型 `package_kind`、`diagnostics` 标准能力 ID 数组，以及 `elf`（无 ELF 时 slots 为空）。
- `elf` 含 `version:1`、`max_bytes`、`status_format`、`mask_base`，以及 `slots`。槽位含 `id`、签名分享包键 `key`、显示名 `name` 和 `installable`。槽位表示支持范围，已安装和正在运行仍以 board_app 查询为准。
- `mask-v7` 将 v7 状态字节 16 右移三位后，用槽号减 `mask_base` 索引。EE05 基数为 32，槽 34–36 仍在字节 16，可选字节 19 的 bit 0 表示槽 37 已安装。EE05 的 BEGIN 可返回 7（同版本同内容已安装）、8（发布序号不够新）或 9（签名不受信任）。`lcd147-flags` 使用 LCD147 现有 v3–v6/v8 状态布局。控制器共用 LIST/ACTIVATE/RELEASE 和签名安装命令，延续 boot ID、generation、签名与回读校验。
- 主机只执行已实现的能力版本。响应须匹配当前请求与板型；无法理解的应答应报告协议不兼容。超时时只可为已知的旧板型使用兼容定义。说明书不授权写操作。EE05 墨水屏最终刷新是独立结果，启动回执只表示板端运行状态。

### 独立应用版本读取

`BODY_APP_RELEASES`（20）沿用应用命令帧。回复为小端 `command:u8 op:u8 request:u32 boot:u32 generation:u32`，随后每条为 `app:u8 release:u32`。EE05 返回 4 条共 34 字节。LCD147 0.2.4 的说明书声明 `elf.releases`，返回 6 条共 44 字节，编号为 1、3、4、5、6、7。画布槽（ID 2）使用独立加载器，不在这份发布序号表内。序号 0 不作为已安装的证据。仅合并本次请求且启动 ID 和代次与应用清单一致的回报。旧固件不支持时保留已安装状态，版本未知。
