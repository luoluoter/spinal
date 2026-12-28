/* body @ xiao_s3_lcd147 — 数据中转站主干:
 * 下行 字节流→校验→画布→玻璃(零等待)· 上行 手指→泵(5ms)→事件帧 · 细节封装在 link ui panel */

#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_system.h"
#include "link.h"
#include "esp_memory_utils.h"
#include "body_ota.h"
#ifdef CONFIG_BODY_LCD147_CLOUD_OTA
#include "body_cloud_ota.h"
#include "lcd147_ota_deployment.h"
#endif
#include "esp_task_wdt.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"
#include <stdatomic.h>
#include <string.h>

#include "board.h"
#include "board_app.h"
#include "fb.h"
#include "msg.h"
#include "panel.h"
#include "recovery.h"
#include "sensors.h"
#include "serial_link.h"
#include "session.h"
#include "touch.h"
#include "ui.h"
#include "wifi.h"
#include "network_onboarding.h"

static atomic_bool restore_display;
static body_fb_t *s_fb; /* 最近已提交的远程画布 */
static body_fb_t *s_pending_fb; /* 批次暂存，接管时可直接丢弃 */
volatile bool g_session_live; /* 会话进行中(link.c 维护) */
static atomic_bool host_canvas;
bool device_host_has_canvas(void) { return atomic_load(&host_canvas); }
void device_release_host_canvas(void) { atomic_store(&host_canvas, false); }
const char *g_nerve = "serial"; /* 当前激活神经(状态页显示用) */
body_fb_t *device_fb(void) {
    return s_fb;
}

void device_restore_display(void) { atomic_store(&restore_display, true); }

/* 下行终点:校验过的矩形 → 画布。批量帧(BEGIN..END)内只落内存攒脏矩形,
 * END 一次性上屏 —— 玻璃只见完整帧(撕裂修复 2026-11-23,原"即收即刷"
 * 会在面板扫描中写入产生新旧条带拼贴)。非批量路径维持逐块即刷(老 host 兼容)。*/
static int s_batching; /* BEGIN..END 之间;blit/cmd 同一会话任务,免锁 */
static struct {
    int x, y, w, h;
} s_dirty[64];
static int s_ndirty;
static bool s_batch_aborted;

static void batch_rect(int x, int y, int w, int h) {
    /* 相交即并(一轮,够用):同源 row-chunk 连片,量级 ~20/帧 */
    for (int i = 0; i < s_ndirty; i++) {
        int *dx = &s_dirty[i].x, *dy = &s_dirty[i].y;
        int *dw = &s_dirty[i].w, *dh = &s_dirty[i].h;
        if (x < *dx + *dw && x + w > *dx && y < *dy + *dh && y + h > *dy) {
            int nx = *dx < x ? *dx : x, ny = *dy < y ? *dy : y;
            int nx2 = (*dx + *dw) > (x + w) ? (*dx + *dw) : (x + w);
            int ny2 = (*dy + *dh) > (y + h) ? (*dy + *dh) : (y + h);
            *dx = nx; *dy = ny; *dw = nx2 - nx; *dh = ny2 - ny;
            return;
        }
    }
    if (s_ndirty < 64) {
        s_dirty[s_ndirty].x = x; s_dirty[s_ndirty].y = y;
        s_dirty[s_ndirty].w = w; s_dirty[s_ndirty].h = h;
        s_ndirty++;
    } else { /* 表满兜底:整屏一框,永不丢块 */
        s_dirty[0].x = 0; s_dirty[0].y = 0;
        s_dirty[0].w = LOGICAL_W; s_dirty[0].h = LOGICAL_H;
        s_ndirty = 1;
    }
}

void device_batch_begin(void) {
    s_batch_aborted = board_app_owns(BOARD_APP_DISPLAY);
    s_batching = 1;
    s_ndirty = 0;
    if (!s_batch_aborted)
        memcpy(s_pending_fb->px, s_fb->px, LOGICAL_W * LOGICAL_H * sizeof(uint16_t));
}

