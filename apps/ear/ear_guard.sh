#!/bin/bash
cd -- "$(dirname -- "${BASH_SOURCE[0]}")" || exit 1
while :; do
  python3 -u ear.py --serial /dev/ttyACM0 --lang zh --model "$PWD/models/base" >> /tmp/ear_run.log 2>&1 < /dev/null
  status=$?
  echo "$(date +%H:%M:%S) ear 退出(code=$status),2s 后重启" >> /tmp/ear_run.log
  sleep 2
done
