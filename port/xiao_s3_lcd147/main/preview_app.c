#include "preview_app.h"

#include <errno.h>
#include <fcntl.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "board.h"
#include "button_route.h"
#include "esp_timer.h"
#include "camera_preview_wire.h"
#include "camera_jpeg.h"
#include "camera_pair_marker.h"
#include "network_onboarding.h"
#include "camera_pair_radio.h"
#include "camera_store.h"
#include "camera_share.h"
#include "qrcode.h"
#include "esp_log.h"
#include "esp_event.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_wifi.h"
#include "esp_wifi_ap_get_sta_list.h"
#include "esp_system.h"
#include "nvs.h"
#include "esp_elf.h"
#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "jpeg_decoder.h"
#include "lwip/sockets.h"
#include "panel.h"
#include "pointer_slot.h"
#include "preview_abi.h"
#include "recovery.h"
#include "touch.h"
#include "ui.h"

static esp_elf_t module;
static SemaphoreHandle_t lock, stopped, save_stopped;
static TaskHandle_t save_task;
static atomic_bool save_in_progress, save_shutdown;
static size_t save_size;
static uint8_t *save_jpeg, *queued_jpeg, *render_jpeg;
static uint16_t *preview_rgb;
static size_t queued_size;
static atomic_bool preview_valid;
static atomic_bool running, connected;
static atomic_uint received, decode_errors, presented, skipped;
static body_fb_t *canvas;
static uint8_t *jpeg;
static uint16_t *decoded;
static uint16_t *latest;
static bool fresh, fresh_preview;
static struct in_addr preview_address;
static char preview_token[BODY_PREVIEW_TOKEN_SIZE + 1];
extern const char *g_nerve;
static bool direct_pairing, ap_started;
static atomic_bool paired;
static atomic_bool gallery;
static bool zoomed, confirm_delete;
static atomic_bool chinese;

static const char *label(const char *en, const char *zh) {
    return atomic_load(&chinese) ? zh : en;
}
enum { PAIR_NO_ACTION, PAIR_REFRESH, PAIR_RESET, PAIR_SWITCH_LENS };
static atomic_int pair_action;
static atomic_bool pairing_screen;
static bool pair_loading, pair_high_contrast;
static const char *pair_message;
static TickType_t pair_deadline;
static esp_netif_t *camera_ap;
static char camera_ssid[BODY_CAMERA_PAIR_SSID_LEN + 1];
static atomic_bool mac_lens_mode;
static char mac_ssid[14], mac_token[BODY_PREVIEW_TOKEN_SIZE + 1];
static void stop_camera_ap(void);
enum { CAMERA_VIEW, CAMERA_SHARE, CAMERA_STANDBY };
enum { CAMERA_IDLE_MS = 30000 };
static atomic_int requested_mode, camera_mode;
static atomic_uint last_activity;
static bool share_url, backlight_dimmed;
static char share_ssid[16], share_password[17];

static void camera_activity(void) {
    atomic_store(&last_activity, xTaskGetTickCount());
}

bool preview_app_wake(void) {
    if (atomic_load(&requested_mode) != CAMERA_STANDBY)
        return false;
    camera_activity();
    atomic_store(&requested_mode, CAMERA_VIEW);
    return true;
}

