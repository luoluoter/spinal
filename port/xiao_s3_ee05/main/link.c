/* link.c — 通道装配:一份 cfg(hello/blit/pump/cmd),serial/wifi 共用。
 * 会话循环:accept → session_run(收→校验→blit;泵→上行)→ close → 再来。
 * 中转站主干见 main.c;本文件是"一个循环"的实现细节。*/

#include "link.h"

#include <string.h>
#include <stdatomic.h>

#include "esp_app_desc.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_task_wdt.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"

#include "board.h"
#include "body_cloud_ota.h"
#include "body_ota.h"
#include "msg.h"
#include "nerve.h"
#include "sensors.h"
#include "panel.h"
#include "session.h"
#include "wifi.h"
#include "phone_setup.h"
#include "app_runtime.h"
#include "ee05_apps.h"

extern int device_blit(void *ctx, const body_canvas_t *cv);
extern int device_pump(void *ctx, const body_session_cfg_t *cfg);
extern bool device_batch_begin(void);
extern bool device_batch_end(uint32_t ticket, bool fast);
extern void device_batch_reset(void);
extern const char *g_nerve;
static atomic_bool status_observed;

bool link_status_observed(void) { return atomic_load(&status_observed); }

typedef struct {
    const body_session_cfg_t *session;
    bool usb;
    bool maintenance;
} link_command_context_t;

static void send_ota_reply(void *ctx, const uint8_t *payload, size_t length) {
    body_session_send(ctx, BODY_FTYPE_EVENT, payload, length);
}

enum { EE05_USB_CLOUD_UPDATE = 0x3c };

static int usb_cloud_update(const body_session_cfg_t *cfg, const body_frame_t *frame) {
    const uint8_t *request = frame->payload;
    if (frame->length < 6 || request[1] > 2)
        return 0;
    uint8_t operation = request[1];
    bool accepted = false;
    if (operation < 2 && frame->length == 6)
        accepted = operation == 0 || body_cloud_ota_check();
    if (operation == 2 && frame->length == 38) {
        char version[33] = {0};
        memcpy(version, request + 6, 32);
        accepted = body_cloud_ota_apply_version(version);
    }
    body_cloud_ota_snapshot_t status;
    body_cloud_ota_snapshot(&status);
    uint8_t reply[88] = {EE05_USB_CLOUD_UPDATE, operation, accepted, status.state, status.percent};
    memcpy(reply + 5, request + 2, 4);
    esp_efuse_mac_get_default(reply + 9);
    memcpy(reply + 15, status.version, 32);
    memcpy(reply + 47, esp_app_get_description()->version, 32);
    reply[79] = status.transfer;
    for (unsigned i = 0; i < 4; i++) {
        reply[80 + i] = status.received >> (8 * i);
        reply[84 + i] = status.total >> (8 * i);
    }
    return body_session_send(cfg, BODY_FTYPE_EVENT, reply, sizeof reply);
}

