# EE05 协议适配

[通用设备协议](../../core/PROTOCOL.md) · [板型说明](README.md)

启动时的文本通道选择与低级维护入口见 [ESP32 板型通用维护命令](../esp32/README.md#启动维护命令)。

## BLE 接入

支持 BLE 的 EE05 还接受 `NERVE:ble`。服务 UUID 为 `467a40a0-bda9-4dda-95b2-f4a1bbcd1010`，同前缀的 `1011` 为加密写入，`1012` 为通知。主机完成绑定和加密后订阅 TX，再向 RX 写入单字节 `00`。设备随后发送 HELLO。GATT 分片拼成同一字节流，使用相同的帧及 CRC。

## 试切链路

| 帧类型 | 子命令 | 名称 | 方向 | 负载 |
|---|---|---|---|---|
| CMD | 0x0A | EE05_LINK | 网关→EE05 fw ≥3 | action u8（1 试切、2 确认、3 查询是否已确认）· nerve u8（0 USB 串口，需 fw ≥4；1 Wi-Fi；3 BLE）· token u32 |
| EVENT | 0x09 | EE05_LINK_RET | EE05→网关 | action u8 · nerve u8 · token u32 · accepted u8 |

EE05 试切重启后只消费一次试切记录。50 秒内未收到新链路上的确认，或试切期间再次重启，直接按原设置启动。

## 壁纸面板

`CMD 0x0B` 的头部是 `op:u8, slot:u8`。旧操作 0–5 仍可管理槽 1–4。固件 0.5.4 起，槽 5 使用相同的写入和显示流程，并支持以下操作。

| 操作 | 参数 |
| --- | --- |
| `6` 读五槽状态 | `slot=0` |
| `7` 清空 | `slot` 为 1–5 |
| `8` 预览读回 | `slot` 为 1–5，后接 `offset:u16, length:u16`，小端，每块最多 864 字节 |

`EVENT 0x0A` 回传 `op, slot, ok, occupied_mask, selected_slot`，随后是小端 `ticket:u32` 和各槽 `crc32:u32`。旧操作配合旧槽号时回传四个 CRC，其余回传五个。读回成功时，位图分块跟在五个 CRC 后面。客户端拼接 48,000 字节后核对 CRC。`selected_slot=0` 表示当前没有可报告的选择。清空写入一条更新的空记录，五槽固件重启后仍视为空槽。回退到四槽固件时，它可能读到被清空槽的旧记录。

## USB 直连卸载 ELF

固件 0.5.10 起，USB 串口的应用清单（状态版本 7）在 flags 的 bit 2 宣告卸载能力。客户端确认后，用标准应用命令 `0x31` 的操作 `19 REMOVE` 提交目标槽号，携带刚读取的启动标识和 App 代次，无附加负载。运行中的目标或写入中的槽返回 `busy`，其他链路返回 `denied`。收到 `applied` 后重读清单确认目标槽已消失。卸载保留发布序号和独立存放的书页、壁纸等数据。

## 电子书

固件 0.5.5 识别 `CMD 0x0C`，后接 `op:u8, page:u8`。页号从 1 开始，每页是 48,000 字节的单色图。

| 操作 | 参数 |
| --- | --- |
| `0` 状态 | `page=0` |
| `1` 开始导入 | `page` 为总页数（1–64），其后为整本书的 `crc32:u32` |
| `2` 书页分块 | `page` 为页号，其后为 `token:u32, offset:u16, bitmap`，各页和块按顺序写入 |
| `3` 提交 | `page=0`，其后为 `token:u32` |
| `4` 跳页 | `page` 为目标页号，阅读器须已启动 |
| `5` 取消导入 | `page=0`，其后为 `token:u32` |

`EVENT 0x0B` 回传 `op, page, ok, page_count, current_page, next_page`，以及 `ticket:u32, upload_token:u32, book_crc32:u32`。多字节字段为小端。上传令牌只在开始时返回，连接中断或 180 秒无数据会放弃临时书稿。提交后书页可离线读取，通过刷新票据核对上屏结果。

## 显示刷新与物理输入（HELLO fw ≥ 2）

EE05 keeps the legacy RGB565/RLE16 canvas and one-byte FRAME_END. A tracked
submission begins with FRAME_BEGIN using the advertised dimensions, covers
the full canvas left-to-right on every row (no gaps or overlaps), and ends with `05 ticket:u32` (nonzero, little-endian).
The CANVAS_RET acknowledges receipt. Query the latest tracked refresh
separately. A new tracked submission supersedes the previous ticket.

- With HELLO fw ≥ 5, a reader can append `01` to the tracked FRAME_END
  to request a fast refresh. The canvas still contains the complete frame.
  The panel uses a full refresh when it lacks a confirmed previous frame.
  HELLO fw 5 also cleans after four consecutive fast refreshes. Starting at
  fw 6, a short B2 press in shared reading mode clears ghosting by redrawing
  the last confirmed page locally. This keeps the host refresh ticket unchanged.
  The same BUSY and ticket rules apply to canvas submissions. Older firmware
  receives the original five-byte command.
- CMD `09` queries status and enables timestamped buttons for the current
  session. EVENT `08` returns `ticket:u32, refresh:u8, nerve:u8, battery_mv:u16,
  battery_pct:u8, buttons:u8, uptime_ms:u32, mac:6B`. Refresh values are 0
  idle, 1 queued, 2 refreshing, 3 complete, 4 BUSY timeout, 5 SPI error,
  6 incomplete canvas. Nerve values are 0 serial, 1 Wi-Fi STA, 2 SoftAP, 3 BLE.
  Battery is the boot sample (0 mV = unavailable). Button mask bit 0/1/2
  corresponds to B1/B2/B3. Uptime wraps at 2^32 ms.
- After the first status query, BTN EVENT `04 button:u8 down:u8 uptime_ms:u32`;
  otherwise the legacy event omits uptime. Button IDs are 1..3. Edges debounce
  for 25 ms and timestamps use the same clock as status.
- Complete requires successful SPI writes and a BUSY high-to-low cycle after
  MASTER_ACT. Camera observation can independently confirm the visible image.

## 壁纸数据槽（固件 0.5.2+）

壁纸 App ID 为 35，图片独立存放于设备的四个槽。每张图固定为
800×480、1 bit，每行 100 字节，从最高位向最低位排列，1 为白。

| 帧类型 | 子命令 | 负载（多字节数值为小端） |
|---|---|---|
| CMD | `0x0B` | `action:u8, slot:u8, data:bytes` |
| EVENT | `0x0A` | `action:u8, slot:u8, accepted:u8, mask:u8, selected:u8, ticket:u32, crc32[4]:u32` |

- `action` 为 0 查询、1 开始写入（数据为位图 CRC32）、2 追加数据、3 提交、4 显示、5 中止。查询使用槽号 0，写入和显示使用 1–4。
- `mask` 的低四位对应槽 1–4。`selected=0` 表示尚未选中。提交校验通过后才替换该槽的有效图片。
- 显示要求壁纸 App 已启动。使用同一票据查询刷新状态，确认墨水屏完成刷新。
