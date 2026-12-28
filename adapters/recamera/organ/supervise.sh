#!/bin/sh
set -eu
base=/userdata/spinal-organ
child=
trap 'if [ -n "$child" ]; then kill "$child" 2>/dev/null || :; wait "$child" || :; fi; exit 0' TERM INT
while :; do
    "$base/recamera-organ" "$base/config.json" &
    child=$!
    wait "$child" || :
    child=
    sleep 2
done
