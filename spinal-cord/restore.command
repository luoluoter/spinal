#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
if [ ! -t 0 ]; then
  echo '请在自己的终端打开此文件，口令无需发送给 Agent。' >&2
  exit 1
fi
printf '%s\n' 'Spinal · 海马体恢复' '请选择你自己保存的加密包，口令输入时不回显。' '只还原到本机新的私有目录，保留当前机体，不连接设备。'
archive=$(/usr/bin/osascript -e 'POSIX path of (choose file with prompt "选择自己的海马体备份（.spinalvault）")')
destination="$HOME/Library/Application Support/Spinal Restored-$(date +%Y%m%d-%H%M%S)-$(/usr/bin/uuidgen | cut -c1-8)"
/bin/sh runtime/profile_vault.sh restore "$archive" "$destination" >/dev/null
printf '%s\n' '恢复校验通过。副本尚未启用，切换前请让 Agent 核对项目和设备。' "$destination"
/usr/bin/open -R "$destination"
