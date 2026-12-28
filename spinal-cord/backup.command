#!/bin/sh
set -eu
cd "$(dirname "$0")"
printf '%s\n' 'Spinal · 海马体加密备份' '请设置并妥善保存备份口令，建议至少 12 个字符。输入时不回显。' '完成后会自动校验，原机体和设备配置不变。'
exec /bin/sh runtime/profile_vault.sh local --show
