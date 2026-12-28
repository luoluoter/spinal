#include "sticky_board.h"
#include "sticky_apps.h"
#include "sticky_cards_abi.h"

#include <stdio.h>
#include <string.h>
#include "app_runtime.h"
#include "body_ota.h"
#include "driver/uart.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs_flash.h"

#define MONO_BYTES (STICKY_WIDTH * STICKY_HEIGHT / 8)
#define STICKY_COMMAND 0x60

static uint8_t *host_image, *stage, *queued, *drawing;
static SemaphoreHandle_t refresh_lock;
static TaskHandle_t refresh_task;
static bool refresh_pending, next_full, healthy;
static uint8_t refresh_state;
static uint32_t refresh_revision, refresh_ticket;
static bool batching, batch_invalid;
static body_stream_t stream;
static uint8_t rx[BODY_FRAME_MAX];
static body_hello_t hello;

static void refresh_loop(void *arg)
{
    (void)arg;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        xSemaphoreTake(refresh_lock, portMAX_DELAY);
        uint8_t *previous = drawing;
        drawing = queued;
        queued = previous;
        bool full = next_full;
        uint32_t revision = refresh_revision;
        refresh_pending = false;
        refresh_state = 2;
        xSemaphoreGive(refresh_lock);
        bool ok = sticky_present(drawing, full);
        xSemaphoreTake(refresh_lock, portMAX_DELAY);
        healthy |= ok;
        if (revision == refresh_revision)
            refresh_state = ok ? 3 : 5;
        xSemaphoreGive(refresh_lock);
    }
}

void sticky_submit(const uint8_t *pixels, bool full, uint32_t ticket)
{
    xSemaphoreTake(refresh_lock, portMAX_DELAY);
    memcpy(queued, pixels, MONO_BYTES);
    next_full = full || (refresh_pending && next_full);
    ++refresh_revision;
    refresh_ticket = ticket;
    refresh_pending = true;
    refresh_state = 1;
    xSemaphoreGive(refresh_lock);
    xTaskNotifyGive(refresh_task);
}

void sticky_restore_host(void) { sticky_submit(host_image, true, 0); }

static bool board_ready(void)
{
    xSemaphoreTake(refresh_lock, portMAX_DELAY);
    bool result = healthy;
    xSemaphoreGive(refresh_lock);
    return result;
}

static int draw(void *ctx, const body_canvas_t *cv)
{
    (void)ctx;
    if (sticky_app_active())
        return BODY_BLIT_BUSY;
    size_t bytes = (size_t)cv->w * cv->h * 2;
    if (cv->codec != BODY_CODEC_RAW || cv->pixlen != bytes ||
        cv->x + cv->w > STICKY_WIDTH || cv->y + cv->h > STICKY_HEIGHT) {
        batch_invalid |= batching;
        return -1;
    }
    uint8_t *dst = batching ? stage : host_image;
    for (unsigned y = 0; y < cv->h; ++y)
        for (unsigned x = 0; x < cv->w; ++x) {
            const uint8_t *p = cv->pixels + 2 * (y * cv->w + x);
            unsigned rgb = p[0] | ((unsigned)p[1] << 8);
            unsigned luminance = 3 * (rgb >> 11) + 3 * ((rgb >> 5) & 63u) + (rgb & 31u);
            unsigned tx = cv->x + x;
            uint8_t *byte = dst + (cv->y + y) * (STICKY_WIDTH / 8) + tx / 8;
            uint8_t bit = 0x80u >> (tx % 8);
            if (luminance >= 156)
                *byte |= bit;
            else
                *byte &= ~bit;
        }
    if (!batching)
        sticky_submit(host_image, false, 0);
    return 0;
}

static void ota_reply(void *ctx, const uint8_t *data, size_t length)
{
    body_session_send(ctx, BODY_FTYPE_EVENT, data, (uint16_t)length);
}

