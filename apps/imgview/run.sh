#!/bin/bash
# imgview 看护:进程退出即重连(设备拔插/挂死恢复后自动接上)
IMG="${1:-${SPINAL_IMGVIEW_IMAGE:-}}"
PORT="${2:-${SPINAL_IMGVIEW_SERIAL:-}}"
if [[ ! -f "$IMG" || -z "$PORT" ]]; then
  echo "Usage: $0 IMAGE SERIAL_PORT (or set SPINAL_IMGVIEW_IMAGE and SPINAL_IMGVIEW_SERIAL)" >&2
  exit 2
fi
cd "$(dirname "$0")"
while true; do
  python3 -B imgview.py "$IMG" --serial "$PORT" >> /tmp/imgview.log 2>&1
  echo "[watchdog] imgview exited ($(date +%H:%M:%S)), retry in 3s" >> /tmp/imgview.log
  sleep 3
done
