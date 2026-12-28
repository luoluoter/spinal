/* touch.c — AXS5106L 触摸读取 + 横屏映射。
 * 寄存器 0x01 起 14 字节报告:report[1]=点数,坐标 report[2..5]
 * (原生竖屏空间);横屏映射 (lx,ly)=(ry,rx) —— 继承 openring rot1 表。*/

#include "touch.h"

#include <stdlib.h>
#include <string.h>

#include "board.h"
#include "driver/i2c_master.h"
#include "esp_check.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

static const char *TAG = "touch";

#define MOVE_JITTER 3 /* move 事件最小位移,防抖 */

static i2c_master_dev_handle_t s_dev;
static i2c_master_bus_handle_t s_bus;

i2c_master_bus_handle_t touch_i2c_bus(void) {
    return s_bus;
}
static bool s_was_pressed;
static int s_last_x, s_last_y;
static SemaphoreHandle_t s_poll_mtx; /* 双神经 pump 并发调用 touch_poll 状态互踩防护 */

esp_err_t touch_init(void) {
    static i2c_master_bus_handle_t bus;
    const i2c_master_bus_config_t bc = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = I2C_SDA,
        .scl_io_num = I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    ESP_RETURN_ON_ERROR(i2c_new_master_bus(&bc, &bus), TAG, "bus");
    s_bus = bus;
    const i2c_device_config_t dc = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = TOUCH_ADDR,
        .scl_speed_hz = 400000,
    };
    s_poll_mtx = xSemaphoreCreateMutex();
    return i2c_master_bus_add_device(bus, &dc, &s_dev);
}

static bool read_raw(unsigned *rx, unsigned *ry) {
    uint8_t rep[14];
    uint8_t reg = 0x01;
    if (i2c_master_transmit(s_dev, &reg, 1, 20) != ESP_OK)
        return false;
    if (i2c_master_receive(s_dev, rep, sizeof rep, 20) != ESP_OK)
        return false;
    if (rep[1] < 1 || rep[1] > 2)
        return false;
    *rx = ((rep[2] & 0x0F) << 8) | rep[3];
    *ry = ((rep[4] & 0x0F) << 8) | rep[5];
    return *rx < LCD_NATIVE_W && *ry < LCD_NATIVE_H;
}

bool touch_poll(int *x, int *y, int *phase) {
    if (s_poll_mtx == NULL || xSemaphoreTake(s_poll_mtx, pdMS_TO_TICKS(50)) != pdTRUE)
        return false; /* 忙:本轮跳过(事件下轮照常) */
    unsigned rx = 0, ry = 0;
    bool pressed = read_raw(&rx, &ry);
    if (pressed) {
        int lx = (int)ry; /* 横屏映射(原生竖屏 → 逻辑横屏) */
        int ly = (int)rx;
        if (!s_was_pressed) {
            s_was_pressed = true;
            s_last_x = lx;
            s_last_y = ly;
            *x = lx;
            *y = ly;
            *phase = 0; /* down */
            xSemaphoreGive(s_poll_mtx);
            return true;
        }
        if (abs(lx - s_last_x) + abs(ly - s_last_y) >= MOVE_JITTER) {
            s_last_x = lx;
            s_last_y = ly;
            *x = lx;
            *y = ly;
            *phase = 1; /* move */
            xSemaphoreGive(s_poll_mtx);
            return true;
        }
        xSemaphoreGive(s_poll_mtx); /* 无位移:不产生事件 */
        return false;
    }
    if (s_was_pressed) {
        s_was_pressed = false;
        *x = s_last_x;
        *y = s_last_y;
        *phase = 2; /* up */
        xSemaphoreGive(s_poll_mtx);
        return true;
    }
    xSemaphoreGive(s_poll_mtx);
    return false;
}