static bool camera_pair_credentials(void) {
    uint8_t mac[6];
    if (esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP) != ESP_OK)
        return false;
    snprintf(camera_ssid, sizeof camera_ssid, "BODYCAM-%02X%02X", mac[4], mac[5]);
    nvs_handle_t handle;
    if (nvs_open("body_camera", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    size_t size = sizeof preview_token;
    esp_err_t result = nvs_get_str(handle, "secret", preview_token, &size);
    if (result == ESP_ERR_NVS_NOT_FOUND) {
        static const char hex[] = "0123456789ABCDEF";
        uint8_t secret[BODY_PREVIEW_TOKEN_SIZE / 2];
        esp_fill_random(secret, sizeof secret);
        for (size_t i = 0; i < sizeof secret; ++i) {
            preview_token[2 * i] = hex[secret[i] >> 4];
            preview_token[2 * i + 1] = hex[secret[i] & 15];
        }
        preview_token[BODY_PREVIEW_TOKEN_SIZE] = 0;
        result = nvs_set_str(handle, "secret", preview_token);
        if (result == ESP_OK)
            result = nvs_commit(handle);
    }
    uint8_t known = 0;
    nvs_get_u8(handle, "paired", &known);
    paired = known != 0;
    nvs_close(handle);
    return result == ESP_OK && strlen(preview_token) == BODY_PREVIEW_TOKEN_SIZE;
}

static bool ensure_camera_ap(void) {
    if (!camera_ap) {
        esp_err_t result = esp_netif_init();
        if (result != ESP_OK && result != ESP_ERR_INVALID_STATE)
            return false;
        result = esp_event_loop_create_default();
        if (result != ESP_OK && result != ESP_ERR_INVALID_STATE)
            return false;
        camera_ap = esp_netif_create_default_wifi_ap();
        wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
        if (!camera_ap)
            return false;
        if (esp_wifi_init(&init) != ESP_OK) {
            esp_netif_destroy_default_wifi(camera_ap);
            camera_ap = NULL;
            return false;
        }
    }
    return true;
}

static void load_mac_lens(void) {
    nvs_handle_t handle;
    if (nvs_open("camera_mac", NVS_READONLY, &handle) != ESP_OK)
        return;
    size_t ssid_size = sizeof mac_ssid, token_size = sizeof mac_token;
    uint8_t selected = 0;
    bool loaded = nvs_get_str(handle, "ssid", mac_ssid, &ssid_size) == ESP_OK &&
                  nvs_get_str(handle, "token", mac_token, &token_size) == ESP_OK &&
                  strlen(mac_token) == BODY_PREVIEW_TOKEN_SIZE;
    nvs_get_u8(handle, "selected", &selected);
    nvs_close(handle);
    atomic_store(&mac_lens_mode, loaded && selected);
    if (!loaded)
        mac_token[0] = 0;
}

static void save_mac_lens(bool selected) {
    nvs_handle_t handle;
    if (nvs_open("camera_mac", NVS_READWRITE, &handle) != ESP_OK)
        return;
    esp_err_t result = nvs_set_u8(handle, "selected", selected);
    if (selected && result == ESP_OK)
        result = nvs_set_str(handle, "ssid", mac_ssid);
    if (selected && result == ESP_OK)
        result = nvs_set_str(handle, "token", mac_token);
    if (result == ESP_OK)
        result = nvs_commit(handle);
    if (selected)
        atomic_store(&paired, result == ESP_OK);
    nvs_close(handle);
}

static bool start_mac_lens_ap(bool renew) {
    if (!ensure_camera_ap())
        return false;
    if (renew || !mac_token[0]) {
        uint8_t random[BODY_PREVIEW_TOKEN_SIZE / 2];
        static const char hex[] = "0123456789ABCDEF";
        esp_fill_random(random, sizeof random);
        for (unsigned i = 0; i < sizeof random; ++i) {
            mac_token[2 * i] = hex[random[i] >> 4];
            mac_token[2 * i + 1] = hex[random[i] & 15];
        }
        mac_token[BODY_PREVIEW_TOKEN_SIZE] = 0;
        snprintf(mac_ssid, sizeof mac_ssid, "BODYLENS-%02X%02X", random[0], random[1]);
    }
    memcpy(preview_token, mac_token, sizeof preview_token);
    wifi_config_t cfg = {.ap = {.channel = 6, .authmode = WIFI_AUTH_WPA2_PSK, .max_connection = 1}};
    memcpy(cfg.ap.ssid, mac_ssid, strlen(mac_ssid));
    memcpy(cfg.ap.password, mac_token, 24);
    if (esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK ||
        esp_wifi_set_mode(WIFI_MODE_AP) != ESP_OK ||
        esp_wifi_set_config(WIFI_IF_AP, &cfg) != ESP_OK || esp_wifi_start() != ESP_OK)
        return false;
    ap_started = true;
    esp_err_t dhcp = esp_netif_dhcps_start(camera_ap);
    if (dhcp != ESP_OK && dhcp != ESP_ERR_ESP_NETIF_DHCP_ALREADY_STARTED) {
        stop_camera_ap();
        return false;
    }
    return true;
}

static bool start_camera_ap(void) {
    if (atomic_load(&mac_lens_mode))
        return start_mac_lens_ap(false);
    if (strcmp(g_nerve, "serial") || !camera_pair_credentials() || !ensure_camera_ap())
        return false;
    wifi_config_t config = {
        .ap = {.channel = 6, .authmode = WIFI_AUTH_WPA2_PSK, .max_connection = 1},
    };
    memcpy(config.ap.ssid, camera_ssid, sizeof camera_ssid);
    memcpy(config.ap.password, preview_token, sizeof preview_token);
    if (esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK ||
        esp_wifi_set_mode(WIFI_MODE_AP) != ESP_OK ||
        esp_wifi_set_config(WIFI_IF_AP, &config) != ESP_OK ||
        esp_wifi_start() != ESP_OK)
        return false;
    esp_wifi_set_max_tx_power(BODY_CAMERA_DIRECT_TX_POWER);
    esp_netif_dhcps_stop(camera_ap);
    ap_started = true;
    if (!paired && !camera_radio_start(WIFI_IF_AP))
        return false;
    return true;
}

static bool start_share_ap(void) {
    if (strcmp(g_nerve, "serial") || !ensure_camera_ap())
        return false;
    uint32_t random[2];
    esp_fill_random(random, sizeof random);
    snprintf(share_ssid, sizeof share_ssid, "BODY-PHOTO-%04X", (unsigned)(random[0] & 0xffff));
    snprintf(share_password, sizeof share_password, "%08lX%08lX",
             (unsigned long)random[0], (unsigned long)random[1]);
    wifi_config_t cfg = {
        .ap = {.channel = 6, .authmode = WIFI_AUTH_WPA2_PSK, .max_connection = 1},
    };
    memcpy(cfg.ap.ssid, share_ssid, sizeof share_ssid);
    memcpy(cfg.ap.password, share_password, sizeof share_password);
    if (esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK ||
        esp_wifi_set_mode(WIFI_MODE_AP) != ESP_OK ||
        esp_wifi_set_config(WIFI_IF_AP, &cfg) != ESP_OK ||
        esp_wifi_start() != ESP_OK)
        return false;
    ap_started = true;
    esp_wifi_set_max_tx_power(78);
    esp_netif_dhcps_stop(camera_ap);
    esp_netif_dns_info_t dns = {.ip.type = ESP_IPADDR_TYPE_V4};
    dns.ip.u_addr.ip4.addr = inet_addr("192.168.4.1");
    esp_netif_set_dns_info(camera_ap, ESP_NETIF_DNS_MAIN, &dns);
    esp_err_t dhcp = esp_netif_dhcps_start(camera_ap);
    return dhcp == ESP_OK || dhcp == ESP_ERR_ESP_NETIF_DHCP_ALREADY_STARTED;
}

static void render_qr_to(body_fb_t *target, esp_qrcode_handle_t code) {
    int modules = esp_qrcode_get_size(code);
    int scale = 160 / (modules + 8);
    int x = (160 - modules * scale) / 2;
    int y = (LOGICAL_H - modules * scale) / 2;
    body_fb_fill(target, x - 4 * scale, y - 4 * scale, (modules + 8) * scale,
                 (modules + 8) * scale, 0xffff);
    for (int row = 0; row < modules; ++row)
        for (int col = 0; col < modules; ++col)
            if (esp_qrcode_get_module(code, col, row))
                body_fb_fill(target, x + col * scale, y + row * scale, scale, scale, 0);
}

static void render_share_qr(esp_qrcode_handle_t code) {
    render_qr_to(canvas, code);
}

static void render_pair_qr(esp_qrcode_handle_t code) {
    body_fb_t frame = {.w = LOGICAL_W, .h = LOGICAL_H, .px = latest};
    render_qr_to(&frame, code);
}

static void draw_share(void) {
    char payload[80];
    if (share_url)
        snprintf(payload, sizeof payload, "http://192.168.4.1/");
    else
        snprintf(payload, sizeof payload, "WIFI:T:WPA;S:%s;P:%s;;", share_ssid, share_password);
    body_fb_fill(canvas, 0, 0, LOGICAL_W, LOGICAL_H, body_rgb565(10, 20, 30));
    esp_qrcode_config_t qr = ESP_QRCODE_CONFIG_DEFAULT();
    qr.display_func = render_share_qr;
    qr.max_qrcode_version = 5;
    esp_qrcode_generate(&qr, payload);
    ui_app_label(canvas, 165, 5, label("PHONE ALBUM", "手机相册"), 0xffff);
    ui_app_label(canvas, 165, 64, share_url ? label("SCAN URL", "打开网页") :
                                             label("SCAN WI-FI", "加入热点"), 0xffff);
    ui_app_label(canvas, 165, 84, "192.168.4.1", 0xffff);
    ui_app_key_hint(canvas, true, share_url ? "WI-FI" : label("URL", "网址"),
                    label("BACK", "返回"), false, false);
    ui_app_key_hint(canvas, false, NULL, label("BACK", "返回"), false, false);
}

static void render_pair_marker(body_fb_t *frame) {
    static const uint8_t marker[9] = BODY_CAMERA_MARKER_CELLS;
    uint8_t mid = pair_high_contrast ? 105 : 75;
    uint8_t high = pair_high_contrast ? 198 : 142;
    const uint16_t levels[] = {0, body_rgb565(mid, mid, mid), body_rgb565(high, high, high)};
    const int cell = 42, x = (LOGICAL_W - 3 * cell) / 2, y = 9;
    for (int i = 0; i < 9; ++i)
        body_fb_fill(frame, x + i % 3 * cell, y + i / 3 * cell,
                     cell, cell, levels[marker[i]]);
}

static void show_pairing(void) {
    xSemaphoreTake(lock, portMAX_DELAY);
    atomic_store(&pairing_screen, true);
    memset(latest, 0, LOGICAL_W * LOGICAL_H * sizeof *latest);
    body_fb_t frame = {.w = LOGICAL_W, .h = LOGICAL_H, .px = latest};
    if (pair_loading) {
        ui_app_label(&frame, 52, 64, label("LOADING PREVIEW...", "正在连接"), 0xffff);
    } else if (!ap_started) {
        ui_app_label(&frame, 42, 64, label("PAIRING UNAVAILABLE", "无法配对"), 0xffff);
    } else if (atomic_load(&mac_lens_mode) && !paired) {
        char payload[64];
        snprintf(payload, sizeof payload, "BODYLENS1:%s:%s", mac_ssid, mac_token);
        esp_qrcode_config_t qr = ESP_QRCODE_CONFIG_DEFAULT();
        qr.display_func = render_pair_qr;
        qr.max_qrcode_version = 5;
        esp_qrcode_generate(&qr, payload);
        ui_app_label(&frame, 166, 74, "SCAN ON MAC", 0xffff);
    } else if (paired) {
        ui_app_label(&frame, 12, 64, label("LENS NOT DETECTED", "未找到镜头"), 0xffff);
    } else {
        render_pair_marker(&frame);
        ui_hwcheck_text(&frame, 225, 62, pair_high_contrast ? "B" : "A");
    }
    if (pair_message) {
        const char *status = !strcmp(pair_message, "PAIR TIMEOUT") ? "连接超时" :
                             !strcmp(pair_message, "RESET FAILED") ? "重置失败" : "配对失败";
        ui_app_label(&frame, 10, 135, label(pair_message, status), 0xffff);
    }
    fresh_preview = false;
    fresh = true;
    xSemaphoreGive(lock);
}

static bool erase_pairing(void) {
    nvs_handle_t handle;
    if (nvs_open("body_camera", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    bool ok = nvs_erase_all(handle) == ESP_OK && nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    return ok;
}

/* Called only by the preview worker. Return true to close any old socket. */
static bool service_pair_radio(void) {
    if (!direct_pairing)
        return false;
    TickType_t now = xTaskGetTickCount();
    int action = atomic_exchange(&pair_action, PAIR_NO_ACTION);
    if (action != PAIR_NO_ACTION) {
        pair_loading = false;
        pair_message = NULL;
        if (action == PAIR_SWITCH_LENS) {
            stop_camera_ap();
            bool mac = !atomic_load(&mac_lens_mode);
            atomic_store(&mac_lens_mode, mac);
            atomic_store(&gallery, false);
            if (mac) {
                atomic_store(&paired, false);
                start_mac_lens_ap(true);
            } else {
                save_mac_lens(false);
            }
        } else if (atomic_load(&mac_lens_mode) && action == PAIR_RESET) {
            stop_camera_ap();
            save_mac_lens(false);
            atomic_store(&paired, false);
            start_mac_lens_ap(true);
        } else if (action == PAIR_REFRESH) {
            pair_high_contrast = !pair_high_contrast;
        } else if (action == PAIR_RESET) {
            if (erase_pairing()) {
                stop_camera_ap();
                paired = false;
                atomic_store(&gallery, false);
            } else {
                pair_message = "RESET FAILED";
            }
        }
        if (!ap_started && !start_camera_ap())
            stop_camera_ap();
        camera_radio_clear_request();
        show_pairing();
        return true;
    }
    if (pair_loading && (int32_t)(now - pair_deadline) >= 0) {
        pair_loading = false;
        pair_message = "PAIR TIMEOUT";
        camera_radio_clear_request();
        show_pairing();
        return true;
    }
    if (!atomic_load(&mac_lens_mode) && !pair_loading && !paired && ap_started && camera_radio_receive_request()) {
        camera_radio_binding_t binding;
        memcpy(binding.ssid, camera_ssid, sizeof binding.ssid);
        memcpy(binding.token, preview_token, sizeof binding.token);
        pair_loading = true;
        pair_message = NULL;
        pair_deadline = now + pdMS_TO_TICKS(12000);
        show_pairing();
        if (!camera_radio_approve(&binding)) {
            pair_loading = false;
            pair_message = "PAIRING FAILED";
            show_pairing();
        }
    }
    return false;
}

static void remember_lens(void) {
    if (atomic_load(&mac_lens_mode)) {
        if (!paired)
            save_mac_lens(true);
        return;
    }
    nvs_handle_t handle;
    if (paired || nvs_open("body_camera", NVS_READWRITE, &handle) != ESP_OK)
        return;
    paired = nvs_set_u8(handle, "paired", 1) == ESP_OK && nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
}
static atomic_bool shutter_requested;
static camera_store_t photo_store;
static uint32_t last_photo;
static uint32_t selected_photo;
static bool touch_down;
static int touch_x, touch_y;
enum { GALLERY_NONE, GALLERY_TOGGLE, GALLERY_OLDER, GALLERY_NEWER,
       GALLERY_ZOOM, GALLERY_DELETE };
static atomic_int gallery_request;
enum { PHOTO_NONE, PHOTO_CAPTURE, PHOTO_SAVED, PHOTO_FAILED, PHOTO_NO_STORAGE, PHOTO_FULL };
enum { SET_PHOTO_QUALITY, SET_TIMER, SET_LANGUAGE, SET_FRAME_RATE, SET_PREVIEW_RES, SET_STILL_RES, SET_SHARE, SET_LIGHT, SET_LENS_MODE, SET_RESET_PAIRING, PHOTO_SETTING_COUNT };
static bool settings, locale_set, timer_enabled;
static unsigned setting, key_hint;
static bool key_held;
static int64_t shutter_due;
static bool controls_dirty;
enum { SIGNAL_UNAVAILABLE = INT8_MIN };
static atomic_int signal_dbm;
static atomic_bool low_frame_rate, preview_vga, still_vga;
static atomic_uint fixed_lens_size;
static atomic_bool lens_light_supported;
static atomic_uchar applied_light;
static atomic_int requested_light;
enum { VIEW_WIDTH = 232 };
static bool signal_live;
static unsigned signal_frames;
static TickType_t signal_sampled_at, signal_frame_at;

static atomic_bool photo_busy, photo_fine, notice_dirty;

static void load_controls(void) {
    nvs_handle_t handle;
    uint8_t value;
    timer_enabled = locale_set = chinese = false;
    atomic_store(&photo_fine, false);
    atomic_store(&low_frame_rate, false);
    atomic_store(&preview_vga, false);
    atomic_store(&still_vga, false);
    if (nvs_open("camera_ui", NVS_READONLY, &handle) != ESP_OK)
        return;
    if (nvs_get_u8(handle, "fine", &value) == ESP_OK)
        atomic_store(&photo_fine, value != 0);
    if (nvs_get_u8(handle, "preview_vga", &value) == ESP_OK)
        atomic_store(&preview_vga, value != 0);
    if (nvs_get_u8(handle, "still_vga", &value) == ESP_OK)
        atomic_store(&still_vga, value != 0);
    if (nvs_get_u8(handle, "low_fps", &value) == ESP_OK)
        atomic_store(&low_frame_rate, value != 0);
    if (nvs_get_u8(handle, "timer", &value) == ESP_OK)
        timer_enabled = value != 0;
    if (nvs_get_u8(handle, "chinese", &value) == ESP_OK) {
        chinese = value != 0;
        locale_set = true;
    }
    nvs_close(handle);
}

static void update_setting(void) {
    if (setting == SET_LENS_MODE) {
        if (direct_pairing && !strcmp(g_nerve, "serial")) {
            settings = false;
            atomic_store(&pair_action, PAIR_SWITCH_LENS);
        }
        return;
    }
    if (setting == SET_LIGHT) {
        if (atomic_load(&lens_light_supported)) {
            unsigned level = atomic_load(&applied_light);
            atomic_store(&requested_light, level >= 100 ? 0 : (level / 25 + 1) * 25);
        }
        return;
    }
    if (setting == SET_RESET_PAIRING) {
        if (direct_pairing) {
            settings = false;
            atomic_store(&pair_action, PAIR_RESET);
        }
        return;
    }
    if ((!direct_pairing || atomic_load(&mac_lens_mode) || atomic_load(&fixed_lens_size)) &&
        (setting == SET_PREVIEW_RES || setting == SET_STILL_RES))
        return;
    if (setting == SET_SHARE) {
        if (!strcmp(g_nerve, "serial")) {
            settings = false;
            share_url = false;
            atomic_store(&requested_mode, CAMERA_SHARE);
        }
        return;
    }
    nvs_handle_t handle;
    const char *const keys[] = {"fine", "timer", "chinese", "low_fps", "preview_vga", "still_vga"};
    const bool values[] = {!atomic_load(&photo_fine), !timer_enabled, !chinese, !atomic_load(&low_frame_rate),
                           !atomic_load(&preview_vga), !atomic_load(&still_vga)};
    if (nvs_open("camera_ui", NVS_READWRITE, &handle) != ESP_OK)
        return;
    bool saved = nvs_set_u8(handle, keys[setting], values[setting]) == ESP_OK &&
                 nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    if (!saved)
        return;
    switch (setting) {
        case SET_PHOTO_QUALITY: atomic_store(&photo_fine, values[setting]); break;
        case SET_TIMER: timer_enabled = values[setting]; break;
        case SET_LANGUAGE: chinese = values[setting]; locale_set = true; break;
        case SET_FRAME_RATE: atomic_store(&low_frame_rate, values[setting]); break;
        case SET_PREVIEW_RES: atomic_store(&preview_vga, values[setting]); break;
        case SET_STILL_RES: atomic_store(&still_vga, values[setting]); break;
    }
}
static atomic_int photo_notice;
static atomic_uint photo_notice_at;

static void show_photo_notice(int notice) {
    atomic_store(&photo_notice_at, xTaskGetTickCount());
    atomic_store(&photo_notice, notice);
    if (notice != PHOTO_CAPTURE)
        atomic_store(&photo_busy, false);
    atomic_store(&notice_dirty, true);
}

static void decode_preview(void) {
    xSemaphoreTake(lock, portMAX_DELAY);
    size_t size = queued_size;
    if (size) {
        uint8_t *swap = render_jpeg;
        render_jpeg = queued_jpeg;
        queued_jpeg = swap;
        queued_size = 0;
    }
    xSemaphoreGive(lock);
    if (!size || !atomic_load(&connected) || atomic_load(&gallery) ||
        atomic_load(&requested_mode) != CAMERA_VIEW)
        return;
    unsigned source_width, source_height;
    if (!body_camera_jpeg_size(render_jpeg, size, &source_width, &source_height) ||
        source_width > BODY_PREVIEW_VGA_WIDTH || source_height > BODY_PREVIEW_VGA_HEIGHT) {
        atomic_fetch_add(&decode_errors, 1);
        return;
    }
    const esp_jpeg_image_scale_t scale =
        source_width > BODY_PREVIEW_SOURCE_WIDTH || source_height > BODY_PREVIEW_SOURCE_HEIGHT
        ? JPEG_IMAGE_SCALE_1_2 : JPEG_IMAGE_SCALE_0;
    esp_jpeg_image_cfg_t cfg = {
        .indata = render_jpeg, .indata_size = size,
        .outbuf = (uint8_t *)preview_rgb,
        .outbuf_size = BODY_PREVIEW_SOURCE_WIDTH * BODY_PREVIEW_SOURCE_HEIGHT * 2,
        .out_format = JPEG_IMAGE_FORMAT_RGB565, .out_scale = scale,
    };
    esp_jpeg_image_output_t image;
    if (esp_jpeg_decode(&cfg, &image) != ESP_OK ||
        !image.width || !image.height || image.width > BODY_PREVIEW_SOURCE_WIDTH ||
        image.height > BODY_PREVIEW_SOURCE_HEIGHT) {
        atomic_fetch_add(&decode_errors, 1);
        return;
    }
    atomic_store(&preview_valid, true);

    xSemaphoreTake(lock, portMAX_DELAY);
    if (atomic_load(&connected) && !atomic_load(&gallery) &&
        atomic_load(&requested_mode) == CAMERA_VIEW) {
        if (fresh && fresh_preview)
            atomic_fetch_add(&skipped, 1);
        unsigned width = VIEW_WIDTH, height = width * image.height / image.width;
        if (height > LOGICAL_H) {
            height = LOGICAL_H;
            width = height * image.width / image.height;
        }
        memset(latest, 0, LOGICAL_W * LOGICAL_H * sizeof *latest);
        const unsigned left = (VIEW_WIDTH - width) / 2, top = (LOGICAL_H - height) / 2;
        for (unsigned y = 0; y < height; ++y) {
            unsigned sy = height > 1 ? y * (image.height - 1) / (height - 1) : 0;
            const uint16_t *src = preview_rgb + sy * image.width;
            uint16_t *dst = latest + (top + y) * LOGICAL_W + left;
            for (unsigned x = 0; x < width; ++x) {
                unsigned sx = width > 1 ? x * (image.width - 1) / (width - 1) : 0;
                dst[x] = src[sx];
            }
        }
        fresh_preview = true;
        fresh = true;
    }
    xSemaphoreGive(lock);
}

static void save_photo(void *unused) {
    (void)unused;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        if (atomic_load(&save_in_progress)) {
            esp_err_t result = last_photo < UINT32_MAX - 1 ?
                camera_store_save(&photo_store, last_photo + 1, save_jpeg, save_size) :
                ESP_ERR_INVALID_STATE;
            if (result == ESP_OK)
                ++last_photo;
            camera_activity();
            atomic_store(&save_in_progress, false);
            show_photo_notice(result == ESP_OK ? PHOTO_SAVED :
                             result == ESP_ERR_NO_MEM ? PHOTO_FULL : PHOTO_FAILED);
        }
        if (atomic_load(&save_shutdown))
            break;
        decode_preview();
    }
    xSemaphoreGive(save_stopped);
    vTaskDelete(NULL);
}

static void request_gallery(void) {
    if (atomic_load(&pairing_screen))
        atomic_store(&pair_action, PAIR_REFRESH);
    else
        atomic_store(&gallery_request, GALLERY_TOGGLE);
}

static void gallery_input(void) {
    if (settings || atomic_load(&camera_mode) == CAMERA_SHARE ||
        atomic_load(&photo_busy) || recovery_input_suspended()) {
        touch_down = false;
        return;
    }
    int x, y, phase;
    if (!touch_poll(&x, &y, &phase))
        return;
    if (phase == 0) {
        camera_activity();
        if (preview_app_wake())
            return;
        touch_down = true;
        touch_x = x;
        touch_y = y;
    } else if (phase == 2 && touch_down) {
        touch_down = false;
        int dx = x - touch_x;
        if (atomic_load(&pairing_screen)) {
            if (abs(dx) < 20 && abs(y - touch_y) < 20 &&
                y >= LOGICAL_H - 25 && touch_y >= LOGICAL_H - 25)
                atomic_store(&pair_action, x < LOGICAL_W / 2 ? PAIR_REFRESH : PAIR_RESET);
        } else if (dx > 35)
            atomic_store(&gallery_request, GALLERY_OLDER);
        else if (dx < -35)
            atomic_store(&gallery_request, GALLERY_NEWER);
        else if (abs(y - touch_y) < 20 && y >= LOGICAL_H - 25)
            atomic_store(&gallery_request, x < LOGICAL_W / 2 ? GALLERY_ZOOM : GALLERY_DELETE);
    }
}

static void render_gallery(int request) {
    uint32_t next;
    if (request == GALLERY_TOGGLE) {
        gallery = !gallery;
        selected_photo = last_photo;
        zoomed = confirm_delete = false;
    } else if (!gallery) {
        return;
    } else if (request == GALLERY_OLDER || request == GALLERY_NEWER) {
        if (camera_store_adjacent(&photo_store, selected_photo,
                                  request == GALLERY_NEWER, &next) == ESP_OK)
            selected_photo = next;
        zoomed = confirm_delete = false;
    } else if (request == GALLERY_ZOOM) {
        zoomed = !zoomed;
        confirm_delete = false;
    } else if (request == GALLERY_DELETE && selected_photo) {
        if (!confirm_delete) {
            confirm_delete = true;
        } else {
            if (camera_store_delete(&photo_store, selected_photo) == ESP_OK) {
                if (selected_photo == last_photo) {
                    last_photo = 0;
                    camera_store_adjacent(&photo_store, UINT32_MAX, false, &last_photo);
                }
                selected_photo = last_photo;
            }
            confirm_delete = false;
        }
    }

    size_t size;
    esp_jpeg_image_output_t image = {0};
    bool shown = gallery && selected_photo &&
                 camera_store_read(&photo_store, selected_photo, jpeg, BODY_PREVIEW_MAX_STILL, &size) == ESP_OK;
    if (shown) {
        esp_jpeg_image_cfg_t cfg = {
            .indata = jpeg, .indata_size = size, .outbuf = (uint8_t *)decoded,
            .outbuf_size = 400 * 300 * 2, .out_format = JPEG_IMAGE_FORMAT_RGB565,
            .out_scale = zoomed ? JPEG_IMAGE_SCALE_1_4 : JPEG_IMAGE_SCALE_1_8,
        };
        shown = esp_jpeg_decode(&cfg, &image) == ESP_OK;
    }
    xSemaphoreTake(lock, portMAX_DELAY);
    memset(latest, 0, LOGICAL_W * LOGICAL_H * sizeof *latest);
    body_fb_t frame = {.w = LOGICAL_W, .h = LOGICAL_H, .px = latest};
    if (shown) {
        int width = image.width < LOGICAL_W ? image.width : LOGICAL_W;
        int height = image.height < LOGICAL_H - 25 ? image.height : LOGICAL_H - 25;
        for (int y = 0; y < height; ++y)
            memcpy(latest + (y + (LOGICAL_H - 25 - height) / 2) * LOGICAL_W + (LOGICAL_W - width) / 2,
                   decoded + (y + (image.height - height) / 2) * image.width + (image.width - width) / 2,
                   width * sizeof *latest);
    } else if (gallery) {
        ui_app_label(&frame, 12, 52,
                     selected_photo ? label("PHOTO UNAVAILABLE", "照片无法打开") :
                                      label("NO PHOTOS", "暂无照片"), 0xffff);
    }
    fresh_preview = false;
    fresh = true;
    xSemaphoreGive(lock);
    if (!gallery && direct_pairing && !atomic_load(&connected))
        show_pairing();
}

static void service_gallery(void) {
    int request = atomic_exchange(&gallery_request, GALLERY_NONE);
    if (request != GALLERY_NONE)
        render_gallery(request);
}

bool preview_app_button(uint8_t key, bool held, bool system_chinese) {
    if (!locale_set)
        chinese = system_chinese;
    camera_activity();
    controls_dirty = true;
    const bool upper = key == LCD_BUTTON_USR2;
    if (atomic_load(&requested_mode) == CAMERA_SHARE) {
        if (held)
            atomic_store(&requested_mode, CAMERA_VIEW);
        else if (upper)
            share_url = !share_url;
        return false;
    }
    if (settings) {
        if (!held) {
            const unsigned step = upper ? PHOTO_SETTING_COUNT - 1 : 1;
            setting = (setting + step) % PHOTO_SETTING_COUNT;
            if (setting == SET_LIGHT && !atomic_load(&lens_light_supported))
                setting = (setting + step) % PHOTO_SETTING_COUNT;
        } else if (upper) {
            update_setting();
        } else {
            settings = false;
        }
        return false;
    }
    if (atomic_load(&photo_busy))
        return false;
    if (held) {
        if (!upper)
            return true;
        settings = true;
        setting = SET_PHOTO_QUALITY;
    } else if (upper) {
        request_gallery();
    } else if (!gallery && !atomic_load(&pairing_screen) && atomic_load(&connected) &&
               !atomic_exchange(&photo_busy, true)) {
        shutter_due = esp_timer_get_time() + (timer_enabled ? 3000000 : 0);
        show_photo_notice(PHOTO_CAPTURE);
    }
    return false;
}

void preview_app_hint(uint8_t key, bool held, bool system_chinese) {
    if (!locale_set && atomic_exchange(&chinese, system_chinese) != system_chinese)
        controls_dirty = true;
    if (key)
        camera_activity();
    if (key_hint != key || key_held != held) {
        key_hint = key;
        key_held = held;
        controls_dirty = true;
    }
}

static bool read_exact(int fd, void *buffer, size_t size, TickType_t since,
                       unsigned timeout_ms, bool header) {
    uint8_t *next = buffer;
    while (size && atomic_load(&running) && atomic_load(&requested_mode) == CAMERA_VIEW) {
        if (xTaskGetTickCount() - since >= pdMS_TO_TICKS(timeout_ms)) {
            printf("CAM LINK: %s timeout after %u ms\n", header ? "header" : "payload", timeout_ms);
            return false;
        }
        int got = recv(fd, next, size, 0);
        if (got > 0) {
            next += got;
            size -= got;
        } else if (got < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
            if (header) {
                if (service_pair_radio())
                    return false;
                service_gallery();
            }
        } else {
            printf("CAM LINK: receive %s errno=%d\n", got == 0 ? "peer closed" : "failed",
                   got == 0 ? 0 : errno);
            return false;
        }
    }
    return size == 0;
}

static void receive_frames(int fd) {
    xSemaphoreTake(lock, portMAX_DELAY);
    queued_size = 0;
    xSemaphoreGive(lock);
    atomic_store(&preview_valid, false);
    atomic_store(&fixed_lens_size, 0);
    atomic_store(&lens_light_supported, false);
    atomic_store(&requested_light, -1);
    atomic_store(&applied_light, 0);
    bool pending = false;
    bool rate_is_low = false, resolution_is_vga = false;
    TickType_t sent_at = 0;
    while (atomic_load(&running)) {
        if (atomic_exchange(&preview_valid, false) && direct_pairing) {
            remember_lens();
            pair_loading = false;
            pair_message = NULL;
            if (paired)
                camera_radio_stop();
        }
        if (service_pair_radio())
            break;
        service_gallery();
        if (pending && xTaskGetTickCount() - sent_at >= pdMS_TO_TICKS(BODY_PREVIEW_CAPTURE_MS)) {
            show_photo_notice(PHOTO_FAILED);
            break;
        }
        if (atomic_load(&requested_mode) != CAMERA_VIEW)
            break;
        const int light = atomic_exchange(&requested_light, -1);
        if (atomic_load(&lens_light_supported) && light >= 0) {
            const uint8_t command[] = {BODY_PREVIEW_SET_LIGHT, light};
            if (send(fd, command, sizeof command, 0) != sizeof command)
                break;
        }
        const bool want_vga = atomic_load(&preview_vga);
        if (direct_pairing && !atomic_load(&mac_lens_mode) && !pending && !atomic_load(&fixed_lens_size) && want_vga != resolution_is_vga) {
            const uint8_t command = want_vga ? BODY_PREVIEW_RES_VGA : BODY_PREVIEW_RES_QVGA;
            if (send(fd, &command, sizeof command, 0) != sizeof command)
                break;
            resolution_is_vga = want_vga;
        }
        const bool want_low_rate = atomic_load(&low_frame_rate);
        if (direct_pairing && !atomic_load(&mac_lens_mode) && !pending && want_low_rate != rate_is_low) {
            const uint8_t command = want_low_rate ? BODY_PREVIEW_RATE_LOW : BODY_PREVIEW_RATE_NORMAL;
            if (send(fd, &command, sizeof command, 0) != sizeof command)
                break;
            rate_is_low = want_low_rate;
        }
        if (atomic_exchange(&shutter_requested, false) && !pending) {
            if (photo_store.kind == CAMERA_STORE_UNAVAILABLE) {
                show_photo_notice(PHOTO_NO_STORAGE);
            } else {
                const bool fine = atomic_load(&photo_fine);
                const uint8_t command = direct_pairing && !atomic_load(&fixed_lens_size) &&
                    atomic_load(&still_vga)
                    ? (fine ? BODY_PREVIEW_SHUTTER_VGA_FINE : BODY_PREVIEW_SHUTTER_VGA)
                    : (fine ? BODY_PREVIEW_SHUTTER_FINE : BODY_PREVIEW_SHUTTER);
                if (send(fd, &command, sizeof command, 0) != sizeof command)
                    break;
                pending = true;
                sent_at = xTaskGetTickCount();
            }
        }
        uint32_t header;
        TickType_t frame_start = xTaskGetTickCount();
        if (!read_exact(fd, &header, sizeof header, pending ? sent_at : frame_start,
                        pending ? BODY_PREVIEW_CAPTURE_MS : BODY_PREVIEW_IDLE_MS, true)) {
            if (pending)
                show_photo_notice(PHOTO_FAILED);
            break;
        }
        uint32_t size = ntohl(header);
        if (size == BODY_PREVIEW_KEEPALIVE)
            continue;
        if ((size & 0xffffff00u) == BODY_PREVIEW_LIGHT_STATE) {
            atomic_store(&applied_light, size & 0xff);
            atomic_store(&notice_dirty, true);
            continue;
        }
        if (size == (BODY_PREVIEW_FIXED_LENS | BODY_PREVIEW_WATCHER_SIZE)) {
            atomic_store(&fixed_lens_size, BODY_PREVIEW_WATCHER_SIZE);
            atomic_store(&notice_dirty, true);
            continue;
        }
        if (size & BODY_PREVIEW_STILL_FLAG) {
            size &= ~BODY_PREVIEW_STILL_FLAG;
            if (!pending || size > BODY_PREVIEW_MAX_STILL)
                break;
            pending = false;
            if (!size) {
                show_photo_notice(PHOTO_FAILED);
                continue;
            }
            if (!read_exact(fd, save_jpeg, size, sent_at, BODY_PREVIEW_CAPTURE_MS, false))
                break;
            save_size = size;
            atomic_store(&save_in_progress, true);
            xTaskNotifyGive(save_task);
            continue;
        }
        if (size < 4 || size > BODY_PREVIEW_MAX_JPEG ||
            !read_exact(fd, jpeg, size, pending ? sent_at : frame_start,
                        pending ? BODY_PREVIEW_CAPTURE_MS : BODY_PREVIEW_IDLE_MS, false))
            break;
        if (!atomic_load(&lens_light_supported) && size >= 2 + BODY_PREVIEW_LIGHT_MARKER_SIZE) {
            bool queryable = !memcmp(jpeg + 2, BODY_PREVIEW_LIGHT_MARKER, BODY_PREVIEW_LIGHT_MARKER_SIZE);
            if (queryable || !memcmp(jpeg + 2, BODY_PREVIEW_LIGHT_MARKER_V1, BODY_PREVIEW_LIGHT_MARKER_SIZE)) {
                const uint8_t query = BODY_PREVIEW_QUERY_LIGHT;
                if (queryable && send(fd, &query, sizeof query, 0) != sizeof query)
                    break;
                atomic_store(&lens_light_supported, true);
                atomic_store(&notice_dirty, true);
            }
        }
        atomic_fetch_add(&received, 1);
        if (gallery)
            continue;
        xSemaphoreTake(lock, portMAX_DELAY);
        if (queued_size)
            atomic_fetch_add(&skipped, 1);
        memcpy(queued_jpeg, jpeg, size);
        queued_size = size;
        xSemaphoreGive(lock);
        xTaskNotifyGive(save_task);
    }
}

static void fetch(void *unused) {
    (void)unused;
    if (camera_store_open(&photo_store) != ESP_OK)
        ESP_LOGW("camera", "Photo storage could not be opened");
    last_photo = 0;
    camera_store_adjacent(&photo_store, UINT32_MAX, false, &last_photo);
    if (direct_pairing) {
        printf("PAIR lcd-app reset_reason=%d ap=%d paired=%d\n",
               esp_reset_reason(), ap_started, paired);
        fflush(stdout);
        show_pairing();
    }
    struct sockaddr_in peer = {.sin_family = AF_INET, .sin_port = htons(BODY_PREVIEW_PORT)};
    while (atomic_load(&running)) {
        int mode = atomic_load(&requested_mode);
        if (mode != atomic_load(&camera_mode)) {
            camera_share_stop();
            stop_camera_ap();
            if (mode == CAMERA_SHARE &&
                (!start_share_ap() || !camera_share_start(&photo_store, camera_activity))) {
                stop_camera_ap();
                mode = CAMERA_VIEW;
                atomic_store(&requested_mode, mode);
            }
            if (mode == CAMERA_VIEW && direct_pairing) {
                start_camera_ap();
                show_pairing();
            }
            if (mode != CAMERA_VIEW)
                atomic_store(&signal_dbm, SIGNAL_UNAVAILABLE);
            atomic_store(&camera_mode, mode);
            atomic_store(&notice_dirty, true);
        }
        if (mode != CAMERA_VIEW) {
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
        service_gallery();
        service_pair_radio();
        peer.sin_addr = preview_address;
        if (atomic_load(&mac_lens_mode)) {
            wifi_sta_list_t stations;
            wifi_sta_mac_ip_list_t addresses;
            if (!ap_started || esp_wifi_ap_get_sta_list(&stations) != ESP_OK ||
                stations.num != 1 || esp_wifi_ap_get_sta_list_with_ip(&stations, &addresses) != ESP_OK ||
                addresses.num != 1 || !addresses.sta[0].ip.addr) {
                vTaskDelay(pdMS_TO_TICKS(250));
                continue;
            }
            peer.sin_addr.s_addr = addresses.sta[0].ip.addr;
        }
        int fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (fd >= 0) {
            struct timeval receive_timeout = {.tv_usec = 250000};
            struct timeval timeout = {.tv_sec = 1};
            setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &receive_timeout, sizeof receive_timeout);
            setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
            /* Bound connect separately, to keep app handoff responsive. */
            int flags = fcntl(fd, F_GETFL, 0);
            if (flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0) {
                int result = connect(fd, (struct sockaddr *)&peer, sizeof peer);
                fd_set writable;
                FD_ZERO(&writable);
                FD_SET(fd, &writable);
                struct timeval wait = {.tv_usec = 750000};
                if (result == 0 || (errno == EINPROGRESS && select(fd + 1, NULL, &writable, NULL, &wait) > 0)) {
                    int error = 0;
                    socklen_t length = sizeof error;
                    if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &length) == 0 && !error &&
                        atomic_load(&running) && fcntl(fd, F_SETFL, flags) == 0 &&
                        send(fd, preview_token, BODY_PREVIEW_TOKEN_SIZE, 0) == BODY_PREVIEW_TOKEN_SIZE) {
                        atomic_store(&connected, true);
                        if (direct_pairing && !gallery && atomic_load(&pairing_screen) &&
                            !pair_loading && !pair_message) {
                            pair_loading = true;
                            pair_message = NULL;
                            pair_deadline = xTaskGetTickCount() + pdMS_TO_TICKS(12000);
                            show_pairing();
                        }
                        receive_frames(fd);
                        if (direct_pairing && atomic_load(&requested_mode) != CAMERA_VIEW) {
                            const uint8_t standby = BODY_PREVIEW_STANDBY;
                            send(fd, &standby, sizeof standby, 0);
                        }
                        atomic_store(&lens_light_supported, false);
                        atomic_store(&connected, false);
                        atomic_store(&shutter_requested, false);
                        if (atomic_load(&photo_busy) && !atomic_load(&save_in_progress))
                            show_photo_notice(PHOTO_FAILED);
                        if (direct_pairing && !gallery && atomic_load(&running) &&
                            atomic_load(&requested_mode) == CAMERA_VIEW)
                            show_pairing();
                    }
                }
            }
            close(fd);
        }
        if (atomic_load(&running))
            vTaskDelay(pdMS_TO_TICKS(150));
    }
    camera_share_stop();
    xSemaphoreGive(stopped);
    vTaskDelete(NULL);
}

