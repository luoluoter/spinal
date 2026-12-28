/* link.c — 通道装配:一份 cfg(hello/blit/pump/cmd),serial/wifi 共用。
 * 会话循环:accept → session_run(收→校验→blit;泵→上行)→ close → 再来。
 * 中转站主干见 main.c;本文件是"一个循环"的实现细节。*/

#include "link.h"
#include "network_onboarding.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "esp_app_desc.h"

#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_task_wdt.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"

#include "board.h"
#include "board_app.h"
#include "msg.h"
#include "body_ota.h"
#include "body_cloud_ota.h"
#include "sensors.h"
#include "session.h"
#include "ui.h"
#include "wifi.h"

extern int device_blit(void *ctx, const body_canvas_t *cv);
extern int device_pump(void *ctx, const body_session_cfg_t *cfg);
extern void device_batch_begin(void);
extern int device_batch_end(void);
extern void device_batch_reset(void);
extern volatile bool g_session_live;
extern const char *g_nerve;

/* CMD:0x03 背光;0x04/0x05 帧 BEGIN/END → 双缓冲上屏(撕裂修复)。
 * 0x06-0x07(TAKEOVER/BYE)吞咽不回执 = 过渡期老 host 零改动即可跑。*/
static void send_ota_reply(void *ctx, const uint8_t *payload, size_t length) {
    body_session_send(ctx, BODY_FTYPE_EVENT, payload, length);
}

static int link_cmd(void *ctx, const body_frame_t *f) {
    static const uint8_t imu104[] = {0x79, 'I', 'M', 'U', '1', '0', '4'};
    if (f->length == sizeof imu104 && !memcmp(f->payload, imu104, sizeof imu104) &&
        !strcmp(g_nerve, "serial")) {
        sensors_imu104_request();
        return 0;
    }
    if (f->length >= 1 && f->payload[0] == 0x31) {
        board_app_command(ctx, f);
        return 0;
    }
    if (f->length >= 1 && f->payload[0] == BODY_OTA_CMD) {
        if (body_cloud_ota_session_enter()) {
            body_ota_command(f->payload, f->length, send_ota_reply, ctx);
            body_cloud_ota_session_leave();
        }
        return 0;
    }
    board_app_lock();
    int result = 0;
    if (f->length >= 5 && f->payload[0] == 0x04)
        device_batch_begin();
    else if (f->length >= 1 && f->payload[0] == 0x05)
        result = device_batch_end();
    else if (f->length >= 2) {
        if (f->payload[0] == BODY_MSG_BACKLIGHT_ID && !board_app_owns(BOARD_APP_DISPLAY))
            sensors_set_backlight(f->payload[1]);
        else if (f->payload[0] == 0x08 && !board_app_owns(BOARD_APP_MICROPHONE))
            sensors_ear_mode(f->payload[1] != 0);
    }
    board_app_unlock();
    return result;
}

static esp_err_t store_nerve(const char *nerve, bool trial) {
    nvs_handle_t handle;
    esp_err_t result = nvs_open("body", NVS_READWRITE, &handle);
    if (result != ESP_OK)
        return result;
    result = nvs_set_str(handle, "active_nerve", nerve);
    if (result == ESP_OK)
        result = nvs_set_u8(handle, "nerve_trial", trial);
    if (result == ESP_OK)
        result = nvs_commit(handle);
    nvs_close(handle);
    return result;
}

esp_err_t link_store_nerve(const char *nerve) {
    return store_nerve(nerve, false);
}

esp_err_t link_store_nerve_trial(const char *nerve) {
    return store_nerve(nerve, strcmp(nerve, "wifi") == 0);
}

/* ---- 文本配网行(serial/wifi 双链共用;单路激活,static 状态不互踩)----
 * SCAN / WIFI:<ssid>:<pass>(存 NVS 即重启) / NERVE:<通道>(切换即重启) /
 * SLOT:<槽>(切槽即重启)。任意神经上都能配网+切换 = 随时换神经不死机。*/
