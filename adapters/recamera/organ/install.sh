#!/bin/sh
set -eu
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] && [ "$(uname -m)" = riscv64 ] || {
    echo "Requires root on SG2002 reCamera OS (riscv64)" >&2
    exit 1
}
test -d /userdata && test -w /userdata && test -w /etc/init.d
command -v nohup >/dev/null
command -v python3 >/dev/null
base=/userdata/spinal-organ
service=/etc/init.d/S92spinal-organ
test ! -e "$base" && test ! -e "$service" || {
    echo "Existing installation found. Back it up before replacement." >&2
    exit 1
}
for f in recamera-organ av_worker.py config.json server.crt server.key; do test -r "$f"; done
umask 077
mkdir "$base"
cp recamera-organ av_worker.py supervise.sh config.json server.crt server.key "$base/"
chmod 700 "$base/recamera-organ" "$base/supervise.sh"
chmod 600 "$base/config.json" "$base/server.key"
cp S92spinal-organ "$service"
chmod 755 "$service"
"$service" start
