#!/bin/sh
# The caller keeps a terminal open for getpass. Never send passwords over MCP.
set -eu
umask 077
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
unset PYTHONPATH PYTHONHOME
if [ ! -t 0 ]; then
  echo '请在自己的终端打开此文件，口令无需发送给 Agent。' >&2
  exit 1
fi
# Prefer the checkout or a prepared Spinal installation, even when offline.
for py in ../.mcp-venv/bin/python ../../.venv/bin/python "$HOME"/.local/share/spinal/runtimes/py312-*/bin/python python3; do
  if [ "$py" != python3 ] && [ ! -x "$py" ]; then continue; fi
  if "$py" -B -c 'from cryptography.hazmat.primitives.ciphers.aead import AESGCM' 2>/dev/null; then
    exec "$py" -B profile_vault.py "$@"
  fi
done
if command -v uv >/dev/null 2>&1; then
  exec uv run --no-project --python 3.12 --with 'cryptography>=43' python -B profile_vault.py "$@"
fi
echo '缺少加密组件。请让 Agent 安装 Spinal 服务依赖，再重新打开。' >&2
exit 1
