/* body @ xiao_s3_ee05 — 数据中转站主干:
 * 下行 字节流→校验→画布(零等待,玻璃背压在 panel 刷新任务)·
 * 上行 按钮→泵(5ms)→事件帧 · 细节封装在 link ui panel sensors */

#include "esp_log.h"
#include "esp_memory_utils.h"
#include "esp_system.h"
#include "esp_ota_ops.h"
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
#include "body_cloud_ota.h"
#include "ee05_ota_deployment.h"
#endif
#include "esp_task_wdt.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"
#include <string.h>

#include "board.h"
#include "driver/gpio.h"
#include "driver/usb_serial_jtag.h"
#include "fb.h"
#include "msg.h"
#include "panel.h"
#include "sensors.h"
#include "serial_link.h"
#include "link.h"
#include "session.h"
#include "wifi.h"
#include "nerve.h"
#include "ee05_apps.h"
#include "ee05_canvas_abi.h"
#include "ee05_menu.h"
#include "phone_setup.h"
#include "calendar_clock.h"

static body_fb_t *s_fb; /* 唯一画布(像素唯一事实源);启动分配,永不释放 */
const char *g_nerve = "serial";

/* 下行终点:校验过的矩形 → 画布。批量帧(BEGIN..END)内只落内存攒脏矩形,
 * END 一次性上屏 —— 玻璃只见完整帧(撕裂修复 2026-11-23,原"即收即刷"
 * 会在面板扫描中写入产生新旧条带拼贴)。非批量路径维持逐块即刷(老 host 兼容)。*/
static int s_batching; /* Protected by the App lifecycle lock. */
static struct {
    int x, y, w, h;
} s_dirty[64];
static int s_ndirty;
static uint16_t s_batch_row_end[LOGICAL_H];
static bool s_batch_contiguous;

bool ee05_canvas_batching(void) {
    return s_batching != 0;
}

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

static bool firmware_update_owns_screen(void)
{
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
    body_cloud_ota_snapshot_t update;
    body_cloud_ota_snapshot(&update);
    return update.state == BODY_CLOUD_DOWNLOADING || update.state == BODY_CLOUD_VERIFYING ||
           update.state == BODY_CLOUD_RESTARTING || update.state == BODY_CLOUD_TRIAL;
#else
    return false;
#endif
}

bool device_batch_begin(void) {
    ee05_apps_lock();
    if (ee05_app_active() || ee05_app_installing() || firmware_update_owns_screen()) {
        ee05_apps_unlock();
        return false;
    }
    s_batching = 1;
    ee05_apps_host_frame();
    s_ndirty = 0;
    memset(s_batch_row_end, 0, sizeof s_batch_row_end);
    s_batch_contiguous = true;
    ee05_apps_unlock();
    return true;
}

bool device_batch_end(uint32_t ticket, bool fast) {
    ee05_apps_lock();
    if (ee05_app_active() || firmware_update_owns_screen()) {
        ee05_apps_unlock();
        return false;
    }
    if (!s_batching) {
        ee05_apps_unlock();
        return true;
    }
    s_batching = 0;
    if (ticket) {
        bool complete = s_batch_contiguous;
        for (int row = 0; complete && row < LOGICAL_H; row++)
            complete = s_batch_row_end[row] == LOGICAL_W;
        if (!complete)
            panel_reject(ticket);
        else if (fast)
            panel_submit_fast(s_fb, ticket);
        else
            panel_submit(s_fb, ticket);
    } else {
        for (int i = 0; i < s_ndirty; i++)
            panel_flush_rect(s_fb, s_dirty[i].x, s_dirty[i].y, s_dirty[i].w, s_dirty[i].h);
    }
    s_ndirty = 0;
    ee05_apps_unlock();
    return true;
}

static void batch_reset(void) {
    s_batching = 0;
    s_ndirty = 0;
}

void device_batch_reset(void) {
    ee05_apps_lock();
    batch_reset();
    ee05_apps_unlock();
}

static uint32_t next_app_ticket(void) {
    static uint32_t ticket = 0x80000000;
    return ++ticket;
}

