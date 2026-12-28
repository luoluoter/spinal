# LCD147 五子棋

13×13 触屏对弈。通过 SDK 发送棋盘与局部落子更新，算法对手在宿主运行。

```sh
python3 apps/gomoku/gomoku.py --serial "$PORT" play
python3 apps/gomoku/gomoku.py "$HOST" selftest
```

selftest 由双方自动落子，用于验证渲染与设备回执；触摸输入需实际落子验证。
