#include <unistd.h>
#include "driver/uart.h"
#include "esp_mac.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "body_ota.h"
#include "bsp_io_expander.h"
#include "bsp_pins.h"
#include "input.h"
#include "voice.h"
#include "watcher_app.h"
#include "watcher_display.h"
#include "app_runtime.h"
#include "vision.h"
#include "peripherals.h"
#include "network.h"
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
#include "remote_ota.h"
#endif
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
#include "home_voice.h"
#include "standby.h"
#endif
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
#include "watcher_lens.h"
#include "camera_preview.h"
#endif

#define WATCHER_UART UART_NUM_0

static body_stream_t stream;
static uint8_t rx[BODY_FRAME_MAX];
/* 本次启动以来成功上屏过 Body 画面。新固件试启动期间只有它为真才允许确认。*/
static bool canvas_drawn;

static int draw(void *ctx, const body_canvas_t *canvas)
{
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    // Standalone owns the UI. Keep the invisible USB OTA health probe working.
    if (canvas->x != 0 || canvas->y != 0 || canvas->w != 8 || canvas->h != 8)
        return BODY_BLIT_BUSY;
#endif
    int result = watcher_display_blit(ctx, canvas);
    canvas_drawn |= result == 0;
    return result;
}

static bool board_ready(void)
{
    return canvas_drawn;
}

static void send_ota_reply(void *ctx, const uint8_t *data, size_t length)
{
    body_session_send(ctx, BODY_FTYPE_EVENT, data, (uint16_t)length);
}

static int recv_uart(void *ctx, uint8_t *buffer, size_t count, int timeout_ms)
{
    if (watcher_network_pending())
        return -1;
    return uart_read_bytes(WATCHER_UART, buffer, count, pdMS_TO_TICKS(timeout_ms));
}

static int send_uart(void *ctx, const uint8_t *buffer, size_t count)
{
    return uart_write_bytes(WATCHER_UART, buffer, count) == (int)count ? 0 : -1;
}

static int pump(void *ctx, const body_session_cfg_t *session)
{
    if (session->io_fd >= 0 && !watcher_network_online())
        return -1;
    static TickType_t last_hello;
    TickType_t now = xTaskGetTickCount();
    if (now - last_hello >= pdMS_TO_TICKS(1000)) {
        last_hello = now;
        uint8_t payload[BODY_MSG_HELLO_LEN];
        int length = body_msg_hello_encode(payload, sizeof payload, session->hello);
        if (body_session_send(session, BODY_FTYPE_EVENT, payload, length))
            return -1;
    }
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
    watcher_lens_pump();
#endif
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    watcher_home_voice_pump();
#endif
    if (watcher_input_poll(session))
        return -1;
    if (watcher_voice_pump(session))
        return -1;
    if (watcher_vision_pump(session))
        return -1;
    if (watcher_app_pump(session))
        return -1;
    int result = watcher_peripheral_pump(session);
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    if (!result)
        watcher_standby_pump();
#endif
    return result;
}

static int command(void *ctx, const body_frame_t *frame)
{
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    if (frame->length == 1 && frame->payload[0] == 0x49) {
        uint8_t status[4] = {0x49};
        watcher_home_voice_status(status + 1);
        return body_session_send(ctx, BODY_FTYPE_EVENT, status, sizeof status);
    }
#endif
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
    if (frame->length == 1 && frame->payload[0] == 0x48) {
        uint8_t pair[20] = {0x48};
        camera_preview_pair_status(pair + 1);
        return body_session_send(ctx, BODY_FTYPE_EVENT, pair, sizeof pair);
    }
    if ((frame->length == 1 || frame->length == 2) && frame->payload[0] == 0x47) {
        if (frame->length == 2 && frame->payload[1] <= 100) {
            watcher_lens_request_light(frame->payload[1]);
            watcher_lens_pump();
        }
        uint8_t light[] = {0x47, watcher_lens_light_state()};
        return body_session_send(ctx, BODY_FTYPE_EVENT, light, sizeof light);
    }
    if (frame->length == 1 && frame->payload[0] == 0x46) {
        uint8_t status[22] = {0x46};
        watcher_lens_status(status + 1);
        return body_session_send(ctx, BODY_FTYPE_EVENT, status, sizeof status);
    }
#endif
    if (frame->length >= 2 && frame->payload[0] == BODY_OTA_CMD) {
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
        if (!watcher_remote_ota_usb_enter())
            return 0;
#endif
        body_ota_command(frame->payload, frame->length, send_ota_reply, ctx);
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
        watcher_remote_ota_usb_leave();
#endif
        return 0;
    }
    if ((frame->length == 3 && (frame->payload[0] == 0x37 || frame->payload[0] == 0x3a)) ||
        (frame->length == 5 && frame->payload[0] == 0x3c && frame->payload[3] <= 3)) {
        const uint8_t *data = frame->payload;
        uint16_t sequence = data[1] | (data[2] << 8);
        uint8_t action = data[0] == 0x3c ? data[3] : 0;
        uint8_t model = data[0] == 0x3c ? data[4] : 0;
        if (watcher_vision_request(sequence, data[0], action, model))
            return 0;
        uint8_t error[] = {data[0], data[1], data[2], 3, 1, 0, 0, 3, 1};
        if (data[0] == 0x37)
            error[3] = error[4] = 0;
        return body_session_send(ctx, BODY_FTYPE_EVENT, error, data[0] == 0x37 ? 9 : 5);
    }
    if (frame->length >= 4 && frame->payload[0] == 0x39)
        return watcher_peripheral_command(ctx, frame);
    if (frame->length && frame->payload[0] == BODY_APP_COMMAND) {
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
        if (frame->length >= 15 && frame->payload[1] == BODY_APP_ACTIVATE) {
            watcher_lens_request_light(0);
            watcher_lens_pump();
        }
#endif
        return watcher_app_command(ctx, frame);
    }
    return watcher_voice_command(ctx, frame);
}