static void app_submit(bool header_only) {
    uint32_t ticket = next_app_ticket();
    if (header_only)
        panel_submit_region(s_fb, ticket, EE05_HEADER_X, EE05_HEADER_Y, EE05_HEADER_W, EE05_HEADER_H);
    else
        panel_submit(s_fb, ticket);
}

void ee05_app_render_menu(const ee05_menu_view_t *view, bool whole_menu) {
    static unsigned previous;
    batch_reset();
    ee05_menu_draw(s_fb, view);
    unsigned selected = view->selected;
    if (whole_menu) {
        /* A full canvas can still use the differential waveform. */
        panel_submit_region_fast(s_fb, next_app_ticket(), 0, 0, LOGICAL_W, LOGICAL_H);
    } else {
        unsigned first = selected < previous ? selected : previous;
        unsigned last = selected > previous ? selected : previous;
        int y = EE05_MENU_TOP + first * EE05_MENU_ROW_PITCH;
        int h = (last - first) * EE05_MENU_ROW_PITCH + EE05_MENU_ROW_HEIGHT;
        panel_submit_region_fast(s_fb, next_app_ticket(), EE05_MENU_LEFT, y, EE05_MENU_WIDTH, h);
    }
    previous = selected;
}

bool ee05_app_render_wallpaper(esp_elf_t *elf, int operation, ee05_wallpaper_frame_t *frame) {
    frame->canvas = (ee05_canvas_t){s_fb->px, LOGICAL_W, LOGICAL_H};
    char *args[] = {(char *)frame, NULL};
    if (esp_elf_request(elf, 0, operation, args) != 0)
        return false;
    if (frame->result == EE05_WALLPAPER_DRAWN) {
        batch_reset();
        app_submit(false);
        return true;
    }
    return frame->result == EE05_WALLPAPER_UNCHANGED;
}

bool ee05_app_render_reader(esp_elf_t *elf, int operation, ee05_reader_frame_t *frame) {
    frame->canvas = (ee05_canvas_t){s_fb->px, LOGICAL_W, LOGICAL_H};
    char *args[] = {(char *)frame, NULL};
    if (esp_elf_request(elf, 0, operation, args) != 0)
        return false;
    if (frame->result == EE05_FRAME_DRAWN) {
        batch_reset();
        app_submit(false);
        return true;
    }
    return frame->result == EE05_FRAME_UNCHANGED;
}

bool ee05_app_render_canvas(esp_elf_t *module, bool timed, int operation) {
    ee05_calendar_frame_t frame = {.canvas = {s_fb->px, LOGICAL_W, LOGICAL_H}};
    if (timed) {
        calendar_clock_date(&frame.year, &frame.month, &frame.day);
        frame.clock_synced = calendar_clock_synced();
        frame.mode = strcmp(g_nerve, "wifi") == 0 ? EE05_MODE_WIFI :
                     strcmp(g_nerve, "ble") == 0 ? EE05_MODE_BLE :
                     strcmp(g_nerve, "ap") == 0 ? EE05_MODE_AP : EE05_MODE_SERIAL;
        frame.usb_host = usb_serial_jtag_is_connected();
        uint16_t mv = sensors_battery_mv();
        frame.battery_pct = mv >= 2800 && mv <= 4500 ? sensors_batt_pct() : UINT8_MAX;
    }
    char *args[] = {(char *)&frame, NULL}; /* v1 reads the canvas prefix. */
    int result = esp_elf_request(module, 0, operation, args);
    if (result != 0)
        return false;
    if (timed) {
        if (operation == EE05_TICK && frame.result == EE05_FRAME_UNCHANGED)
            return true;
        if (frame.result != EE05_FRAME_DRAWN && frame.result != EE05_FRAME_HEADER)
            return false;
    }
    batch_reset();
    app_submit(timed && frame.result == EE05_FRAME_HEADER);
    return true;
}

