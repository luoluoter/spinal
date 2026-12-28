# reTerminal Sticky · 脊髓底座

目标为 Seeed reTerminal Sticky，ESP32-S3、32 MiB Flash、8 MiB PSRAM，800×480 单色墨水屏。复用 Seeed BSP 和 SSD1677/SSD2677 自动识别。板型 `sticky`，USB HELLO 模型 `sticky97`。

| 部件 | 软件入口 |
| --- | --- |
| 墨水屏 | 主机 RGB565 画布转单色，异步刷屏。板载 ELF 持有屏幕期间，主机画布返回忙 |
| GT911、三键 | 空闲时上报标准触摸及按键事件，ELF 激活时交给应用 |
| SHT40、LSM6DS3TR-C、BQ27220 | 温湿度、六轴原始值、电量及电压，逐项上报读取是否有效 |
| PCF8563 | 读取时间并报告时钟有效性，支持写入 UTC |
| 电池、充电、供电 | 电源维持与充电引脚初始化，状态上报供电和充电原始引脚 |
| microSD | 卡检测和容量读取 |
| 蜂鸣器 | 频率和时长受限的单次发声 |
| Wi-Fi、BLE | 分别支持本机被动扫描。当前脊髓通信使用 USB 转 UART0（115200 baud） |
| PDM 麦克风 | 已集成采样驱动。参考引脚与 ESP32-S3 原生 USB PHY 共用 GPIO19/20。录音尚待验证，当前固件拒绝启用采样 |

## 构建与首次接入

```sh
idf.py -C port/reterminal_sticky \
  -D BODY_OTA_PUBLIC_KEY_FILE=/absolute/path/ota-public.der \
  -D BODY_APP_RELEASE_PUBLIC_KEY_FILE=/absolute/path/app-public.der build
```

签名公钥为 P-256 DER。首次接入先识别 USB 端点、备份原机 Flash 并核对分区表、芯片与工厂恢复路径。随源代码提供的分区布局用于全新初始化，未经核对禁止用它覆盖工厂机。后续共用签名 OTA 和回滚机制，维护入口为 `python port/esp32/ota_transport.py --board sticky <USB 串口>`。此版尚未在 Sticky 真机验证 USB 枚举、驱动或 OTA。

USB 发现后用 MCP `list_organs` 取得 `sticky-…`，扫描应能取得带挑战值的 ACK。MCP `sticky_status` 读取硬件状态，`sticky_peripheral` 可扫描无线信号、查 SD 和刷屏状态、控制蜂鸣器或校时，`board_app_report` 读取板载应用。装载、启动和停止沿用 `board_app`，发行包可经 `app_library_import`、`app_library_check`、`app_library_install` 部署。已安装的单词卡在开机时默认启动。验收时分别记录脊髓扫描 ACK、设备安装 ACK、实际墨水屏显示、触摸和按键、停止后交还画布。刷屏完成以端侧状态和面板观察确认。

## 板级诊断

沿用 [共用协议](../../core/PROTOCOL.md)。Sticky 专属命令和事件前缀为 `0x60`，第二字节为操作，事件的第三字节为结果（0 成功），其余为数据。通过 SDK `Body.sticky_command()` 调用。

| 操作 | 参数和响应 |
| --- | --- |
| 0 | JSON 状态，包含有效位、屏幕型号、RTC、SD 卡及传感器 |
| 1 | 小端 `uint16` 频率（Hz）和时长（ms） |
| 2 | 小端 `uint32` Wi-Fi 扫描 AP 数 |
| 3 | 小端 `uint32` SD 逻辑块数 |
| 4 | 小端 `uint32` 当前排队编号，接 `uint8` 状态（0 未提交、1 排队、2 刷屏、3 完成、5 失败） |
| 5 | 小端 `uint32` BLE 去重广播报告数 |
| 6 | 小端 `uint32` UTC Unix 秒，写入 RTC |
| 7 | 四个小端 `uint32`，依次为小学、初中、四级、六级的机身词库词条数 |
| 8 | 两个小端 `uint32`，依次为 ESP-IDF 复位原因和运行毫秒数 |

[Seeed 硬件资料](https://www.seeedstudio.com/sticky/docs/en/device-guide/hardware-overview/) · [官方参考实现](https://github.com/Seeed-Projects/OSHW-reTerminal-Sticky) · [单词卡](../../apps/sticky-wordcards/README.md)
