#ifndef BODY_SIM_SERVE_H
#define BODY_SIM_SERVE_H

/* M2 会话模式:监听→单 agent→HELLO→CANVAS 收流上屏+逐帧回执→stdin 注入
 * TOUCH→会话结束 dump BMP。设备语义的 sim 实现。*/
int serve_mode(int port, const char *dump);

#endif