int device_blit(void *ctx, const body_canvas_t *cv) {
    (void)ctx;
    ee05_apps_lock();
    if (ee05_app_active() || ee05_app_installing() || firmware_update_owns_screen()) {
        ee05_apps_unlock();
        return BODY_BLIT_BUSY;
    }
    int ok = (cv->codec == BODY_CODEC_RLE16)
                 ? body_fb_blit_rle16(s_fb, cv->x, cv->y, cv->w, cv->h, cv->pixels, cv->pixlen)
                 : body_fb_blit_le(s_fb, cv->x, cv->y, cv->w, cv->h, cv->pixels, cv->pixlen);
    if (ok == 0) {
        ee05_apps_host_frame();
        if (s_batching) {
            for (int row = cv->y; s_batch_contiguous && row < cv->y + cv->h; row++) {
                s_batch_contiguous = s_batch_row_end[row] == cv->x;
                s_batch_row_end[row] = cv->x + cv->w;
            }
            batch_rect(cv->x, cv->y, cv->w, cv->h);
        } else
            panel_flush_rect(s_fb, cv->x, cv->y, cv->w, cv->h);
    }
    ee05_apps_unlock();
    return ok;
}

/* 上行起点:泵采一切末梢,有事件立即发(零攒批)。
 * EE05 无触摸:按钮边沿即输入(sensors_poll 直接发 BTN 事件)。 */
int device_pump(void *ctx, const body_session_cfg_t *cfg) {
    (void)ctx;
    esp_task_wdt_reset();
    sensors_poll(cfg);
    return 0;
}

/* A/B 转正:起板 15s 存活 → mark valid;此前重启自动回对面槽 */
static void confirm_valid_task(void *arg) {
    (void)arg;
    vTaskDelay(pdMS_TO_TICKS(15000));
    esp_ota_mark_app_valid_cancel_rollback();
    vTaskDelete(NULL);
}

#ifdef CONFIG_BODY_EE05_CLOUD_OTA
static bool ee05_cloud_healthy(void)
{
#ifdef EE05_OTA_LAB_REJECT_TRIAL
    // Private acceptance builds exercise rollback without changing Wi-Fi credentials.
    if (body_cloud_ota_is_trial())
        return false;
#endif
    return wifi_sta_online();
}
#endif

#ifdef EE05_PHONE_SDK
extern int ee05_mobile_program(int operation, char **args);

/* Preserve the user's normal startup choice and network mode for the original slot. */
static void mobile_start(void) {
    if (!gpio_get_level(BTN1_GPIO) && !gpio_get_level(BTN3_GPIO)) {
        unsigned held = 0;
        while (held < 30 && !gpio_get_level(BTN1_GPIO) && !gpio_get_level(BTN3_GPIO)) {
            vTaskDelay(pdMS_TO_TICKS(100));
            ++held;
        }
        const esp_partition_t *other = esp_ota_get_next_update_partition(NULL);
        esp_app_desc_t desc;
        esp_ota_img_states_t state;
        if (held == 30 && other && esp_ota_get_partition_description(other, &desc) == ESP_OK &&
            !strncmp(desc.project_name, "body_xiao_s3_ee05", sizeof desc.project_name) &&
            esp_ota_get_state_partition(other, &state) == ESP_OK && state == ESP_OTA_IMG_VALID &&
            esp_ota_set_boot_partition(other) == ESP_OK)
            esp_restart();
    }
    /* Do not call an unlinked SDK section. */
    if (strncmp(esp_app_get_description()->version, "0.5.36-l", 8) != 0)
        return;
    ee05_canvas_t canvas = {s_fb->px, LOGICAL_W, LOGICAL_H};
    char *args[] = {(char *)&canvas, NULL};
    ee05_mobile_program(EE05_START, args);
    app_submit(false);
}
#endif