int device_batch_end(void) {
    bool aborted = s_batch_aborted;
    s_batch_aborted = false;
    if (aborted || !s_batching) {
        s_batching = 0;
        s_ndirty = 0;
        return aborted ? BODY_BLIT_BUSY : 0;
    }
    s_batching = 0;
    if (s_ndirty)
        memcpy(s_fb->px, s_pending_fb->px, LOGICAL_W * LOGICAL_H * sizeof(uint16_t));
    for (int i = 0; i < s_ndirty; i++)
        panel_flush_rect(s_fb, s_dirty[i].x, s_dirty[i].y, s_dirty[i].w, s_dirty[i].h);
    s_ndirty = 0;
    return 0;
}

void device_batch_abort(void) {
    s_batch_aborted = s_batching || s_batch_aborted;
    s_batching = 0;
    s_ndirty = 0;
}

void device_batch_reset(void) {
    s_batch_aborted = false; /* 会话中断兜底:别让卡死的批冻住玻璃 */
    s_batching = 0;
    s_ndirty = 0;
}

int device_blit(void *ctx, const body_canvas_t *cv) {
    (void)ctx;
    board_app_lock();
    if (board_app_owns(BOARD_APP_DISPLAY) || s_batch_aborted) {
        board_app_unlock();
        return BODY_BLIT_BUSY;
    }
    body_fb_t *target = s_batching ? s_pending_fb : s_fb;
    int ok = (cv->codec == BODY_CODEC_RLE16)
                 ? body_fb_blit_rle16(target, cv->x, cv->y, cv->w, cv->h, cv->pixels, cv->pixlen)
                 : body_fb_blit_le(target, cv->x, cv->y, cv->w, cv->h, cv->pixels, cv->pixlen);
    if (ok == 0) {
        atomic_store(&host_canvas, true);
        if (s_batching)
            batch_rect(cv->x, cv->y, cv->w, cv->h);
        else
            panel_flush_rect(s_fb, cv->x, cv->y, cv->w, cv->h);
    }
    board_app_unlock();
    return ok;
}

/* 上行起点:泵采一切末梢,有事件立即发(零攒批) */
int device_pump(void *ctx, const body_session_cfg_t *cfg) {
    (void)ctx;
    esp_task_wdt_reset();
    if (!board_app_owns(BOARD_APP_DISPLAY) && atomic_exchange(&restore_display, false))
        panel_flush_rect(s_fb, 0, 0, LOGICAL_W, LOGICAL_H);
    sensors_poll(cfg);
    int ear = sensors_ear_pump(cfg); /* 耳朵模式:必须在触摸早退之前 —— 否则
                                      * 无触摸的常态下音频永远发不出(2026-11-26 实弹) */
    if (ear < 0)
        return -1;
    static bool ignore_touch;
    int x, y, phase;
    board_app_lock();
    bool local_touch = board_app_owns(BOARD_APP_TOUCH);
    bool event = !local_touch && touch_poll(&x, &y, &phase);
    bool local_display = board_app_owns(BOARD_APP_DISPLAY);
    board_app_unlock();
    if (local_display) {
        ignore_touch = true;
        return 0;
    }
    if (!event)
        return 0;
    if (phase == 0)
        ignore_touch = false;
    if (ignore_touch)
        return 0;
    body_touch_t t = {.x = (uint16_t)x, .y = (uint16_t)y, .phase = (uint8_t)phase};
    uint8_t pl[BODY_MSG_TOUCH_LEN];
    int n = body_msg_touch_encode(pl, sizeof pl, &t);
    int rc = 0;
    if (n > 0)
        rc = (body_session_send(cfg, BODY_FTYPE_EVENT, pl, (uint16_t)n) != 0) ? -1 : 0;
    return rc;
}

static void wifi_trial_task(void *arg) {
    (void)arg;
    for (unsigned i = 0; i < 30 && !wifi_ip_str()[0]; i++)
        vTaskDelay(pdMS_TO_TICKS(1000));
    if (wifi_ip_str()[0])
        link_store_nerve("wifi");
    else if (link_store_nerve("serial") == ESP_OK)
        esp_restart();
    vTaskDelete(NULL);
}

