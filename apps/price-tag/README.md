# EE05 电子价签

在已接入 Body MCP 的 AI harness 中加载 [电子价签 Skill](../../skills/price-tag/SKILL.md)，然后说「把冰美式改成 15.90 元」。需要一台已登记并可调用的 EE05。

本地可先预览画面。渲染器需要 Python 和 Pillow。

```sh
python3 apps/price-tag/render.py 冰美式 15.90 /tmp/body-price-tag.png
```

Agent 将 PNG 交给已有的 `ee05_display`。刷新状态与票据由设备链路回传，应用可随时结束，无需常驻进程。

用户对 Agent 说「把冰美式改成 ¥15.90」，Agent 找到已登记的屏幕，生成价签，再用 `ee05_display` 刷新。安装和接入阶段准备好设备与网关，日常改价沿当前已验证的链路执行。

本页保存电子价签的真机技术报告，目前已验收 EE05 的三路切换、整张刷新和回退。

## 2026-11-30 · USB 保持连接

**结果**。BLE、Wi-Fi、USB 串口均可从 MCP 切换并刷新整张价签。三轮共 12 次切换、9 次刷新全部成功。串口中继不可达时，61.4 秒后自动回到 Wi-Fi，随后用 Wi-Fi 再刷一次，设备确认完成。

### 实测拓扑

```mermaid
flowchart LR
    A["用户的 Agent"] -->|MCP| S["脊髓"]
    S -->|HTTPS| P["中继主机 · 神经节"]
    P -->|Wi-Fi · TCP| E["EE05 · 同一块墨水屏"]
    P -->|BLE · 加密 GATT| E
    P -->|SSH · 串口转发| G["USB 接入主机"]
    G -->|USB 串口| E
```

每次仅启用一条设备链路。`ee05_switch_link` 触发试切重启，网关核对同一块板的硬件 ID 后确认。设备在试切启动后的 50 秒内等不到确认就重启回原链路，MCP 实测的回退时间包含重启和网关重连。

### 性能基线

脊髓版本 `818bef7`，EE05 固件 v4，USB 始终连接 USB 接入主机。每轮依次切换 Wi-Fi → BLE → Wi-Fi → USB → Wi-Fi，在前三次切换后通过 `ee05_display` 下发同一张 800×480 的 ¥15.90 价签。每次验收核对目标链路、新刷新票据与 `refresh=complete`，首轮各有一次 XIAO Cam 回拍。

| 链路 | 切入中位数 | 画布下发中位数 | MCP 请求到整张刷新完成的中位数（范围） |
|---|---:|---:|---:|
| BLE | 9.0 秒 | 17.6 秒 | 30.6 秒（24.4–36.8 秒） |
| Wi-Fi | 从 BLE 10.1 秒，从 USB 7.3 秒 | 3.7 秒 | 10.1 秒（9.9–10.3 秒） |
| USB 串口 | 3.6 秒 | 3.8 秒 | 10.1 秒（10.09–10.11 秒） |

画布下发从开始传输计到设备收图回执，整张刷新从调用 MCP 计到设备确认完成。每路刷新样本数为 3，Wi-Fi 从 BLE 和从 USB 切入各计 3 次。

[逐次记录 CSV](evidence/2026-11-30-usb-connected/measurements.csv) · [原始测试价签](evidence/2026-11-30-usb-connected/price-reference.png)

### 电池供电验收 · 待测

拔线前确认 EE05 在 Wi-Fi。换电池后在 USB 断开的情况下验证冷启动、Wi-Fi 重连和一次整张价签刷新，记录用时、刷新票据与回拍结果。
