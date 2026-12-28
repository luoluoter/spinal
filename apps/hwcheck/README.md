# LCD147 硬件自检

## 数据来源(全部 = 设备上行事件,见 core/msg.h)

| 格 | 事件 | 固件上报节奏(诚实边界) |
|---|---|---|
| SYSTEM | HELLO | 连接握手时 |
| NERVE/LINK | 本地(连接参数+回执计数) | 推帧即活 |
| TOUCH | TOUCH(0x02) | 触摸即报 |
| MOTION | IMU(0x03) | 静息 2s 一次,**摇晃即报** |
| MIC | SOUND(0x06) | **仅 rms>2000 时报**(安静时不刷新是正常的) |
| BATTERY | BATTERY(0x05) | 每约 2 秒更新，电量按当前电压估算。显示 INVALID 时无可用百分比 |
| BUTTON | BUTTON(0x04) | 按下/松开沿 |

## 用法

```bash
python3 hwcheck.py --serial "$PORT"
python3 hwcheck.py --tcp 127.0.0.1:7790            # sim
python3 hwcheck.py --serial "$PORT" --backlight 60              # 顺手验 BACKLIGHT 命令
```

`--once` 画一帧即退;`--dump f.raw` 存 RGB565 原始帧(离线检查用)。

## LCD147 板载 ELF

`idf.py -C apps/hwcheck/board elf` 构建 `lcd_hwcheck.app.elf`。设备需要支持 HWCheck 槽（应用 ID 6）的 LCD147 固件。HWCheck 与 Spectrum、Pointer 等应用使用同一套签名和安装流程。旧固件共用一个安装槽，多应用固件按可用空间保存。

板载页实时显示系统运行时间、通信方式、会话、触摸、电压和估算电量、IMU、麦克风、按键及背光。加速度使用 mg，角速度使用 °/s。主机版的画布 RET 统计仍在上面的 Python 工具里。
