/* XIAO ESP32S3(Sense 相机,无屏)视觉获取设备 —— 探针固件
 *
 * 职责一条:相机出 JPEG,串口出帧流。
 *   开机横幅:CAM: PSRAM <n> bytes → CAM: OK <sensor> 或 CAM: FAIL <err>
 *   之后无限循环:FRAME <len>\n + <len 字节 JPEG> + \n,帧间隔 500ms
 * host 侧 tools/snap.py 按长度前缀帧协议收图落盘。
 *
 * 硬件事实(Seeed wiki,勿凭感觉调):
 *   OV2640 @XCLK 20MHz, SCCB SDA=40/SCL=39, VSYNC=38, HREF=47, PCLK=13
 *   D0..D7 = 15,17,18,16,14,12,11,48;PWDN/RESET 未接线(填 -1)
 *   PSRAM 八线 @80M(8MB,R8);fb 走 PSRAM
 */
#include <stdio.h>
#include <stdatomic.h>
#include <string.h>
#include "sdkconfig.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_heap_caps.h"
#include "esp_system.h"
#include "esp_camera.h"
#include "body_ota.h"
#ifdef CONFIG_BODY_CAM_CLOUD_OTA
#include "body_cloud_ota.h"
#include "cam_ota_deployment.h"
#endif
#include "probe.h"
#include "camera_app.h"
#include "camera_preview.h"
#include "camera_preview_wire.h"
#include "camera_jpeg.h"
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"

static const camera_config_t s_cam_cfg = {
    .pin_sccb_sda = 40,
    .pin_sccb_scl = 39,
    .pin_xclk = 10,
    .pin_pclk = 13,
    .pin_vsync = 38,
    .pin_href = 47,
    .pin_d0 = 15, .pin_d1 = 17, .pin_d2 = 18, .pin_d3 = 16,
    .pin_d4 = 14, .pin_d5 = 12, .pin_d6 = 11, .pin_d7 = 48,
    .pin_pwdn = -1,
    .pin_reset = -1,
    .xclk_freq_hz = 20000000,
    .ledc_channel = LEDC_CHANNEL_0,
    .ledc_timer = LEDC_TIMER_0,
    .pixel_format = PIXFORMAT_JPEG,
    .frame_size = FRAMESIZE_UXGA,
    .jpeg_quality = 12,
    .fb_count = 2,
    .fb_location = CAMERA_FB_IN_PSRAM,
    .grab_mode = CAMERA_GRAB_LATEST,
};

static void cam_fail_hang(int err)
{
    printf("CAM: FAIL err=0x%x (esp_camera_init 只许一次,重插电重试)\n", err);
    fflush(stdout);
    while (1) { vTaskDelay(pdMS_TO_TICKS(1000)); }
}

static atomic_bool camera_ready;

static bool camera_health(void) {
    return atomic_load(&camera_ready);
}

#ifdef CONFIG_BODY_CAM_CLOUD_OTA
static bool camera_cloud_health(void) {
    return camera_health() && camera_preview_infrastructure_online();
}
#endif

static bool jpeg_matches(const camera_fb_t *frame, framesize_t target) {
    unsigned width, height;
    return frame->len <= BODY_PREVIEW_MAX_STILL &&
           body_camera_jpeg_size(frame->buf, frame->len, &width, &height) &&
           width == resolution[target].width && height == resolution[target].height;
}

static void capture_still(int quality, framesize_t target) {
    sensor_t *sensor = esp_camera_sensor_get();
    if (!sensor) {
        camera_preview_publish_still(NULL, 0);
        return;
    }
    framesize_t restore = sensor->status.framesize;
    int preview_quality = sensor->status.quality;
    bool captured = false;
    if (sensor->set_quality(sensor, quality) == 0 &&
        sensor->set_framesize(sensor, target) == 0) {
        /* fb_get labels queued frames with the current sensor size. Inspect the
         * encoded dimensions and discard the first matching frame after the switch. */
        bool seen_target = false;
        const TickType_t started = xTaskGetTickCount();
        /* Leave room for the driver's last frame wait and for sending the still. */
        for (unsigned attempt = 0; attempt < 6 &&
             xTaskGetTickCount() - started < pdMS_TO_TICKS(8000); ++attempt) {
            camera_fb_t *frame = esp_camera_fb_get();
            if (!frame)
                break;
            if (jpeg_matches(frame, target)) {
                if (seen_target) {
                    camera_preview_publish_still(frame->buf, frame->len);
                    printf("CAM: still JPEG %ux%u bytes=%u\n",
                           resolution[target].width, resolution[target].height, (unsigned)frame->len);
                    fflush(stdout);
                    captured = true;
                }
                seen_target = true;
            } else {
                seen_target = false;
            }
            esp_camera_fb_return(frame);
            if (captured)
                break;
        }
        sensor->set_framesize(sensor, restore);
    }
    sensor->set_quality(sensor, preview_quality);
    if (!captured)
        camera_preview_publish_still(NULL, 0);
}

static int hex_digit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