static int command(void *ctx, const body_frame_t *frame)
{
    const body_session_cfg_t *session = ctx;
    const uint8_t *p = frame->payload;
    size_t size = frame->length;
    if (p[0] == BODY_OTA_CMD && size >= 2) {
        body_ota_command(p, size, ota_reply, ctx);
    } else if (p[0] == BODY_APP_COMMAND) {
        return sticky_app_command(session, frame);
    } else if (p[0] == BODY_MSG_FRAME_B_ID && size == 5 && !sticky_app_active()) {
        memcpy(stage, host_image, MONO_BYTES);
        batching = true;
        batch_invalid = false;
    } else if (p[0] == BODY_MSG_FRAME_E_ID) {
        if (sticky_app_active())
            return BODY_BLIT_BUSY;
        if (batching) {
            batching = false;
            if (batch_invalid)
                return -1;
            uint32_t ticket = 0;
            if (size == 5)
                memcpy(&ticket, p + 1, 4);
            memcpy(host_image, stage, MONO_BYTES);
            sticky_submit(host_image, true, ticket);
        }
    } else if (p[0] == STICKY_COMMAND && size >= 2) {
        uint8_t reply[460] = {STICKY_COMMAND, p[1], 0};
        size_t n = 3;
        if (p[1] == 0 && size == 2) {
            n += sticky_status((char *)reply + 3, sizeof reply - 3);
            reply[2] = n == 3;
        } else if (p[1] == 1 && size == 6) {
            reply[2] = !sticky_tone(p[2] | (p[3] << 8), p[4] | (p[5] << 8));
        } else if ((p[1] == 2 || p[1] == 5) && size == 2) {
            uint32_t count = p[1] == 2 ? sticky_wifi_count() : sticky_ble_count();
            memcpy(reply + 3, &count, 4);
            n += 4;
            reply[2] = count == UINT32_MAX;
        } else if (p[1] == 3 && size == 2) {
            uint32_t sectors = sticky_sd_capacity();
            memcpy(reply + 3, &sectors, 4);
            n += 4;
            reply[2] = !sectors;
        } else if (p[1] == 4 && size == 2) {
            xSemaphoreTake(refresh_lock, portMAX_DELAY);
            memcpy(reply + 3, &refresh_ticket, 4);
            reply[7] = refresh_state;
            xSemaphoreGive(refresh_lock);
            n += 5;
        } else if (p[1] == 6 && size == 6) {
            uint32_t epoch;
            memcpy(&epoch, p + 2, sizeof epoch);
            reply[2] = !sticky_set_rtc(epoch);
        } else if (p[1] == 7 && size == 2) {
            uint32_t counts[4];
            if (sticky_vocabulary_counts(counts)) {
                memcpy(reply + 3, counts, sizeof counts);
                n += sizeof counts;
            } else {
                reply[2] = 1;
            }
        } else if (p[1] == 8 && size == 2) {
            uint32_t info[] = {esp_reset_reason(), (uint32_t)(esp_timer_get_time() / 1000)};
            memcpy(reply + 3, info, sizeof info);
            n += sizeof info;
        } else {
            reply[2] = 1;
        }
        return body_session_send(session, BODY_FTYPE_EVENT, reply, n);
    } else if (p[0] == 0x08 && size == 2) {
        // GPIO19/20 are shared with the native USB PHY on this board.
        if (p[1] == 1)
            return -1;
    }
    return 0;
}

static int receive(void *ctx, uint8_t *buf, size_t size, int ms)
{
    (void)ctx;
    return uart_read_bytes(UART_NUM_0, buf, size, pdMS_TO_TICKS(ms));
}

static int send_frame(void *ctx, const uint8_t *buf, size_t size)
{
    (void)ctx;
    return uart_write_bytes(UART_NUM_0, buf, size) == (int)size ? 0 : -1;
}

