/* link_serial.c — USB 串口传输(纯传输细节,装配见 link.c)。
 * 串口语义(实弹教训,与 TCP 的差异):
 *  - 无"对端断开"信号 → rx 静默 2s 视为会话自然结束;
 *  - 新会话首次 recv 不得触发静默判据(否则画布首字节被当敲门吃掉);
 *  - 每 1s 重发 HELLO:主机任意时刻接入都能拿到握手;
 *  - 帧流独占串口,日志静默(日志抢 TX 环 → HELLO 饿死,实弹)。
 * 配网窗口:会话首块字节若非帧魔数 "bo" → 按文本行解析
 * (WIFI:/SCAN/NERVE:/SLOT:),帧会话一旦开始文本通道即关(F4 加固)。*/

#include "link.h"
#include "serial_link.h"

#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "nvs.h"

#include "board.h"
#include "msg.h"
#include "sensors.h"
#include "session.h"
#include "ui.h"
#include "wifi.h"

extern int device_pump(void *ctx, const body_session_cfg_t *cfg);

/* ---- 会话作用域的 rx 状态(accept 时重置)---- */
static bool s_textmode; /* 本会话是否文本配网模式 */
static bool s_seen_rx;
static TickType_t s_last_rx;

static int serial_send(void *io, const uint8_t *buf, size_t n);

/* A missed USB SOF can briefly clear the IDF connection flag. During an
 * active IMU subscription FIFO preserves samples through a bounded recheck.
 * No writes proceed while the host is reported absent. */
static bool serial_still_connected(void) {
    if (usb_serial_jtag_is_connected())
        return true;
    if (!sensors_imu104_active())
        return false;
    for (TickType_t left = pdMS_TO_TICKS(20); left; --left) {
        vTaskDelay(1);
        if (usb_serial_jtag_is_connected())
            return true;
    }
    return false;
}

static int serial_recv(void *io, uint8_t *buf, size_t n, int timeout_ms) {
    (void)io;
    if (!serial_still_connected())
        return -1;
    TickType_t now = xTaskGetTickCount();
    if (s_seen_rx && now - s_last_rx > pdMS_TO_TICKS(2000))
        return -1; /* 静默超限:会话自然结束(非错误) */
    int got = usb_serial_jtag_read_bytes(buf, n, pdMS_TO_TICKS(timeout_ms));
    if (got > 0) {
        if (!s_seen_rx) { /* 会话首块:帧魔数判定 → 关/开文本窗口 */
            s_seen_rx = true;
            s_textmode = !(got >= 2 && buf[0] == 'b' && buf[1] == 'o');
        }
        if (s_textmode)
            link_text_feed(buf, (int)got, io, true, serial_send);
        s_last_rx = xTaskGetTickCount();
    }
    return got;
}

static int serial_send(void *io, const uint8_t *buf, size_t n) {
    (void)io;
    size_t left = n;
    TickType_t start = xTaskGetTickCount();
    while (left > 0) {
        if (!serial_still_connected())
            return -1;
        int w = usb_serial_jtag_write_bytes(buf + (n - left), left, pdMS_TO_TICKS(1000));
        if (w <= 0)
            return -1;
        left -= (size_t)w;
        /* 总量死线 3s:host 停读/RX 侧卡死时弃会话重 accept(USB 深挂根治) */
        if (xTaskGetTickCount() - start > pdMS_TO_TICKS(3000))
            return -1;
    }
    return 0;
}

static void *serial_accept(void) {
    /* A battery-powered board can remain up while the USB host disappears. */
    if (!usb_serial_jtag_is_connected())
        return NULL;
    s_textmode = true; /* 新会话:文本窗口开放,首块字节裁决 */
    s_seen_rx = false;
    return (void *)1; /* USB 无连接语义,io 恒为同一设备 */
}

static void serial_close(void *io) {
    (void)io;
    sensors_imu104_stop();
    /* Let the driver and the host drain a failed session before sending HELLO. */
    vTaskDelay(pdMS_TO_TICKS(100));
}

/* 串口泵:device_pump 每轮必调(喂狗/触摸/传感器);每 1s 加发 HELLO 敲门 */
static int serial_pump(void *io, const body_session_cfg_t *cfg) {
    (void)io;
    if (sensors_imu104_pump(cfg) < 0)
        return -1;
    static TickType_t last;
    if (xTaskGetTickCount() - last < pdMS_TO_TICKS(1000))
        return device_pump(NULL, cfg);
    last = xTaskGetTickCount();
    uint8_t pl[BODY_MSG_HELLO_LEN];
    int n = body_msg_hello_encode(pl, sizeof pl, cfg->hello);
    if (n <= 0)
        return 0;
    return (body_session_send(cfg, BODY_FTYPE_EVENT, pl, (uint16_t)n) != 0) ? -1 : 0;
}

static const link_ops_t s_serial_ops = {
    .accept = serial_accept,
    .recv = serial_recv,
    .send = serial_send,
    .close = serial_close,
    .pump = serial_pump,
};

static void serial_task(void *arg) {
    (void)arg;
    link_serve(&s_serial_ops, "serial");
}

void serial_link_start(void) {
    const usb_serial_jtag_driver_config_t dc = {.rx_buffer_size = 8192, .tx_buffer_size = 8192};
    /* host 占口时安装必败(设备重启 vs Mac 自愈循环的竞态):重试 30s,
     * host 放手即自愈 —— 一次判死会把设备困死在"红点+冻结屏" */
    int tries = 0;
    while (usb_serial_jtag_driver_install(&dc) != ESP_OK) {
        if (++tries > 30) {
            diag_dot(0xF800); /* 红:30s 仍失败(真硬件问题) */
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
    usb_serial_jtag_vfs_use_driver();     /* console 与驱动共存 */
    esp_log_level_set("*", ESP_LOG_NONE); /* 帧流独占(实弹:日志灌满 TX 环饿死 HELLO) */
    diag_dot(0xFD20);                     /* 琥珀:等主机 */
    xTaskCreatePinnedToCore(serial_task, "body_ser", 12288, NULL, 4, NULL, 1);
}