static void sample_signal(void) {
    TickType_t now = xTaskGetTickCount();
    const unsigned frames = atomic_load(&received);
    if (frames != signal_frames) {
        signal_frames = frames;
        signal_frame_at = now;
    }
    const bool live = signal_frames && atomic_load(&connected) &&
                      now - signal_frame_at < pdMS_TO_TICKS(2000);
    if (live != signal_live) {
        signal_live = live;
        controls_dirty = true;
    }
    if (!direct_pairing || now - signal_sampled_at < pdMS_TO_TICKS(1000))
        return;
    signal_sampled_at = now;
    wifi_sta_list_t stations;
    const int rssi = esp_wifi_ap_get_sta_list(&stations) == ESP_OK && stations.num == 1
                      ? stations.sta[0].rssi : SIGNAL_UNAVAILABLE;
    if (rssi != signal_dbm) {
        signal_dbm = rssi;
        controls_dirty = true;
    }
}

static void draw_signal(void) {
    const uint16_t muted = body_rgb565(145, 166, 181);
    const uint16_t active_color = signal_live ? body_rgb565(105, 240, 152) :
                                               body_rgb565(255, 195, 90);
    body_fb_fill(canvas, VIEW_WIDTH, 0, LOGICAL_W - VIEW_WIDTH, 20, body_rgb565(10, 20, 30));
    if (signal_dbm == SIGNAL_UNAVAILABLE) {
        const char *status = signal_live ? label("LIVE", "取景") :
                             direct_pairing ? label("NO WI-FI", "未连接") :
                                              label("WAIT VIDEO", "稍候");
        ui_app_label(canvas, VIEW_WIDTH + 4, 2, status, signal_live ? active_color : muted);
        return;
    }
    char status[32];
    snprintf(status, sizeof status, "%d DBM", signal_dbm);
    ui_app_label(canvas, VIEW_WIDTH + 4, 2, status, active_color);
    ui_app_label(canvas, VIEW_WIDTH + 4, 70,
                 signal_live ? label("LIVE", "取景") : label("WAIT", "稍候"), active_color);
    const int levels[] = {-85, -75, -67, -55};
    for (unsigned i = 0; i < sizeof levels / sizeof levels[0]; ++i) {
        int height = 4 + 3 * i;
        body_fb_fill(canvas, 292 + 6 * i, 16 - height, 4, height,
                     signal_dbm >= levels[i] ? active_color : body_rgb565(54, 72, 87));
    }
}