void link_text_feed(const uint8_t *buf, int len, void *io, bool physical_usb,
                    int (*send_reply)(void *, const uint8_t *, size_t)) {
    static char line[340];
    static int pos;
    for (int i = 0; i < len; i++) {
        if (buf[i] == '\n' || pos >= (int)sizeof(line) - 1) {
            line[pos] = 0;
            if (strcmp(line, "STATUS") == 0 || strcmp(line, "STATUS\r") == 0) {
                const esp_app_desc_t *app = esp_app_get_description();
                const esp_partition_t *running = esp_ota_get_running_partition();
                char build[17];
                esp_app_get_elf_sha256(build, sizeof build);
                char reply[192];
                int n = snprintf(reply, sizeof reply,
                                 "BODY:STATUS version=%s build=%s slot=%s nerve=%s ear_dropped=%" PRIu32 "\n",
                                 app->version, build, running ? running->label : "unknown",
                                 g_nerve, sensors_ear_dropped());
                if (n > 0 && n < (int)sizeof reply)
                    send_reply(io, (const uint8_t *)reply, (size_t)n);
            } else if (physical_usb && strncmp(line, "NET-STAGE:", 10) == 0) {
                if (network_onboarding_stage(line + 10)) {
                    static const uint8_t reply[] = "BODY:NET-STAGED\n";
                    send_reply(io, reply, sizeof reply - 1);
                    vTaskDelay(pdMS_TO_TICKS(100));
                    esp_restart();
                }
            } else if (!physical_usb && strncmp(line, "NET-COMMIT:", 11) == 0) {
                if (network_onboarding_commit(wifi_ip_str(), line + 11)) {
                    static const uint8_t reply[] = "BODY:NET-COMMITTED\n";
                    send_reply(io, reply, sizeof reply - 1);
                }
            } else if (strncmp(line, "SCAN", 4) == 0) {
                wifi_scan_dump();
            } else if (strncmp(line, "NERVE:", 6) == 0) {
                /* 单路激活切换(spec §4):写 NVS + 重启加载新通道
                 * serial|wifi|ap = 配网层三范式(线配网/设备加入/设备自持) */
                if (strcmp(line + 6, "serial") == 0 || strcmp(line + 6, "wifi") == 0 ||
                    strcmp(line + 6, "ap") == 0) {
                    esp_err_t result = link_store_nerve(line + 6);
                    if (result == ESP_OK) {
                        printf("[nerve] -> %s, restarting\n", line + 6);
                        vTaskDelay(pdMS_TO_TICKS(100));
                        esp_restart();
                    } else {
                        ESP_LOGE("link", "Cannot save nerve: %s", esp_err_to_name(result));
                    }
                }
            } else if (strncmp(line, "SLOT:", 5) == 0 &&
                       (physical_usb || !body_ota_key_is_configured())) {
                /* A/B 切槽:ota_0|ota_1|factory,写 boot 槽 + 重启 */
                const char *lbl = line + 5;
                const esp_partition_t *p = esp_partition_find_first(ESP_PARTITION_TYPE_APP,
                                                                    ESP_PARTITION_SUBTYPE_ANY, lbl);
                if (p && esp_ota_set_boot_partition(p) == ESP_OK) {
                    printf("[slot] -> %s, restarting\n", lbl);
                    vTaskDelay(pdMS_TO_TICKS(100));
                    esp_restart();
                }
            } else if (strncmp(line, "WIFI:", 5) == 0) {
                char *colon = strchr(line + 5, ':');
                if (colon) {
                    *colon = 0;
                    wifi_provision(line + 5, colon + 1);
                }
            }
            pos = 0;
        } else {
            line[pos++] = (char)buf[i];
        }
    }
}

void link_serve(const link_ops_t *ops, const char *tag) {
    /* 单路激活:一条神经一个 serve 任务,static 即会话私有(不会互踩) */
    static body_hello_t hello = {.fw = 1, .w = LOGICAL_W, .h = LOGICAL_H, .codecs = 0x03};
    static body_stream_t stream;
    static uint8_t rx_buf[8192]; /* 帧预算 4104(2026-11-23)留双帧余量 */
    memcpy(hello.devid, "xiao147", 8);

    for (;;) {
        void *io = ops->accept();
        if (io == NULL) {
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
        const body_session_cfg_t cfg = {
            .hello = &hello,
            .descriptor_json = "{\"schema\":1,\"board\":\"xiao147\",\"name\":\"LCD147\",\"package_kind\":\"lcd147\",\"diagnostics\":[\"imu\",\"battery\",\"sound\",\"touch\",\"button\",\"canvas.input-test\",\"elf.releases\"],\"elf\":{\"version\":1,\"max_bytes\":8192,\"status_format\":\"lcd147-flags\",\"mask_base\":0,\"slots\":[{\"id\":1,\"key\":\"spectrum\",\"name\":\"声谱\",\"installable\":true},{\"id\":2,\"key\":\"canvas\",\"name\":\"画布\",\"installable\":false},{\"id\":3,\"key\":\"pointer\",\"name\":\"触摸鼠标\",\"installable\":true},{\"id\":4,\"key\":\"touch_trigger\",\"name\":\"触摸触发器\",\"installable\":true},{\"id\":5,\"key\":\"camera_preview\",\"name\":\"图传预览\",\"installable\":true},{\"id\":6,\"key\":\"hwcheck\",\"name\":\"硬件自检\",\"installable\":false},{\"id\":7,\"key\":\"time_stop\",\"name\":\"时停\",\"installable\":true}]}}",
            .blit = device_blit,
            .pump = ops->pump,
            .cmd = link_cmd,
            .cmd_ctx = (void *)&cfg,
            .poll_ms = 5, /* 上行采样延迟承诺 */
            .recv = ops->recv,
            .send = ops->send,
            .io = io,
            .stream = &stream,
            .rx_buf = rx_buf,
            .rx_buf_len = sizeof rx_buf,
        };
        g_session_live = true;  /* 空闲状态页让屏 */
        if (!board_app_active()) diag_dot(0x07E0);       /* 绿:会话中 */
        board_app_session_begin();
        esp_task_wdt_add(NULL); /* 会话期订阅;pump 喂狗,卡死即重启 */
        body_session_stats_t st = {0, 0};
        int rc = body_session_run(&cfg, &st);
        if (body_cloud_ota_session_enter()) {
            body_ota_end_session();
            body_cloud_ota_session_leave();
        }
        esp_task_wdt_delete(NULL);
        board_app_session_end();
        sensors_ear_mode(false);
        ops->close(io);
        if (rc == -3 && !board_app_active()) { /* 拒帧风暴:错误画面(永不黑屏),重新 accept */
            show_glass_error();
            vTaskDelay(pdMS_TO_TICKS(1500));
        }
        g_session_live = false; /* 会话已断,状态页 1s 内接管 */
        if (!board_app_active()) diag_dot(0xFD20); /* 琥珀:等对端 */
        ESP_LOGI(tag, "session end: %u ok / %u rej", st.ok, st.rej);
    }
}