static int pump(void *ctx, const body_session_cfg_t *session)
{
    (void)ctx;
    static int64_t next_hello;
    static uint8_t buttons, button_sample;
    static bool down;
    static uint16_t x, y;
    int64_t now = esp_timer_get_time();
    if (now >= next_hello) {
        uint8_t msg[BODY_MSG_HELLO_LEN];
        int size = body_msg_hello_encode(msg, sizeof msg, &hello);
        if (body_session_send(session, BODY_FTYPE_EVENT, msg, size))
            return -1;
        next_hello = now + 1000000;
    }
    uint16_t nx = x, ny = y;
    uint8_t pressed;
    int points = sticky_input(&nx, &ny, &pressed);
    if (pressed == button_sample) {
        for (unsigned i = 0; i < 3; ++i)
            if ((pressed ^ buttons) & (1u << i)) {
                bool edge = (pressed & (1u << i)) != 0;
                if (sticky_app_active() && edge)
                    sticky_app_input(i == 0 ? STICKY_PREVIOUS : i == 1 ? STICKY_NEXT : STICKY_REVEAL, 0, 0);
                if (!sticky_app_active()) {
                    uint8_t msg[] = {BODY_MSG_BTN_ID, i + 1, edge};
                    if (body_session_send(session, BODY_FTYPE_EVENT, msg, sizeof msg))
                        return -1;
                }
            }
        buttons = pressed;
    }
    button_sample = pressed;
    if (points >= 0 && (down != (points > 0) || (down && (x != nx || y != ny)))) {
        if (sticky_app_active()) {
            if (!down && points > 0)
                sticky_app_input(STICKY_TOUCH, nx, ny);
        } else {
            uint8_t msg[BODY_MSG_TOUCH_LEN];
            body_touch_t touch = {.x = nx, .y = ny, .phase = points > 0 ? (down ? 1 : 0) : 2};
            int size = body_msg_touch_encode(msg, sizeof msg, &touch);
            if (body_session_send(session, BODY_FTYPE_EVENT, msg, size))
                return -1;
        }
        down = points > 0;
        x = nx;
        y = ny;
    }
    return 0;
}

void app_main(void)
{
    sticky_board_init();
    ESP_ERROR_CHECK(nvs_flash_init());
    host_image = heap_caps_malloc(MONO_BYTES, MALLOC_CAP_SPIRAM);
    stage = heap_caps_malloc(MONO_BYTES, MALLOC_CAP_SPIRAM);
    queued = heap_caps_malloc(MONO_BYTES, MALLOC_CAP_SPIRAM);
    drawing = heap_caps_malloc(MONO_BYTES, MALLOC_CAP_SPIRAM);
    refresh_lock = xSemaphoreCreateMutex();
    ESP_ERROR_CHECK(host_image && stage && queued && drawing && refresh_lock ? ESP_OK : ESP_ERR_NO_MEM);
    memset(host_image, 0xff, MONO_BYTES);
    ESP_ERROR_CHECK(xTaskCreate(refresh_loop, "sticky_refresh", 5120, NULL, 4, &refresh_task) == pdPASS
                    ? ESP_OK : ESP_ERR_NO_MEM);
    sticky_apps_init();
    body_ota_start_trial(board_ready);
    const uart_config_t serial = {
        .baud_rate = 115200, .data_bits = UART_DATA_8_BITS, .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1, .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_param_config(UART_NUM_0, &serial));
    ESP_ERROR_CHECK(uart_set_pin(UART_NUM_0, 43, 44, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    esp_log_level_set("*", ESP_LOG_NONE);
    ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0, 8192, 8192, 0, NULL, 0));
    if (!sticky_app_autostart())
        sticky_restore_host();
    memcpy(hello.devid, "sticky97", 8);
    hello.fw = 1;
    hello.w = STICKY_WIDTH;
    hello.h = STICKY_HEIGHT;
    hello.codecs = 1 << BODY_CODEC_RAW;
    body_session_cfg_t session = {
        .hello = &hello, .blit = draw, .cmd = command, .pump = pump, .poll_ms = 15,
        .recv = receive, .send = send_frame, .cmd_ctx = &session,
        .stream = &stream, .rx_buf = rx, .rx_buf_len = sizeof rx,
    };
    for (;;) {
        body_session_run(&session, NULL);
        batching = false;
        sticky_app_disconnect();
        body_ota_end_session();
        vTaskDelay(pdMS_TO_TICKS(150));
    }
}