static void draw_controls(void) {
    const uint16_t ink = body_rgb565(235, 240, 248);
    const uint16_t green = body_rgb565(105, 240, 152);
    const bool pairing = atomic_load(&pairing_screen);
    const char *upper = pairing ? label("CODE", "切换") :
                        gallery ? label("VIEW", "取景") : label("ALBUM", "相册");
    const char *lower = pairing || gallery ? NULL : label("PHOTO", "拍照");
    const char *upper_hold = label("MENU", "菜单");
    const char *lower_hold = label("EXIT", "退出");
    if (settings) {
        char light_value[8];
        unsigned intensity = atomic_load(&applied_light);
        snprintf(light_value, sizeof light_value, "%u%%", intensity);
        const char *const names[] = {label("PHOTO QUALITY", "照片画质"),
                                    label("TIMER", "定时"),
                                    label("LANGUAGE", "语言"),
                                    label("VIDEO FPS", "图传帧率"),
                                    label("VIDEO SIZE", "取景分辨率"),
                                    label("PHOTO SIZE", "照片分辨率"),
                                    label("SHARE PHOTOS", "传到手机"),
                                    label("FILL LIGHT", "补光"),
                                    label("PAIR MAC", "配对 Mac"),
                                    label("RESET WI-FI", "重置 Wi-Fi")};
        const char *const values[] = {atomic_load(&photo_fine) ? label("FINE", "精细") :
                                     label("STANDARD", "标准"),
                                     timer_enabled ? label("3 SEC", "3 秒") : label("OFF", "关闭"),
                                     chinese ? "中文" : "English",
                                     atomic_load(&low_frame_rate) ? "5 FPS" : "10 FPS",
                                     !direct_pairing || atomic_load(&mac_lens_mode) ? "AUTO" :
                                         atomic_load(&fixed_lens_size) ? "416X416" :
                                         atomic_load(&preview_vga) ? "640X480" : "320X240",
                                     !direct_pairing || atomic_load(&mac_lens_mode) ? "AUTO" :
                                         atomic_load(&fixed_lens_size) ? "416X416" :
                                         atomic_load(&still_vga) ? "640X480" : "1600X1200",
                                     !strcmp(g_nerve, "serial") ? label("OPEN", "打开") : "USB ONLY",
                                     !atomic_load(&lens_light_supported) ? "--" :
                                         intensity == BODY_PREVIEW_LIGHT_UNAVAILABLE ? label("BUSY", "忙") : light_value,
                                     atomic_load(&mac_lens_mode) ? label("EMBEDDED", "切回镜头") : label("SCAN", "扫码"),
                                     direct_pairing ? label("UNPAIR", "重新配对") : label("USB ONLY", "USB 模式")};
        body_fb_fill(canvas, 0, 0, LOGICAL_W, LOGICAL_H, body_rgb565(10, 20, 30));
        ui_app_label(canvas, 12, 12, label("CAMERA MENU", "相机菜单"), ink);
        unsigned first = setting < 5 ? 0 : setting - 4;
        for (unsigned i = first, row = 0; i < PHOTO_SETTING_COUNT && row < 5; ++i) {
            if (i == SET_LIGHT && !atomic_load(&lens_light_supported))
                continue;
            int y = 40 + row++ * 24;
            if (i == setting)
                body_fb_fill(canvas, 6, y - 4, 218, 24, body_rgb565(26, 48, 63));
            ui_app_label(canvas, 12, y, names[i], i == setting ? green : ink);
            ui_app_label(canvas, 132, y, values[i], ink);
        }
        upper = label("UP", "上项");
        lower = label("DOWN", "下项");
        upper_hold = setting == SET_RESET_PAIRING && direct_pairing ? label("RESET", "重置") :
                     label("CHANGE", "切换");
        lower_hold = label("BACK", "返回");
    } else {
        body_fb_fill(canvas, 232, 22, LOGICAL_W - 232, 34, 0);
        body_fb_fill(canvas, 232, 112, LOGICAL_W - 232, 34, 0);
        if (pairing) {
            ui_app_label(canvas, 224, 151, label("TAP RESET", "点按重置"), ink);
        } else if (gallery) {
            body_fb_fill(canvas, 0, 0, 168, 18, 0);
            ui_app_label(canvas, 8, 2, label("SWIPE LEFT OR RIGHT", "左右滑动"), ink);
            ui_app_label(canvas, 8, LOGICAL_H - 18,
                         zoomed ? label("ZOOM -", "缩小") : label("ZOOM +", "放大"), ink);
            ui_app_label(canvas, 168, LOGICAL_H - 18,
                         confirm_delete ? label("CONFIRM DELETE", "确认删除") :
                                          label("DELETE", "删除"), ink);
        }
    }
    ui_app_key_hint(canvas, true, upper, upper_hold, key_hint == LCD_BUTTON_USR2, key_held);
    ui_app_key_hint(canvas, false, lower, lower_hold, key_hint == LCD_BUTTON_USR1, key_held);
}

