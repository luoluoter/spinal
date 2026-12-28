# LCD147 七彩声谱

应用订阅 LCD147 所有者的 16 kHz PCM 音频流，在主机计算 21 段频谱，然后用同一个脊髓的显示接口上屏。界面有七色频段、平滑回落和峰值线。音频只在内存里短暂保留。

在仓库根目录使用已安装 NumPy 和 Pillow 的 Python 运行。

```sh
spinal-cord/.mcp-venv/bin/python apps/spectrum/run.py ORGAN_ID --seconds 5
```

如果远端脊髓持有 LCD147，使用该服务的 SSH 本地转发，通过 `--spinal http://127.0.0.1:本地端口` 指定入口。省略 `--seconds` 持续运行，Ctrl+C 退出。默认最多每秒提交 15 帧，实际刷新速度取决于设备回执。遇到显示繁忙会短暂重试，持续占用时退出。

## 板载声谱

声谱是独立 ELF，和无线鼠标、触摸扳机共用一个板载安装槽。安装后由 LCD147 本地采音和上屏。从发布目录安装，发布号须高于槽中原包。

```sh
python3 apps/lcd-pointer/board/install-slot.py LCD147_IP:7788 spectrum \
  build/lcd147-hid-slot/lcd_spectrum.app.elf --key /path/to/private.pem --release 3 --activate
```

已安装时，可由配套脊髓启停。

```sh
spinal-cord/.mcp-venv/bin/python apps/spectrum/run.py ORGAN_ID --board status
spinal-cord/.mcp-venv/bin/python apps/spectrum/run.py ORGAN_ID --board activate
spinal-cord/.mcp-venv/bin/python apps/spectrum/run.py ORGAN_ID --board release
```

童锁默认关闭，主机可直接切换已安装的应用。要锁住当前应用，同时按住 USR1 和 USR2 五秒，
看到 LOCK CURRENT APP 后松开两键，再按任意一个实体键确认。解锁重复同样的操作。
锁定期间，主机切换和本机 USR2 单键长按都保持当前应用。USB 恢复仍优先。
锁定状态在断线后保留，设备重启回到共享模式且童锁关闭。

单独按住 USR2 至少 2.2 秒并松开，可在共享画面和当前槽中应用之间切换。槽为空时保持共享画面。
声谱签名 ELF 由设备验签，可通过 Wi-Fi 安装。[LCD147 板载 App 协议](../../port/xiao_s3_lcd147/PROTOCOL.md#lcd147-板载应用协议-v1)说明手动安装与实体按键授权的适用范围。