void app_main(void) {
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
    /* Reaching the OTA worker also implies panel_init and sensors_init finished. */
    static const body_cloud_ota_config_t cloud = {
        .base_url = EE05_OTA_BASE,
        .certificate = EE05_OTA_CERTIFICATE,
        .authorization = "Bearer " EE05_OTA_TOKEN,
        .healthy = ee05_cloud_healthy,
        .manual = true,
    };
    body_cloud_ota_boot(&cloud);
#endif
    ESP_LOGW("body", "boot reset reason: %d", (int)esp_reset_reason());
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(panel_init());

    s_fb = body_fb_new(LOGICAL_W, LOGICAL_H);
    ESP_ERROR_CHECK(s_fb != NULL ? ESP_OK : ESP_FAIL);
    ESP_LOGI("body", "relay firmware build: %s %s", __DATE__, __TIME__);
    ESP_LOGI("body", "canvas %dx%d in %s", LOGICAL_W, LOGICAL_H,
             esp_ptr_external_ram(s_fb->px) ? "PSRAM" : "RAM");

    /* Preserve the bistable image until an app sends new canvas data. */
    sensors_init();
    while (ee05_reset_resume() != ESP_OK) {
        const ee05_menu_view_t failed = {.title = "RESET INCOMPLETE", .startup = -1,
            .hint = "B1 RETRY", .notice = "KEEP POWER CONNECTED"};
        ee05_app_render_menu(&failed, true);
        while (!gpio_get_level(BTN1_GPIO))
            vTaskDelay(pdMS_TO_TICKS(100));
        while (gpio_get_level(BTN1_GPIO))
            vTaskDelay(pdMS_TO_TICKS(100));
    }
    if (ee05_reset_completed()) {
        const ee05_menu_view_t reset = {.title = "RESET COMPLETE", .startup = -1,
            .hint = "USB READY   HOLD B2 FOR APPS"};
        ee05_app_render_menu(&reset, true);
    }
    ee05_apps_init();
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
    if (!body_cloud_ota_is_trial())
#endif
        xTaskCreatePinnedToCore(confirm_valid_task, "ab_ok", 3072, NULL, 3, NULL, 0);

    /* 单路激活(spec §4):只加载 NVS body/active_nerve 指定的通道 */
    char configured[16];
    const char *nerve = "serial";
    nvs_handle_t nh;
    if (nvs_open("body", NVS_READONLY, &nh) == ESP_OK) {
        size_t nl = sizeof configured;
        if (nvs_get_str(nh, "active_nerve", configured, &nl) == ESP_OK) {
            if (strcmp(configured, "wifi") == 0)
                nerve = "wifi";
            else if (strcmp(configured, "ap") == 0)
                nerve = "ap";
            else if (strcmp(configured, "ble") == 0)
                nerve = "ble";
        }
        nvs_close(nh);
    }
#ifdef EE05_PHONE_SDK
    bool maintenance = true; /* A standalone local build always keeps the USB recovery route. */
#else
    bool maintenance = gpio_get_level(BTN1_GPIO) == 0;
#endif
    uint8_t setup = phone_setup_boot(maintenance);
    if (setup) {
        g_nerve = setup == 2 ? "ap" : "ble";
        phone_setup_start(setup);
        wifi_phone_start(setup == 2);
        if (setup == 1 && !ble_link_start())
            esp_restart();
        return;
    }

    nerve = nerve_trial_boot(nerve, maintenance);
    /* 切换安全网:wifi 无凭据(误切/擦 NVS)绝不选 —— 选了=串口任务不起+TCP 不通=砖 */
    if (strcmp(nerve, "wifi") == 0 && !wifi_has_creds())
        nerve = "serial";
    if (maintenance)
        nerve = "serial";
    if (strcmp(nerve, "ble") == 0 && !ble_link_start()) {
        ESP_LOGW("body", "BLE unavailable; falling back to Wi-Fi or USB");
        nerve = wifi_has_creds() ? "wifi" : "serial";
    }
    g_nerve = nerve;
#ifdef EE05_PHONE_SDK
    mobile_start();
#else
    ee05_apps_resume(maintenance);
#endif
    sensors_start_buttons();
    if (strcmp(nerve, "serial") == 0)
        serial_link_start();
    else if (strcmp(nerve, "ble") != 0) {
        wifi_and_server_start(nerve);
        if (strcmp(nerve, "wifi") == 0)
            serial_link_start();
    }
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
    if (strcmp(nerve, "wifi") == 0 || body_cloud_ota_is_trial())
        body_cloud_ota_start();
#endif
    ESP_LOGI("body", "up; nerve: %s", nerve);
}