static void present(void) {
    static int displayed_notice, displayed_seconds;
    const int mode = atomic_load(&camera_mode);
    if (mode == CAMERA_STANDBY)
        return;
    if (mode == CAMERA_SHARE) {
        if (controls_dirty || atomic_exchange(&notice_dirty, false)) {
            controls_dirty = false;
            draw_share();
            panel_flush_rect(canvas, 0, 0, LOGICAL_W, LOGICAL_H);
        }
        return;
    }
    const int notice = atomic_load(&photo_notice);
    const int toast = notice == PHOTO_CAPTURE ||
                      xTaskGetTickCount() - atomic_load(&photo_notice_at) < pdMS_TO_TICKS(2200)
                      ? notice : PHOTO_NONE;
    const int64_t remaining = shutter_due ? shutter_due - esp_timer_get_time() : 0;
    const int seconds = remaining > 0 ? (remaining + 999999) / 1000000 : 0;
    if (xSemaphoreTake(lock, 0) != pdTRUE)
        return;
    bool new_frame = fresh;
    bool is_preview = fresh_preview;
    bool redraw = new_frame || controls_dirty || atomic_exchange(&notice_dirty, false) ||
                  toast != displayed_notice || seconds != displayed_seconds;
    if (redraw) {
        memcpy(canvas->px, latest, LOGICAL_W * LOGICAL_H * sizeof *latest);
        fresh = false;
        controls_dirty = false;
        displayed_notice = toast;
        displayed_seconds = seconds;
        if (is_preview)
            atomic_store(&pairing_screen, false);
    }
    xSemaphoreGive(lock);
    if (!redraw)
        return;
    draw_controls();
    if (!settings && !gallery)
        draw_signal();
    if (!settings && !gallery && toast != PHOTO_NONE) {
        const char *const notices[] = {
            [PHOTO_CAPTURE] = label("CAPTURING", "正在拍照"),
            [PHOTO_SAVED] = label("SAVED", "已保存"),
            [PHOTO_FAILED] = label("SHOT FAILED", "拍照失败"),
            [PHOTO_NO_STORAGE] = label("NO STORAGE", "无存储"),
            [PHOTO_FULL] = label("FULL", "存储已满"),
        };
        char countdown[12];
        snprintf(countdown, sizeof countdown, "%d", seconds);
        body_fb_fill(canvas, VIEW_WIDTH, 91, LOGICAL_W - VIEW_WIDTH, 19, 0);
        ui_app_label(canvas, VIEW_WIDTH, 93, seconds ? countdown : notices[toast],
                     body_rgb565(235, 240, 248));
    }
    panel_flush_rect(canvas, 0, 0, LOGICAL_W, LOGICAL_H);
    if (new_frame && is_preview && !settings)
        atomic_fetch_add(&presented, 1);
}