#ifdef CONFIG_BODY_LCD147_CLOUD_OTA
static bool cloud_healthy(void)
{
    return sensors_imu_ok() && wifi_sta_online();
}
#endif

void app_main(void) {
#ifdef CONFIG_BODY_LCD147_CLOUD_OTA
    static const body_cloud_ota_config_t cloud = {
        .base_url = LCD147_OTA_BASE,
        .certificate = LCD147_OTA_CERTIFICATE,
        .authorization = "Bearer " LCD147_OTA_TOKEN,
        .healthy = cloud_healthy,
    };
    body_cloud_ota_boot(&cloud);
#endif
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(panel_init());

    s_fb = body_fb_new(LOGICAL_W, LOGICAL_H);
    s_pending_fb = body_fb_new(LOGICAL_W, LOGICAL_H);
    ESP_ERROR_CHECK(s_fb && s_pending_fb ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_LOGI("body", "relay firmware build: %s %s", __DATE__, __TIME__);
    ESP_LOGI("body", "canvas %dx%d in %s", LOGICAL_W, LOGICAL_H,
             esp_ptr_external_ram(s_fb->px) ? "PSRAM" : "RAM");

    /* 开机画面:暗底+中心灰点(点亮即目视验收,同 sim render 规格) */
    body_fb_fill(s_fb, 0, 0, LOGICAL_W, LOGICAL_H, body_rgb565(12, 12, 16));
    body_fb_fill(s_fb, LOGICAL_W / 2 - 3, LOGICAL_H / 2 - 3, 6, 6, body_rgb565(80, 80, 90));
    panel_flush_rect(s_fb, 0, 0, LOGICAL_W, LOGICAL_H);
    ESP_ERROR_CHECK(touch_init());
    sensors_init(touch_i2c_bus());
    board_app_init();
    body_ota_start_trial(sensors_imu_ok);
    ui_status_start(); /* 无 app 连接时的默认显示:设备状态页 */

    /* 单路激活(spec §4):只加载 NVS body/active_nerve 指定的通道 */
    char configured[16];
    const char *nerve = "serial";
    nvs_handle_t nh;
    uint8_t wifi_trial = 0;
    if (nvs_open("body", NVS_READONLY, &nh) == ESP_OK) {
        size_t nl = sizeof configured;
        if (nvs_get_str(nh, "active_nerve", configured, &nl) == ESP_OK) {
            if (strcmp(configured, "wifi") == 0)
                nerve = "wifi";
            else if (strcmp(configured, "ap") == 0)
                nerve = "ap";
        } /* 合法值:serial|wifi|ap(配网层第三范式) */
        nvs_get_u8(nh, "nerve_trial", &wifi_trial);
        nvs_close(nh);
    }
    /* 切换安全网:wifi 无凭据(误切/擦 NVS)绝不选 —— 选了=串口任务不起+TCP 不通=砖 */
    bool maintenance_boot = gpio_get_level(USR1_BTN) == 0;
    bool pairing_network = network_onboarding_pending() && !maintenance_boot;
    if (pairing_network)
        nerve = "wifi";
    if (maintenance_boot)
        nerve = "serial"; /* 仅本次启动恢复 USB，保留 NVS 配置 */
    if (strcmp(nerve, "wifi") == 0 && !wifi_has_creds()) {
        ESP_LOGW("body", "wifi has no credentials; falling back to serial");
        nerve = "serial";
    }
    g_nerve = nerve;
    if (strcmp(nerve, "serial") == 0)
        serial_link_start();
    else
        wifi_and_server_start(nerve);
    board_app_boot(maintenance_boot);
    recovery_start();
    if (pairing_network)
        xTaskCreate(network_onboarding_timeout, "net_onboard", 3072, NULL, 2, NULL);
    else if (wifi_trial && strcmp(nerve, "wifi") == 0)
        xTaskCreate(wifi_trial_task, "wifi_trial", 3072, NULL, 2, NULL);
#ifdef CONFIG_BODY_LCD147_CLOUD_OTA
    if (strcmp(nerve, "wifi") == 0 || body_cloud_ota_is_trial())
        body_cloud_ota_start();
#endif
    ESP_LOGI("body", "up; nerve: %s", nerve);
}