void app_main(void)
{
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    watcher_standby_boot();
#endif
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    watcher_remote_ota_boot();
#endif
    const uart_config_t config = {
        .baud_rate = 2000000, .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE, .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE, .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_param_config(WATCHER_UART, &config));
    ESP_ERROR_CHECK(uart_set_pin(WATCHER_UART, 43, 44, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    ESP_ERROR_CHECK(uart_driver_install(WATCHER_UART, 8192, 8192, 0, NULL, 0));

    ESP_ERROR_CHECK(bsp_io_expander_init());
    ESP_ERROR_CHECK(bsp_io_expander_set_level(BSP_EXP_PIN_PWR_SYSTEM, 1));
    ESP_ERROR_CHECK(bsp_io_expander_set_direction(BSP_EXP_PIN_PWR_SYSTEM, 1));

#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    // A software reboot can leave the shared LCD/touch panel powered.
    ESP_ERROR_CHECK(bsp_io_expander_set_direction(BSP_EXP_PIN_PWR_LCD, 1));
    ESP_ERROR_CHECK(bsp_io_expander_set_level(BSP_EXP_PIN_PWR_LCD, 0));
    vTaskDelay(pdMS_TO_TICKS(100));
#endif
    ESP_ERROR_CHECK(watcher_display_init());
    ESP_ERROR_CHECK(watcher_input_init());
    body_ota_start_trial(board_ready);

    body_hello_t hello = {.fw = watcher_voice_init(), .w = WATCHER_DISPLAY_W, .h = WATCHER_DISPLAY_H, .codecs = 1 | (1 << BODY_CODEC_ZLIB565)};
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
    ESP_ERROR_CHECK(nvs_flash_init());
    watcher_lens_start();
#else
    if (watcher_vision_init())
        hello.fw |= 0x2900;
#endif
    if (watcher_peripherals_start())
        hello.fw |= 0x8600;
#if defined(CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE)
    watcher_home_voice_start();
#elif !defined(CONFIG_BODY_WATCHER_LENS_ENABLE)
    if (watcher_network_start())
        hello.fw |= 0x1000;
#endif
    if (watcher_app_init())
        hello.fw |= 0x10000;
    ESP_ERROR_CHECK(esp_read_mac(hello.devid, ESP_MAC_WIFI_STA));
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    watcher_remote_ota_start();
#endif
    body_session_cfg_t session = {
        .hello = &hello, .blit = draw, .pump = pump, .poll_ms = 15,
        .cmd = command, .cmd_ctx = (void *)&session,
        .recv = recv_uart, .send = send_uart, .stream = &stream, .rx_buf = rx,
        .rx_buf_len = sizeof rx,
    };
    for (;;) {
        int fd = watcher_network_take();
        session.io_fd = fd;
        session.recv = fd < 0 ? recv_uart : NULL;
        session.send = fd < 0 ? send_uart : NULL;
        body_session_run(&session, NULL);
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
        if (watcher_remote_ota_usb_enter()) {
            body_ota_end_session();
            watcher_remote_ota_usb_leave();
        }
#else
        body_ota_end_session();
#endif
        watcher_voice_disconnect();
        watcher_input_disconnect();
        watcher_app_disconnect();
        if (fd >= 0) {
            close(fd);
            watcher_network_closed();
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}
