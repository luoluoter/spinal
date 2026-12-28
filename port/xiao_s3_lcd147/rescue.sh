#!/bin/bash
# rescue_lcd147.sh — lcd147 玻璃救砖:黑屏/无图/连不上时的第一动作
# 用 esptool 硬复位把 USB-JTAG 卡在 download/boot loop 的设备拉回固件。
# 大多数"黑屏要拔插"的场景,跑这个脚本就能免拔插恢复。
# 用法: bash port/xiao_s3_lcd147/rescue.sh
PORT=${1:-$(ls /dev/tty.usbmodem* 2>/dev/null | head -1)}
if [ -z "$PORT" ]; then echo "无 usbmodem 设备 — 检查 USB 线"; exit 1; fi
echo "rescue: $PORT 硬复位..."
python3 -m esptool --chip esp32s3 -p "$PORT" --after hard_reset flash_id > /dev/null 2>&1
sleep 2
echo "抓固件日志确认..."
python3 - "$PORT" << 'PY'
import serial, sys, time
s = serial.Serial(sys.argv[1], 115200, timeout=0.2)
s.dtr = False; s.rts = False
buf = b""
t0 = time.time()
while time.time() - t0 < 6:
    buf += s.read(4096)
s.close()
txt = buf.decode("utf-8", "replace")
if "panel up" in txt:
    print("OK: panel up — 固件已起,玻璃应亮(暗底+中心灰点)")
elif "waiting for download" in txt or txt.count("ESP-ROM") > 3:
    print("DEAD: 仍在 download/boot loop — flash 固件没了,需重烧:")
    echo_hint = "bash -c 'source ~/esp/esp-idf-v5.5.3/export.sh && idf.py -p %s flash'" % sys.argv[1]
    print("  " + echo_hint)
else:
    print("UNKNOWN: 未见 panel up — 全文前 600B:")
    print(txt[:600])
PY
