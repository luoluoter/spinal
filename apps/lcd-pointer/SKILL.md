---
name: lcd147-pointer
description: 在已登记的 LCD147 上启动、检查或退出板载蓝牙鼠标。
---

先用 `list_organs` 确认目标 LCD147，再检查运行时是否暴露 `lcd147_board_app`。读取 `status`，确认 `pointer` 可用。激活和释放时传入最新 `boot_id` 与 `generation`，应用名称用 `pointer`。渲染与输入均在器官端完成。

也可在共享画面长按 USR2 至少 4 秒后松开。首次使用在电脑蓝牙设置中配对 LCD147 Mouse。屏幕顶部切换触摸板和空中模式，空中模式用 SPEED 滑轨调灵敏度。右上角 EXIT 退出并把显示与触摸交还给原会话。

验收区分板载启动、电脑配对和实际光标行为。游戏握把的首件装配见 [打印说明](game-grip/README.md)。