static void ota_reply(void *ctx, const uint8_t *payload, size_t length) {
    (void)ctx;
    static const char hex[] = "0123456789abcdef";
    char line[4 + 2 * 92 + 1] = "OTA ";
    if (length > 92) return;
    for (size_t i = 0; i < length; i++) {
        line[4 + 2 * i] = hex[payload[i] >> 4];
        line[5 + 2 * i] = hex[payload[i] & 15];
    }
    line[4 + 2 * length] = '\n';
    fwrite(line, 1, 5 + 2 * length, stdout);
    fflush(stdout);
}

static void camera_ota_line(const char *line, size_t length) {
    static uint8_t payload[2054];
    if (length < 4 || length % 2 || length / 2 > sizeof payload) return;
    for (size_t i = 0; i < length; i += 2) {
        int high = hex_digit(line[i]), low = hex_digit(line[i + 1]);
        if (high < 0 || low < 0) return;
        payload[i / 2] = (high << 4) | low;
    }
    if (payload[0] == BODY_PROBE_ID) {
        if (body_probe_matches(payload, length / 2)) {
            uint8_t reply[BODY_PROBE_REPLY_LEN];
            size_t reply_length = body_probe_reply(reply, payload);
            ota_reply(NULL, reply, reply_length);
        }
        return;
    }
    if (payload[0] == 0x31 && !body_ota_transfer_active())
        camera_app_command(payload, length / 2, ota_reply);
    else if (payload[0] == 0x30) {
#ifdef CONFIG_BODY_CAM_CLOUD_OTA
        if (!body_cloud_ota_session_enter()) {
            const uint8_t busy[] = {0x30, payload[1], 4};
            ota_reply(NULL, busy, sizeof busy);
            return;
        }
#endif
        body_ota_command(payload, length / 2, ota_reply, NULL);
#ifdef CONFIG_BODY_CAM_CLOUD_OTA
        body_cloud_ota_session_leave();
#endif
    }
}