static bool configure(const char *host, const char *token) {
    char selected_host[16], selected_token[33];
    if (!strcmp(g_nerve, "wifi") && network_onboarding_lens(selected_host, selected_token)) {
        host = selected_host;
        token = selected_token;
    }
    direct_pairing = host && !host[0] && token && !token[0];
    if (direct_pairing) {
        load_mac_lens();
        atomic_store(&paired, atomic_load(&mac_lens_mode));
        return start_camera_ap() && inet_aton(BODY_CAMERA_LENS_IP, &preview_address);
    }
    if (!host || !token || strlen(token) != BODY_PREVIEW_TOKEN_SIZE ||
        !inet_aton(host, &preview_address))
        return false;
    memcpy(preview_token, token, sizeof preview_token);
    return true;
}

static void stop_camera_ap(void) {
    if (ap_started) {
        camera_radio_stop();
        esp_wifi_deauth_sta(0);
        esp_wifi_stop();
        ap_started = false;
    }
}

static preview_io_t io = {.configure = configure, .present = present};

static void free_buffers(void) {
    free(jpeg);
    free(decoded);
    free(latest);
    free(save_jpeg);
    free(queued_jpeg);
    free(render_jpeg);
    free(preview_rgb);
    save_jpeg = queued_jpeg = render_jpeg = NULL;
    preview_rgb = NULL;
    jpeg = NULL;
    decoded = latest = NULL;
}