static int link_cmd(void *ctx, const body_frame_t *f) {
    const link_command_context_t *command = ctx;
    const body_session_cfg_t *cfg = command->session;
    if (phone_setup_active()) {
        if (f->length >= 2 && f->payload[0] == 0x2D) {
            uint8_t reply[13];
            size_t length = phone_setup_command(f->payload, f->length, reply);
            if (length)
                body_session_send(cfg, BODY_FTYPE_EVENT, reply, length);
        }
        return 0;
    }
    if (!f->length)
        return 0;
    if (f->payload[0] == EE05_USB_CLOUD_UPDATE)
        return command->maintenance ? usb_cloud_update(cfg, f) : 0;
    if (command->maintenance && f->payload[0] != BODY_APP_COMMAND &&
        f->payload[0] != BODY_MSG_EE05_QUERY_ID)
        return BODY_BLIT_BUSY;
    if (f->length >= 2 && f->payload[0] == BODY_OTA_CMD) {
        if (body_cloud_ota_session_enter()) {
            body_ota_command(f->payload, f->length, send_ota_reply, (void *)cfg);
            body_cloud_ota_session_leave();
        }
        return 0;
    }
    if (f->payload[0] == 0x0B)
        return ee05_wallpaper_command(cfg, f);
    if (f->payload[0] == 0x0C)
        return ee05_reader_command(cfg, f);
    if (f->payload[0] == BODY_APP_COMMAND)
        return ee05_app_command(cfg, f, command->usb);
    if (f->length >= 2 && f->payload[0] == BODY_MSG_BACKLIGHT_ID)
        sensors_set_backlight(f->payload[1]);
    else if (f->payload[0] == BODY_MSG_FRAME_B_ID && f->length >= 5)
        return device_batch_begin() ? 0 : BODY_BLIT_BUSY;
    else if (f->payload[0] == BODY_MSG_FRAME_E_ID && f->length == 1)
        return device_batch_end(0, false) ? 0 : BODY_BLIT_BUSY;
    else if (f->payload[0] == BODY_MSG_FRAME_E_ID && (f->length == 5 || f->length == 6)) {
        const uint8_t *p = f->payload + 1;
        uint32_t ticket = p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
                          ((uint32_t)p[3] << 24);
        if (ticket) {
            bool fast = f->length == 6 && p[4] == 1;
            return device_batch_end(ticket, fast) ? 0 : BODY_BLIT_BUSY;
        }
    } else if (f->payload[0] == BODY_MSG_EE05_LINK_ID && f->length == 7) {
        const uint8_t *p = f->payload;
        uint32_t token = p[3] | ((uint32_t)p[4] << 8) | ((uint32_t)p[5] << 16) |
                         ((uint32_t)p[6] << 24);
        bool accepted = nerve_action(p[1], p[2], token, g_nerve);
        uint8_t reply[8] = {BODY_MSG_EE05_LINK_RET_ID, p[1], p[2], p[3], p[4], p[5], p[6], accepted};
        int result = body_session_send(cfg, BODY_FTYPE_EVENT, reply, sizeof reply);
        // Give the old transport time to send the acknowledgement before rebooting.
        if (p[1] == 1 && accepted) {
            vTaskDelay(pdMS_TO_TICKS(300));
            esp_restart();
        }
        return result;
    } else if (f->payload[0] == BODY_MSG_EE05_QUERY_ID && f->length == 1) {
        if (!command->maintenance)
            sensors_timestamp_buttons(true);
        uint32_t ticket;
        panel_refresh_t state = panel_status(&ticket);
        uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
        uint16_t mv = sensors_battery_mv();
        uint8_t nerve = strcmp(g_nerve, "wifi") == 0 ? 1 : strcmp(g_nerve, "ap") == 0 ? 2 :
                        strcmp(g_nerve, "ble") == 0 ? 3 : 0;
        uint8_t reply[21] = {BODY_MSG_EE05_STATUS_ID, ticket, ticket >> 8, ticket >> 16,
                             ticket >> 24, state, nerve, mv, mv >> 8, sensors_batt_pct(),
                             sensors_buttons(), now, now >> 8, now >> 16, now >> 24};
        esp_efuse_mac_get_default(reply + 15);
        int result = body_session_send(cfg, BODY_FTYPE_EVENT, reply, sizeof reply);
        if (result == 0 && !command->maintenance)
            atomic_store(&status_observed, true);
        return result;
    }
    return 0;
}

static int text_pos;

/* ---- 文本配网行(serial/wifi 双链共用;单路激活,static 状态不互踩)----
 * SCAN / WIFI:<ssid>:<pass>(存 NVS 即重启) / NERVE:<通道>(切换即重启) /
 * SLOT:<槽>(切槽即重启)。任意神经上都能配网+切换 = 随时换神经不死机。*/