void app_main(void)
{
#ifdef CONFIG_BODY_CAM_CLOUD_OTA
    static const body_cloud_ota_config_t cloud = {
        .base_url = CAM_OTA_BASE,
        .certificate = CAM_OTA_CERTIFICATE,
        .authorization = "Bearer " CAM_OTA_TOKEN,
        .healthy = camera_cloud_health,
    };
    body_cloud_ota_boot(&cloud);
    // The worker must be alive even when camera initialization fails in a trial.
    body_cloud_ota_start();
#endif
    body_ota_start_trial(camera_health);
    camera_app_init();
    camera_preview_init();
    int rst = esp_reset_reason();
    printf("XIAO_S3_CAM probe boot rst=%d (8=ESP_RST_BROWNOUT)\n", rst);
    fflush(stdout);

    size_t psram = heap_caps_get_total_size(MALLOC_CAP_SPIRAM);
    printf("CAM: PSRAM %u bytes\n", (unsigned)psram);
    fflush(stdout);

    esp_err_t err = esp_camera_init(&s_cam_cfg);
    if (err != ESP_OK) {
        cam_fail_hang(err);
        return;
    }
    camera_app_boot();

    sensor_t *s = esp_camera_sensor_get();
    if (s) {
        printf("CAM: OK pid=0x%02x cur=%dx%d\n", s->id.PID,
               resolution[s->status.framesize].width, resolution[s->status.framesize].height);
        fflush(stdout);
    } else {
        printf("CAM: OK (sensor info unavailable)\n");
        fflush(stdout);
    }

    /* 预热 3 帧:AE/AWB 未稳的前几帧丢弃 */
    for (int i = 0; i < 3; i++) {
        camera_fb_t *fb = esp_camera_fb_get();
        if (fb) esp_camera_fb_return(fb);
        vTaskDelay(pdMS_TO_TICKS(100));
    }

    usb_serial_jtag_driver_config_t usb = {.rx_buffer_size = 8192, .tx_buffer_size = 4096};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    usb_serial_jtag_vfs_use_driver();
    static char line[4114];
    static bool overlong;
    bool maintenance = false;
    bool capture_for_ota = false;
    bool sensor_stopped = false;
    bool settle_preview = false;
    TickType_t last_input = xTaskGetTickCount();
    static int pos = 0;
    while (1) {
        if (!maintenance && !body_ota_transfer_active())
            camera_preview_recover_binding();
        /* 文本命令 RES:QVGA|VGA|SVGA|XGA|UXGA(owl 要 UXGA,取景器要 QVGA,并存) */
        char rb[512];
        int n = usb_serial_jtag_read_bytes(rb, sizeof rb, 0);
        TickType_t now = xTaskGetTickCount();
        unsigned idle_ms = body_ota_transfer_active() ? 10000 : 3000;
        if (n <= 0 && now - last_input > pdMS_TO_TICKS(idle_ms)) {
            pos = 0;
            overlong = false;
            maintenance = false;
#ifdef CONFIG_BODY_CAM_CLOUD_OTA
            if (body_cloud_ota_session_enter()) {
#endif
                body_ota_end_session();
#ifdef CONFIG_BODY_CAM_CLOUD_OTA
                body_cloud_ota_session_leave();
            }
#endif
            camera_app_abort_install();
            last_input = now;
        }
        if (n > 0) last_input = now;
        for (int i = 0; i < n; i++) {
            char ch = rb[i];
            if (ch == '\n' || ch == '\r') {
                size_t length = pos;
                line[pos] = 0;
                pos = 0;
                if (overlong) {
                    overlong = false;
                    continue;
                }
                if (strncmp(line, "OTA ", 4) == 0) {
                    if (strncmp(line + 4, "31", 2) != 0 && strncmp(line + 4, "3e", 2) != 0)
                        maintenance = true;
                    camera_ota_line(line + 4, length - 4);
                } else if (maintenance && strcmp(line, "OTA_JPEG") == 0) {
                    capture_for_ota = true;
                } else if (strcmp(line, "OTA_DONE") == 0 && !body_ota_transfer_active()) {
                    maintenance = false;
                } else if (strncmp(line, "RES:", 4) == 0) {
                    sensor_t *sn = esp_camera_sensor_get();
                    framesize_t fs = sn ? sn->status.framesize : FRAMESIZE_QVGA;
                    if (!strcmp(line + 4, "QVGA")) fs = FRAMESIZE_QVGA;
                    else if (!strcmp(line + 4, "VGA")) fs = FRAMESIZE_VGA;
                    else if (!strcmp(line + 4, "SVGA")) fs = FRAMESIZE_SVGA;
                    else if (!strcmp(line + 4, "XGA")) fs = FRAMESIZE_XGA;
                    else if (!strcmp(line + 4, "UXGA")) fs = FRAMESIZE_UXGA;
                    if (sn && sn->set_framesize(sn, fs) == 0)
                        printf("CAM: RES %s\n", line + 4);
                    else
                        printf("CAM: RES FAIL\n");
                    fflush(stdout);
                }
            } else {
                if (pos < sizeof(line) - 1)
                    line[pos++] = ch;
                else
                    overlong = true;
            }
        }
        if (!maintenance && camera_preview_is_standby()) {
            if (!sensor_stopped && esp_camera_deinit() == ESP_OK) {
                sensor_stopped = true;
                atomic_store(&camera_ready, false);
                puts("CAM: sensor standby");
                fflush(stdout);
            }
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        if (sensor_stopped) {
            if (esp_camera_init(&s_cam_cfg) != ESP_OK)
                esp_restart();
            sensor_stopped = false;
            puts("CAM: sensor resumed");
            fflush(stdout);
            sensor_t *sensor = esp_camera_sensor_get();
            if (sensor && camera_preview_configured()) {
                sensor->set_framesize(sensor, FRAMESIZE_QVGA);
                sensor->set_quality(sensor, 25);
            }
        }
        if (pos || overlong || body_ota_transfer_active() || (maintenance && !capture_for_ota)) {
            vTaskDelay(1);
            continue;
        }
        capture_for_ota = false;
        bool preview_vga = false;
        const bool direct_stream = !maintenance && camera_preview_direct() &&
                                   camera_preview_resolution(&preview_vga);
        const framesize_t wanted = preview_vga ? FRAMESIZE_VGA : FRAMESIZE_QVGA;
        if (direct_stream) {
            sensor_t *sensor = esp_camera_sensor_get();
            if (sensor && sensor->status.framesize != wanted &&
                sensor->set_framesize(sensor, wanted) == 0) {
                settle_preview = true;
                printf("CAM: preview resolution %ux%u\n",
                       resolution[wanted].width, resolution[wanted].height);
                fflush(stdout);
            }
        }
        bool still_vga = false;
        int quality = maintenance ? 0 : camera_preview_take_shutter(&still_vga);
        if (quality) {
            capture_still(quality, still_vga ? FRAMESIZE_VGA : FRAMESIZE_UXGA);
            settle_preview = true;
        }
        camera_fb_t *fb = esp_camera_fb_get();
        if (!fb) {
            printf("CAM: FB NULL\n");
            fflush(stdout);
            vTaskDelay(pdMS_TO_TICKS(500));
            continue;
        }
        atomic_store(&camera_ready, fb->len >= 4 && fb->buf[0] == 0xff && fb->buf[1] == 0xd8 &&
                     fb->buf[fb->len - 2] == 0xff && fb->buf[fb->len - 1] == 0xd9);
        if (direct_stream) {
            const bool matches = jpeg_matches(fb, wanted);
            if (!matches || settle_preview) {
                if (matches)
                    settle_preview = false;
                esp_camera_fb_return(fb);
                vTaskDelay(1);
                continue;
            }
        }
        if (maintenance || camera_app_frame(fb)) {
            printf("FRAME %u\n", (unsigned)fb->len);
            fflush(stdout);
            fwrite(fb->buf, 1, fb->len, stdout);
            fflush(stdout);
            printf("\n");
            fflush(stdout);
        }
        esp_camera_fb_return(fb);
        /* 节拍:原 500ms 延时是探针省电用的;取景器要帧率,1 tick 即可
         * (DMA 未写完时抢帧 = NO-SOI,实测 1 tick 足够) */
        vTaskDelay(1);
    }
}