bool preview_app_start(body_fb_t *fb) {
    uint8_t *image;
    size_t size;
    if (!pointer_slot_read(PREVIEW_APP, &image, &size))
        return false;
    if (esp_elf_init(&module)) {
        free(image);
        return false;
    }
    int ret = esp_elf_relocate(&module, image, size);
    free(image);
    if (!lock)
        lock = xSemaphoreCreateMutex();
    if (!stopped)
        stopped = xSemaphoreCreateBinary();
    if (!save_stopped)
        save_stopped = xSemaphoreCreateBinary();
    save_jpeg = heap_caps_malloc(BODY_PREVIEW_MAX_STILL, MALLOC_CAP_SPIRAM);
    queued_jpeg = heap_caps_malloc(BODY_PREVIEW_MAX_JPEG, MALLOC_CAP_SPIRAM);
    render_jpeg = heap_caps_malloc(BODY_PREVIEW_MAX_JPEG, MALLOC_CAP_SPIRAM);
    preview_rgb = heap_caps_malloc(BODY_PREVIEW_SOURCE_WIDTH * BODY_PREVIEW_SOURCE_HEIGHT *
                                  sizeof *preview_rgb, MALLOC_CAP_SPIRAM);
    queued_size = 0;
    atomic_store(&preview_valid, false);
    jpeg = heap_caps_malloc(BODY_PREVIEW_MAX_STILL, MALLOC_CAP_SPIRAM);
    decoded = heap_caps_malloc(400 * 300 * 2, MALLOC_CAP_SPIRAM);
    latest = heap_caps_malloc(LOGICAL_W * LOGICAL_H * 2, MALLOC_CAP_SPIRAM);
    char *args[] = {(char *)&io, NULL};
    canvas = fb;
    fresh = fresh_preview = false;
    gallery = zoomed = confirm_delete = touch_down = false;
    atomic_store(&gallery_request, GALLERY_NONE);
    atomic_store(&photo_notice, PHOTO_NONE);
    atomic_store(&photo_busy, false);
    atomic_store(&save_in_progress, false);
    settings = false;
    shutter_due = 0;
    key_hint = 0;
    key_held = false;
    controls_dirty = false;
    atomic_store(&requested_mode, CAMERA_VIEW);
    atomic_store(&camera_mode, CAMERA_VIEW);
    camera_activity();
    backlight_dimmed = false;
    signal_dbm = SIGNAL_UNAVAILABLE;
    atomic_store(&fixed_lens_size, 0);
    atomic_store(&lens_light_supported, false);
    signal_live = false;
    signal_frames = 0;
    signal_sampled_at = xTaskGetTickCount() - pdMS_TO_TICKS(1000);
    signal_frame_at = 0;
    load_controls();
    if (latest)
        memset(latest, 0, LOGICAL_W * LOGICAL_H * sizeof *latest);
    atomic_store(&pair_action, PAIR_NO_ACTION);
    atomic_store(&mac_lens_mode, false);
    mac_token[0] = 0;
    atomic_store(&pairing_screen, false);
    pair_loading = false;
    pair_high_contrast = false;
    pair_message = NULL;
    atomic_store(&received, 0);
    atomic_store(&decode_errors, 0);
    atomic_store(&presented, 0);
    atomic_store(&skipped, 0);
    atomic_store(&running, true);
    atomic_store(&save_shutdown, false);
    save_task = NULL;
    if (ret || !lock || !stopped || !save_stopped || !save_jpeg || !jpeg || !decoded || !latest ||
        !queued_jpeg || !render_jpeg || !preview_rgb ||
        esp_elf_request(&module, 0, PREVIEW_START, args) ||
        xTaskCreate(save_photo, "cam_render", 6144, NULL, 3, &save_task) != pdPASS ||
        xTaskCreate(fetch, "cam_preview", 6144, NULL, 4, NULL) != pdPASS) {
        atomic_store(&running, false);
        if (save_task) {
            atomic_store(&save_shutdown, true);
            xTaskNotifyGive(save_task);
            xSemaphoreTake(save_stopped, portMAX_DELAY);
        }
        stop_camera_ap();
        free_buffers();
        esp_elf_deinit(&module);
        return false;
    }
    return true;
}

