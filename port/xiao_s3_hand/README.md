# SO-ARM 原型固件

当前程序扫描舵机并读取状态；脊髓尚无此板的 MCP 驱动。引脚与标定须按实际硬件核对。构建使用 `idf.py -C port/xiao_s3_hand build`。

## 驱动约束

1. **上力矩前,先把 GOAL 写成当前位**——否则残留的旧目标会让臂瞬间跳变("stale goal register causing a jump")
2. **不要用 `SyncWritePosEx`**——它每条命令都重写速度/加速度,曾把臂限到 speed 100 / acc 10。**只写 2 字节 GOAL_POSITION**
3. 上力矩前设 ACC=254、GOAL_SPEED=0(对齐 LeRobot 的 `configure_motors()`)
4. **写命令前先做软限位检查**(超出该关节 range 直接拒绝)
5. 读超时设短(4ms)——没上电/缺失的舵机不能饿死主循环
6. **PRESENT_POSITION 已含中位偏移,换算时别再加一次**
7. 启动自检:`Ping mask == 0x3f`(6 个全应答)+ `calibration match`(型号 777 / 偏移 / 限位与标定文件一致)
8. 重_ID 风险:"If duplicate IDs exist (for example, two servos both answering as ID 4), rewriting ID 4 changes both"(改 ID 必须一次只接一个舵机)
