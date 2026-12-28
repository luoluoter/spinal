#ifndef BODY_TOUCH_H
#define BODY_TOUCH_H

#include <stdbool.h>

#include "driver/i2c_master.h"
#include "esp_err.h"

/* AXS5106L(0x63)。touch_poll 由会话 pump 每 ≤20ms 调一次,
 * 边沿检测出 down/move/up;move 抖动阈值 3px 防洪。*/
esp_err_t touch_init(void);
i2c_master_bus_handle_t touch_i2c_bus(void); /* 传感器共用总线 */

/* 有新事件返回 true,并写入 x/y/phase 三个出参(0 down/1 move/2 up,横屏坐标)。*/
bool touch_poll(int *x, int *y, int *phase);

#endif