void preview_app_tick(body_fb_t *fb) {
    (void)fb;
    if (shutter_due && esp_timer_get_time() >= shutter_due) {
        shutter_due = 0;
        if (atomic_load(&photo_busy))
            atomic_store(&shutter_requested, true);
    }
    const bool waiting_for_lens = direct_pairing && !atomic_load(&paired) &&
                                  atomic_load(&pairing_screen) &&
                                  atomic_load(&requested_mode) == CAMERA_VIEW && !atomic_load(&gallery);
    if (!waiting_for_lens && !atomic_load(&photo_busy) &&
        xTaskGetTickCount() - atomic_load(&last_activity) >= pdMS_TO_TICKS(CAMERA_IDLE_MS))
        atomic_store(&requested_mode, CAMERA_STANDBY);
    const bool asleep = atomic_load(&camera_mode) == CAMERA_STANDBY;
    if (backlight_dimmed != asleep) {
        backlight_dimmed = asleep;
        panel_backlight(!asleep);
    }
    if (atomic_load(&camera_mode) == CAMERA_VIEW)
        sample_signal();
    gallery_input();
    char *args[] = {(char *)&io, NULL};
    esp_elf_request(&module, 0, PREVIEW_TICK, args);
}

void preview_app_stop(void) {
    atomic_store(&running, false);
    xSemaphoreTake(stopped, portMAX_DELAY);
    atomic_store(&save_shutdown, true);
    xTaskNotifyGive(save_task);
    xSemaphoreTake(save_stopped, portMAX_DELAY);
    stop_camera_ap();
    if (backlight_dimmed)
        panel_backlight(true);
    free_buffers();
    esp_elf_deinit(&module);
}


void preview_app_link_stats(uint32_t values[5]) {
    values[0] = (uint32_t)(atomic_load(&signal_dbm) + 128) |
                (uint32_t)atomic_load(&camera_mode) << 8;
    values[1] = atomic_load(&connected);
    values[2] = atomic_load(&received);
    values[3] = atomic_load(&presented);
    values[4] = atomic_load(&low_frame_rate) ? BODY_PREVIEW_FPS_LOW : BODY_PREVIEW_FPS_NORMAL;
}

void preview_app_stats(uint32_t values[5]) {
    values[0] = atomic_load(&connected);
    values[1] = atomic_load(&received);
    values[2] = atomic_load(&presented);
    values[3] = atomic_load(&decode_errors);
    values[4] = atomic_load(&skipped);
}