void link_text_feed(const uint8_t *buf, int len) {
    if (phone_setup_active())
        return;
    static char line[160];
    for (int i = 0; i < len; i++) {
        if (buf[i] == '\n' || text_pos >= (int)sizeof(line) - 1) {
            line[text_pos] = 0;
            if (strncmp(line, "SCAN", 4) == 0) {
                wifi_scan_dump();
            } else if (strncmp(line, "NERVE:", 6) == 0) {
                /* 单路激活切换(spec §4):写 NVS + 重启加载新通道
                 * serial|wifi|ap = 配网层三范式(线配网/设备加入/设备自持) */
                if (strcmp(line + 6, "serial") == 0 || strcmp(line + 6, "wifi") == 0 ||
                    strcmp(line + 6, "ap") == 0 || strcmp(line + 6, "ble") == 0) {
                    nvs_handle_t h;
                    if (nvs_open("body", NVS_READWRITE, &h) == ESP_OK) {
                        nvs_set_str(h, "active_nerve", line + 6);
                        nvs_commit(h);
                        nvs_close(h);
                        printf("[nerve] -> %s, restarting\n", line + 6);
                        vTaskDelay(pdMS_TO_TICKS(100));
                        esp_restart();
                    }
                }
            } else if (strncmp(line, "SLOT:", 5) == 0 &&
                       (strcmp(g_nerve, "serial") == 0 || !body_ota_key_is_configured()) &&
                       body_cloud_ota_session_enter()) {
                /* A/B 切槽:ota_0|ota_1|factory,写 boot 槽 + 重启 */
                const char *lbl = line + 5;
                const esp_partition_t *p = esp_partition_find_first(ESP_PARTITION_TYPE_APP,
                                                                    ESP_PARTITION_SUBTYPE_ANY, lbl);
                if (p && esp_ota_set_boot_partition(p) == ESP_OK) {
                    printf("[slot] -> %s, restarting\n", lbl);
                    vTaskDelay(pdMS_TO_TICKS(100));
                    esp_restart();
                }
                body_cloud_ota_session_leave();
            } else if (strncmp(line, "WIFI:", 5) == 0) {
                char *colon = strchr(line + 5, ':');
                if (colon) {
                    *colon = 0;
                    wifi_provision(line + 5, colon + 1);
                }
            }
            text_pos = 0;
        } else {
            line[text_pos++] = (char)buf[i];
        }
    }
}

void link_serve(const link_ops_t *ops, const char *tag) {
    const bool maintenance = ops->usb && strcmp(g_nerve, "wifi") == 0;
    static body_hello_t hello = {.fw = 6, .w = LOGICAL_W, .h = LOGICAL_H, .codecs = 0x03};
    static body_stream_t streams[2];
    static uint8_t buffers[2][8192];
    unsigned channel = ops->usb ? 1 : 0;
    body_hello_t session_hello = hello;
    memcpy(session_hello.devid, "xiaoee05", 8);

    for (;;) {
        void *io = ops->accept();
        if (io == NULL) {
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
        if (!maintenance) {
            text_pos = 0;
            atomic_store(&status_observed, false);
        }
        link_command_context_t command = {.usb = ops->usb, .maintenance = maintenance};
        const body_session_cfg_t cfg = {
            .hello = &session_hello,
            .descriptor_json = "{\"schema\":1,\"board\":\"xiaoee05\",\"name\":\"EE05\",\"package_kind\":\"ee05\",\"diagnostics\":[\"display.refresh\"],\"elf\":{\"version\":1,\"max_bytes\":4096,\"status_format\":\"mask-v7\",\"mask_base\":32,\"slots\":[{\"id\":34,\"key\":\"calendar\",\"name\":\"月历\",\"installable\":true},{\"id\":35,\"key\":\"wallpaper\",\"name\":\"壁纸\",\"installable\":true},{\"id\":36,\"key\":\"reader\",\"name\":\"电子书\",\"installable\":true},{\"id\":37,\"key\":\"today\",\"name\":\"今日大字日历\",\"installable\":true}]}}",
            .blit = maintenance ? NULL : device_blit,
            .pump = ops->pump,
            .cmd = link_cmd,
            .cmd_ctx = &command,
            .poll_ms = 5, /* 上行采样延迟承诺 */
            .recv = ops->recv,
            .send = ops->send,
            .io = io,
            .stream = &streams[channel],
            .rx_buf = buffers[channel],
            .rx_buf_len = sizeof buffers[channel],
        };
        command.session = &cfg;
        if (!maintenance) {
            sensors_timestamp_buttons(false);
            sensors_button_session(true);
            device_batch_reset();
        }
        esp_task_wdt_add(NULL); /* 会话期订阅;pump 喂狗,卡死即重启 */
        body_session_stats_t st = {0, 0};
        int rc = body_session_run(&cfg, &st);
        if (!maintenance) {
            if (body_cloud_ota_session_enter()) {
                body_ota_end_session();
                body_cloud_ota_session_leave();
            }
            atomic_store(&status_observed, false);
            sensors_button_session(false);
            device_batch_reset();
        }
        ee05_app_abort(&cfg, !maintenance);
        esp_task_wdt_delete(NULL);
        ops->close(io);
        if (rc == -3)
            ESP_LOGW(tag, "session closed after repeated invalid canvas frames");
        ESP_LOGI(tag, "session end: %u ok / %u rej", st.ok, st.rej);
    }
}
