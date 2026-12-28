#include "home_voice.h"

#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "bsp_audio.h"
#include "bsp_battery.h"
#include "bsp_io_expander.h"
#include "bsp_pins.h"
#include "watcher_app.h"
#include "watcher_face.h"
#include "voice.h"
#include "vision.h"
#include "watcher_display.h"
#include "standby.h"
#include "peripherals.h"
#include "cJSON.h"
#include "esp_event.h"
#include "esp_app_desc.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_crt_bundle.h"
#include "esp_http_server.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"

#if CONFIG_BODY_WATCHER_REMOTE_OTA
#include "watcher_ota_deployment.h"
#endif

#define BASE BODY_HOME_AI_BASE
#define TTS_MAX (24000 * 2 * 30)
#define TEXT_MAX 8192

typedef struct {
    char ssid[33];
    char password[65];
    char key[129];
} settings_t;

static settings_t settings;
static atomic_bool online;
static atomic_bool display_ready;
static atomic_bool saved;
static atomic_bool retry_saved;
static atomic_bool saved_wifi_available;
static atomic_int phase; // 0 boot, 1 setup, 2 Wi-Fi, 3 ready
static bool voice_request_failed;
static bool voice_auth_failed; // Used by the voice worker for one request chain.
static atomic_int voice_stage; // 0 idle, 1 recording, 2 STT, 3 chat, 4 TTS, 5 playing, 6 done, 7 failed
static char setup_password[13];

static atomic_int mouth_level;
static portMUX_TYPE caption_lock = portMUX_INITIALIZER_UNLOCKED;
static char subtitle[512];
static unsigned subtitle_revision;

static void set_subtitle(const char *text)
{
    portENTER_CRITICAL(&caption_lock);
    size_t length = strnlen(text, sizeof subtitle - 1);
    if (length == sizeof subtitle - 1)
        while (length && ((uint8_t)text[length] & 0xc0) == 0x80)
            --length;
    memcpy(subtitle, text, length);
    subtitle[length] = 0;
    ++subtitle_revision;
    portEXIT_CRITICAL(&caption_lock);
}

static const char setup_page[] =
    "<!doctype html><html lang=zh><meta charset=utf-8>"
    "<meta name=viewport content='width=device-width, initial-scale=1'>"
    "<title>Watcher 配网</title><h1>Watcher 配网</h1>"
    "<form id=f><p><label>Wi-Fi 名称 <input name=ssid maxlength=32></label>"
    "<p><label>Wi-Fi 密码 <input name=password type=password maxlength=64></label>"
    "<p><label>AI API Key <input name=key type=password maxlength=128 required></label>"
    "<p><button>保存并连接</button></form><p><button id=retry type=button>用已保存的 Wi-Fi 重连</button><p id=result role=status></p>"
    "<p>只更新 Key：Wi-Fi 名称和密码留空。</p>"
    "<script>f.onsubmit=async(e)=>{e.preventDefault();f.querySelector('button').disabled=true;"
    "try{let r=await fetch('/setup',{method:'POST',headers:{'Content-Type':'application/json'},"
    "body:JSON.stringify(Object.fromEntries(new FormData(f)))});result.textContent=await r.text()}"
    "catch{result.textContent='连接已断开，请查看 Watcher'}"
    "finally{f.querySelector('button').disabled=false}};"
    "retry.onclick=async()=>{let r=await fetch('/reconnect',{method:'POST'});result.textContent=await r.text()};"
    "</script></html>";

static esp_err_t page(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_send(req, setup_page, HTTPD_RESP_USE_STRLEN);
}

static bool field(const cJSON *root, const char *name, char *dest, size_t capacity, size_t min)
{
    const char *value = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(root, name));
    if (!value || strlen(value) < min || strlen(value) >= capacity)
        return false;
    memcpy(dest, value, strlen(value) + 1);
    return true;
}

static esp_err_t persist_settings(const settings_t *next)
{
    nvs_handle_t handle;
    esp_err_t error = nvs_open("watcher-voice", NVS_READWRITE, &handle);
    if (error == ESP_OK) {
        error = nvs_set_blob(handle, "settings", next, sizeof *next);
        if (error == ESP_OK)
            error = nvs_commit(handle);
        nvs_close(handle);
    }
    return error;
}

static esp_err_t save_setup(httpd_req_t *req)
{
    if (req->content_len == 0 || req->content_len > 2048)
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid request length");
    char *body = malloc(req->content_len + 1);
    if (!body)
        return httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Out of memory");
    size_t used = 0;
    while (used < req->content_len) {
        int got = httpd_req_recv(req, body + used, req->content_len - used);
        if (got <= 0) {
            free(body);
            return ESP_FAIL;
        }
        used += got;
    }
    body[used] = 0;
    cJSON *json = cJSON_Parse(body);
    memset(body, 0, used);
    free(body);
    settings_t next = {0};
    bool valid = field(json, "ssid", next.ssid, sizeof next.ssid, 0) &&
                 field(json, "password", next.password, sizeof next.password, 0) &&
                 field(json, "key", next.key, sizeof next.key, 1) &&
                 !strpbrk(next.key, " \t\r\n");
    if (valid && !next.ssid[0]) {
        valid = !next.password[0] && atomic_load(&saved_wifi_available);
        if (valid) {
            memcpy(next.ssid, settings.ssid, sizeof next.ssid);
            memcpy(next.password, settings.password, sizeof next.password);
        }
    }
    valid = valid && (!next.password[0] || strlen(next.password) >= 8);
    cJSON_Delete(json);
    if (!valid)
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid Wi-Fi credentials or API key");
    if (atomic_load(&saved))
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Reboot already scheduled");
    esp_err_t error = persist_settings(&next);
    memset(&next, 0, sizeof next);
    if (error != ESP_OK)
        return httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Could not save settings");
    httpd_resp_set_type(req, "text/plain; charset=utf-8");
    esp_err_t result = httpd_resp_sendstr(req, "已保存，Watcher 会重启并连接 Wi-Fi。");
    atomic_store(&saved, true);
    return result;
}

bool watcher_home_wifi_retry_saved(void)
{
    if (atomic_load(&phase) != 1 || !atomic_load(&saved_wifi_available))
        return false;
    atomic_store(&retry_saved, true);
    return true;
}

static esp_err_t retry_setup(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/plain; charset=utf-8");
    if (!atomic_load(&saved_wifi_available))
        return httpd_resp_sendstr(req, "还没有保存的 Wi-Fi。");
    esp_err_t result = httpd_resp_sendstr(req, "正在尝试连接已保存的 Wi-Fi。");
    watcher_home_wifi_retry_saved();
    return result;
}

static void wifi_event(void *arg, esp_event_base_t base, int32_t id, void *event)
{
    if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP)
        atomic_store(&online, true);
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED)
        atomic_store(&online, false);
}

static void network_worker(void *arg)
{
    bool force_setup = arg != NULL;
    nvs_handle_t handle;
    bool configured = false;
    if (nvs_open("watcher-voice", NVS_READONLY, &handle) == ESP_OK) {
        size_t size = sizeof settings;
        configured = nvs_get_blob(handle, "settings", &settings, &size) == ESP_OK &&
                     size == sizeof settings && settings.ssid[0] && settings.key[0];
        nvs_close(handle);
    }
    atomic_store(&saved_wifi_available, configured);
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    init.nvs_enable = false;
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_event, NULL));
    if (configured && !force_setup) {
        atomic_store(&phase, 2);
        esp_netif_create_default_wifi_sta();
        wifi_config_t station = {0};
        memcpy(station.sta.ssid, settings.ssid, strlen(settings.ssid));
        memcpy(station.sta.password, settings.password, strlen(settings.password));
        station.sta.threshold.authmode = settings.password[0] ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &station));
        ESP_ERROR_CHECK(esp_wifi_start());
        ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_MIN_MODEM));
        for (unsigned attempt = 0; attempt < 6; ++attempt) {
            esp_wifi_connect();
            for (unsigned second = 0; second < 5; ++second) {
                vTaskDelay(pdMS_TO_TICKS(1000));
                if (watcher_home_voice_online())
                    break;
            }
            if (watcher_home_voice_online()) {
                atomic_store(&phase, 3);
                while (watcher_home_voice_online())
                    vTaskDelay(pdMS_TO_TICKS(1000));
                atomic_store(&phase, 2);
                attempt = 0;
            }
        }
        ESP_ERROR_CHECK(esp_wifi_stop());
    }
    esp_netif_create_default_wifi_ap();
    wifi_config_t ap = {
        .ap = {.ssid = "Watcher-Setup", .max_connection = 1, .authmode = WIFI_AUTH_WPA2_PSK},
    };
    snprintf(setup_password, sizeof setup_password, "%08lx", (unsigned long)esp_random());
    memcpy(ap.ap.password, setup_password, strlen(setup_password));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap));
    ESP_ERROR_CHECK(esp_wifi_start());
    httpd_handle_t server;
    httpd_config_t http = HTTPD_DEFAULT_CONFIG();
    http.stack_size = 6144;
    ESP_ERROR_CHECK(httpd_start(&server, &http));
    const httpd_uri_t get = {.uri = "/", .method = HTTP_GET, .handler = page};
    const httpd_uri_t post = {.uri = "/setup", .method = HTTP_POST, .handler = save_setup};
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &get));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &post));
    const httpd_uri_t retry = {.uri = "/reconnect", .method = HTTP_POST, .handler = retry_setup};
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &retry));
    atomic_store(&phase, 1);
    TickType_t idle_since = xTaskGetTickCount();
    while (!atomic_load(&saved) && !atomic_load(&retry_saved)) {
        if (configured && !force_setup) {
            wifi_sta_list_t clients;
            if (esp_wifi_ap_get_sta_list(&clients) != ESP_OK || clients.num)
                idle_since = xTaskGetTickCount();
            else if (xTaskGetTickCount() - idle_since >= pdMS_TO_TICKS(60000))
                break;
        }
        vTaskDelay(pdMS_TO_TICKS(200));
    }
    vTaskDelay(pdMS_TO_TICKS(1500));
    esp_restart();
}

static int battery_percent(void)
{
    uint16_t mv;
    if (bsp_battery_init() != ESP_OK || !bsp_battery_is_present() ||
        bsp_battery_get_voltage_mv(&mv) != ESP_OK)
        return -1;
    // The ADC measures cell voltage, so percentage is a coarse estimate.
    if (mv >= 4180)
        return 100;
    if (mv <= 3420)
        return 0;
    return (mv - 3420) * 100 / 760;
}

static int wifi_bars(void)
{
    wifi_ap_record_t ap;
    if (!watcher_home_voice_online() || esp_wifi_sta_get_ap_info(&ap) != ESP_OK)
        return 0;
    return ap.rssi >= -58 ? 4 : ap.rssi >= -69 ? 3 : ap.rssi >= -81 ? 2 : 1;
}

// Local menu and face run on the session task.
static int menu;
static bool menu_editing, firmware_back;
static TickType_t face_tapped;
static bool tap_reaction, touch_tracking, volume_feedback;
static int touch_gaze;
static TickType_t volume_changed;
static atomic_bool stop_speech;

void watcher_home_touch_track(unsigned x, unsigned y, bool active)
{
    if (!active) {
        touch_tracking = false;
        return;
    }
    if (!tap_reaction && !touch_tracking)
        return;
    touch_tracking = true;
    touch_gaze = ((int)x - 206) / 9;
    if (touch_gaze < -8)
        touch_gaze = -8;
    if (touch_gaze > 8)
        touch_gaze = 8;
    (void)y;
}

void watcher_home_volume_feedback(void)
{
    volume_feedback = true;
    volume_changed = xTaskGetTickCount();
}

bool watcher_home_stop_speech(void)
{
    if (atomic_load(&voice_stage) != 5)
        return false;
    atomic_store(&stop_speech, true);
    return true;
}

bool watcher_home_cancel_reply(void)
{
    int stage = atomic_load(&voice_stage);
    if (stage < 2 || stage > 5)
        return false;
    atomic_store(&stop_speech, true);
    return true;
}

bool watcher_home_menu_open(void)
{
    return menu != WATCHER_MENU_CLOSED && !watcher_app_owns(WATCHER_APP_DISPLAY);
}

#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
static bool firmware_busy(body_cloud_ota_state_t state)
{
    return state == BODY_CLOUD_CHECKING || state == BODY_CLOUD_DOWNLOADING ||
           state == BODY_CLOUD_VERIFYING || state == BODY_CLOUD_RESTARTING;
}
#endif

void watcher_home_menu_close(void)
{
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    if (menu == WATCHER_MENU_FIRMWARE) {
        body_cloud_ota_snapshot_t ota;
        body_cloud_ota_snapshot(&ota);
        if (!firmware_busy(ota.state))
            menu = WATCHER_MENU_FIRMWARE_ENTRY;
        return;
    }
#endif
    if (menu_editing)
        menu_editing = false;
    else
        menu = WATCHER_MENU_CLOSED;
}

static void menu_activate(void)
{
    switch (menu) {
    case WATCHER_MENU_VOLUME:
    case WATCHER_MENU_BRIGHTNESS:
        menu_editing = !menu_editing;
        break;
    case WATCHER_MENU_NETWORK:
        watcher_home_wifi_retry_saved();
        break;
    case WATCHER_MENU_CAMERA:
        watcher_vision_follow(!watcher_vision_following());
        break;
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    case WATCHER_MENU_FIRMWARE_ENTRY:
        menu = WATCHER_MENU_FIRMWARE;
        firmware_back = false;
        break;
    case WATCHER_MENU_FIRMWARE: {
        body_cloud_ota_snapshot_t ota;
        body_cloud_ota_snapshot(&ota);
        if (firmware_busy(ota.state))
            break;
        if (firmware_back)
            watcher_home_menu_close();
        else if (ota.state == BODY_CLOUD_AVAILABLE)
            body_cloud_ota_apply();
        else
            body_cloud_ota_check();
        break;
    }
#endif
    case WATCHER_MENU_BACK:
        watcher_home_menu_close();
        break;
    }
}

void watcher_home_button_short(void)
{
    if (watcher_app_owns(WATCHER_APP_DISPLAY))
        return;
    if (menu)
        menu_activate();
    else if (!watcher_home_cancel_reply() && !watcher_home_wifi_retry_saved())
        menu = WATCHER_MENU_VOLUME;
}

static void adjust_setting(int delta)
{
    if (menu == WATCHER_MENU_VOLUME)
        watcher_volume_turn(delta);
    else if (menu == WATCHER_MENU_BRIGHTNESS)
        watcher_brightness_turn(delta);
}

bool watcher_home_touch(unsigned x, unsigned y)
{
    if (watcher_app_owns(WATCHER_APP_DISPLAY))
        return false;
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    if (menu == WATCHER_MENU_FIRMWARE) {
        if (x >= 103 && x < 309 && y >= 226 && y < 266) {
            firmware_back = false;
            menu_activate();
        } else if (x >= 153 && x < 259 && y >= 310 && y < 346) {
            firmware_back = true;
            menu_activate();
        }
        return true;
    }
    if (menu && x >= 93 && x < 319 && y >= 326 && y < 360) {
        menu = WATCHER_MENU_FIRMWARE_ENTRY;
        menu_editing = false;
        menu_activate();
        return true;
    }
    const unsigned back_y = 365;
#else
    const unsigned back_y = 324;
#endif
    if (x >= 80 && x < 332 && y >= 50 && y < 100) {
        if (menu)
            watcher_home_menu_close();
        else
            menu = WATCHER_MENU_VOLUME;
        return true;
    }
    if (!menu) {
        if (atomic_load(&phase) < 2 || x < 101 || x > 311 || y < 101 || y > 265)
            return false;
        face_tapped = xTaskGetTickCount();
        tap_reaction = true;
        return true;
    }
    if (x >= 153 && x < 259 && y >= back_y && y < back_y + 32) {
        menu_editing = false;
        menu = WATCHER_MENU_BACK;
        menu_activate();
    } else if (x >= 78 && x < 334 && y >= 122 && y < 322 && (y - 122) % 52 < 44) {
        int row = WATCHER_MENU_VOLUME + (y - 122) / 52;
        if (row != menu)
            menu_editing = false;
        menu = row;
        if (menu <= WATCHER_MENU_BRIGHTNESS && x >= 246)
            adjust_setting(x < 289 ? -1 : 1);
        else
            menu_activate();
    }
    return true;
}

bool watcher_home_menu_turn(int delta)
{
    if (!watcher_home_menu_open())
        return false;
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    if (menu == WATCHER_MENU_FIRMWARE) {
        body_cloud_ota_snapshot_t ota;
        body_cloud_ota_snapshot(&ota);
        if (!firmware_busy(ota.state))
            firmware_back = delta > 0;
        return true;
    }
#endif
    if (menu_editing)
        adjust_setting(delta);
    else {
        int row = menu + delta;
#ifndef CONFIG_BODY_WATCHER_REMOTE_OTA
        if (menu <= WATCHER_MENU_CAMERA && row >= WATCHER_MENU_FIRMWARE_ENTRY)
            ++row;
        else if (menu == WATCHER_MENU_BACK && row <= WATCHER_MENU_FIRMWARE_ENTRY)
            --row;
#endif
        menu = row < WATCHER_MENU_VOLUME ? WATCHER_MENU_VOLUME :
               row > WATCHER_MENU_BACK ? WATCHER_MENU_BACK : row;
    }
    return true;
}

static int move_toward(int value, int goal, int step)
{
    if (value < goal)
        return goal - value < step ? goal : value + step;
    if (value > goal)
        return value - goal < step ? goal : value - step;
    return value;
}

void watcher_home_voice_pump(void)
{
    static TickType_t last_frame, last_battery, last_wifi, caption_start;
    static bool first = true;
    static int battery = -1, wifi, previous_phase = -1;
    static unsigned caption_version;
    static int ear_motion, thought, jaw, gaze, breathe, previous_stage;
    static TickType_t blink_due, blink_start, twitch_due, twitch_start, thinking_start;
    static bool blinking, twitching;
    TickType_t now = xTaskGetTickCount();
    if (!first && now - last_frame < pdMS_TO_TICKS(48))
        return;
    if (watcher_app_owns(WATCHER_APP_DISPLAY)) {
        menu = WATCHER_MENU_CLOSED;
        menu_editing = false;
        atomic_store(&display_ready, false);
        return;
    }
    last_frame = now;
    int mode = atomic_load(&phase);
    int stage = atomic_load(&voice_stage);
    bool phase_changed = mode != previous_phase;
    if (first || now - last_battery >= pdMS_TO_TICKS(8000)) {
        battery = battery_percent();
        last_battery = now;
    }
    if (first || phase_changed || now - last_wifi >= pdMS_TO_TICKS(3000)) {
        wifi = wifi_bars();
        last_wifi = now;
    }
    char caption[sizeof subtitle];
    portENTER_CRITICAL(&caption_lock);
    unsigned revision = subtitle_revision;
    memcpy(caption, subtitle, sizeof caption);
    portEXIT_CRITICAL(&caption_lock);
    bool cancelling = stage >= 2 && stage <= 5 && atomic_load(&stop_speech);
    if (cancelling)
        strlcpy(caption, "正在取消，请稍候", sizeof caption);
    revision = (revision << 1) | cancelling;
    if (caption_version != revision) {
        caption_version = revision;
        caption_start = now;
    }
    if (tap_reaction && now - face_tapped >= pdMS_TO_TICKS(650))
        tap_reaction = false;
    if (volume_feedback && now - volume_changed >= pdMS_TO_TICKS(1300))
        volume_feedback = false;
    bool ears_up = mode == 3 && watcher_voice_hears_sound();
    bool thinking = stage >= 2 && stage <= 4;
    bool idle = stage == 0 || stage == 6;
    if (first) {
        blink_due = now + pdMS_TO_TICKS(1500);
        twitch_due = now + pdMS_TO_TICKS(3000);
    }
    if (stage == 2 && previous_stage != 2)
        thinking_start = now;
    if (mode == 3 && (stage == 6 && previous_stage == 5))
        blink_due = now;
    if (!blinking && idle && mode == 3 && (int32_t)(now - blink_due) >= 0) {
        blink_start = now;
        blinking = true;
    }
    int blink = 0;
    if (blinking) {
        unsigned frame = (now - blink_start) / pdMS_TO_TICKS(48);
        static const int blink_pose[] = {1, 3, 3, 1};
        if (frame < sizeof blink_pose / sizeof *blink_pose)
            blink = blink_pose[frame];
        else {
            blinking = false;
            blink_due = now + pdMS_TO_TICKS(3200 + esp_random() % 2900);
        }
    }
    if (tap_reaction && now - face_tapped < pdMS_TO_TICKS(230))
        blink = 3;
    if (!twitching && idle && mode == 3 && (int32_t)(now - twitch_due) >= 0) {
        twitch_start = now;
        twitching = true;
    }
    if (twitching && (!idle || now - twitch_start >= pdMS_TO_TICKS(180))) {
        twitching = false;
        twitch_due = now + pdMS_TO_TICKS(6000 + esp_random() % 6000);
    }
    bool thinking_long = thinking && now - thinking_start >= pdMS_TO_TICKS(1400);
    int gaze_goal = touch_tracking ? touch_gaze : watcher_vision_gaze();
    if (thinking_long && !touch_tracking)
        gaze_goal = -3;
    gaze = move_toward(gaze, gaze_goal, touch_tracking ? 2 : 1);
    int ear_goal = stage == 1 || (ears_up && idle) ? 8 : tap_reaction ? 7 : twitching ? 3 : 0;
    ear_motion = move_toward(ear_motion, ear_goal, ear_goal ? 3 : 2);
    thought = move_toward(thought, thinking && (ear_motion <= 4 || tap_reaction) ? 8 : 0, stage == 5 ? 4 : 2);
    int jaw_goal = stage == 5 ? atomic_load(&mouth_level) * 2 : 0;
    jaw = move_toward(jaw, jaw_goal, jaw_goal >= jaw ? 8 : 4);
    unsigned cycle = now / pdMS_TO_TICKS(800) % 6;
    static const int breathing_pose[] = {0, 0, 1, 2, 2, 1};
    bool resting = mode == 3 && (stage == 0 || stage == 6) && !ear_motion && !jaw;
    int nod = tap_reaction && now - face_tapped < pdMS_TO_TICKS(210) ? 4 : 0;
    breathe = move_toward(breathe, nod ? nod : resting ? breathing_pose[cycle] : 0, 1);
    watcher_face_t view = {
        .phase = mode, .stage = stage, .volume = watcher_volume_level(),
        .battery = battery, .wifi = wifi, .menu = menu, .menu_editing = menu_editing,
        .firmware_back = firmware_back,
        .brightness = watcher_display_brightness(),
        .saved_wifi = atomic_load(&saved_wifi_available),
        .ears_up = ears_up, .ear_motion = ear_motion, .thought = thought, .blink = blink, .breathe = breathe, .mouth = jaw,
        .petting = tap_reaction, .gaze = gaze, .volume_overlay = volume_feedback,
        .camera_enabled = watcher_vision_following(),
        .caption_revision = revision, .caption = caption,
        .page = (now - caption_start) / pdMS_TO_TICKS(4200) % 4,
        .setup_code = mode == 1 ? setup_password : "",
    };
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    view.firmware_enabled = true;
    view.firmware_version = esp_app_get_description()->version;
    if (menu == WATCHER_MENU_FIRMWARE)
        body_cloud_ota_snapshot(&view.ota);
#endif
    atomic_store(&display_ready, watcher_face_draw(&view));
    first = false;
    previous_phase = mode;
    previous_stage = stage;
}

void watcher_home_voice_status(uint8_t out[3])
{
    out[0] = atomic_load(&phase);
    out[1] = watcher_home_voice_online();
    out[2] = atomic_load(&voice_stage);
}

void watcher_home_voice_recording(void)
{
    set_subtitle("");
    atomic_store(&voice_stage, 1);
}

extern const uint8_t bark_start[] asm("_binary_watcher_bark_pcm_start");
extern const uint8_t bark_end[] asm("_binary_watcher_bark_pcm_end");

static void play_failure_bark(void)
{
    esp_codec_dev_handle_t speaker = bsp_audio_get_speaker();
    if (!speaker)
        return;
    int16_t block[512];
    size_t length = bark_end - bark_start;
    for (size_t offset = 0; offset < length; offset += sizeof block) {
        size_t bytes = length - offset < sizeof block ? length - offset : sizeof block;
        memcpy(block, bark_start + offset, bytes);
        if (esp_codec_dev_write(speaker, block, bytes) != ESP_CODEC_DEV_OK)
            return;
    }
}

void watcher_home_voice_audio_error(bool microphone)
{
    set_subtitle(microphone ? "麦克风读取失败，请重试" : "扬声器未就绪");
    atomic_store(&voice_stage, 7);
    if (microphone)
        play_failure_bark();
}

bool watcher_home_voice_online(void)
{
    return atomic_load(&online);
}

void watcher_home_voice_start(void)
{
    int level = 1;
    bsp_io_expander_get_level(BSP_EXP_PIN_KNOB_BTN, &level);
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(xTaskCreate(network_worker, "home_wifi", 6144, level == 0 && !watcher_standby_button_wake() ? (void *)1 : NULL, 4, NULL)
                    == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
}

typedef struct { const void *data; size_t size; } part_t;

static bool voice_time_left(esp_http_client_handle_t client, int64_t deadline)
{
    int64_t ms = (deadline - esp_timer_get_time()) / 1000;
    return !atomic_load(&stop_speech) && watcher_home_voice_online() && ms > 0 &&
           esp_http_client_set_timeout_ms(client, ms < 6500 ? (int)ms : 6500) == ESP_OK;
}

static int request(const char *url, const char *type, const part_t *parts, size_t count,
                   uint8_t *out, size_t capacity)
{
    const esp_http_client_config_t cfg = {
        .url = url, .method = HTTP_METHOD_POST, .timeout_ms = 6500,
#if CONFIG_MBEDTLS_CERTIFICATE_BUNDLE
        .crt_bundle_attach = esp_crt_bundle_attach,
#endif
        .disable_auto_redirect = true, .buffer_size = 4096, .buffer_size_tx = 2048,
    };
    int64_t deadline = esp_timer_get_time() + 15000000;
    voice_request_failed = true;
    if (atomic_load(&stop_speech))
        return -1;
    esp_http_client_handle_t client = esp_http_client_init(&cfg);
    if (!client)
        return -1;
    char auth[sizeof settings.key + 8];
    snprintf(auth, sizeof auth, "Bearer %s", settings.key);
    size_t bytes = 0;
    for (size_t i = 0; i < count; ++i)
        bytes += parts[i].size;
    int result = -1;
    if (esp_http_client_set_header(client, "Authorization", auth) != ESP_OK ||
        esp_http_client_set_header(client, "Content-Type", type) != ESP_OK ||
        esp_http_client_open(client, bytes) != ESP_OK)
        goto done;
    for (size_t i = 0; i < count; ++i) {
        const char *data = parts[i].data;
        size_t remaining = parts[i].size;
        while (remaining) {
            if (!voice_time_left(client, deadline))
                goto done;
            int written = esp_http_client_write(client, data, remaining > 2048 ? 2048 : remaining);
            if (written <= 0)
                goto done;
            data += written;
            remaining -= written;
        }
    }
    if (!voice_time_left(client, deadline) || esp_http_client_fetch_headers(client) < 0)
        goto done;
    int status = esp_http_client_get_status_code(client);
    if (status == 401 || status == 403)
        voice_auth_failed = true;
    if (status != 200)
        goto done;
    size_t used = 0;
    while (used < capacity) {
        if (!voice_time_left(client, deadline))
            goto done;
        int read = esp_http_client_read(client, (char *)out + used, capacity - used);
        if (read < 0)
            goto done;
        if (!read)
            break;
        used += read;
    }
    if (esp_http_client_is_complete_data_received(client)) {
        result = used;
        voice_request_failed = false;
    }
done:
    esp_http_client_cleanup(client);
    return result;
}

#if CONFIG_BODY_WATCHER_REMOTE_OTA
static bool refresh_voice_key(void)
{
    const esp_http_client_config_t cfg = {
        .url = WATCHER_OTA_BASE "/voice-key", .cert_pem = WATCHER_OTA_CERTIFICATE,
        .timeout_ms = 6500, .disable_auto_redirect = true,
    };
    esp_http_client_handle_t client = esp_http_client_init(&cfg);
    if (!client)
        return false;

    settings_t next = settings;
    bool updated = false;
    if (esp_http_client_set_header(client, "Authorization", "Bearer " WATCHER_OTA_TOKEN) == ESP_OK &&
        esp_http_client_open(client, 0) == ESP_OK) {
        int64_t length = esp_http_client_fetch_headers(client);
        if (esp_http_client_get_status_code(client) == 200 && length > 0 && length < (int64_t)sizeof next.key &&
            esp_http_client_read_response(client, next.key, (int)length) == length) {
            next.key[length] = 0;
            if (strlen(next.key) == (size_t)length && !strpbrk(next.key, " \t\r\n") &&
                strcmp(settings.key, next.key) && persist_settings(&next) == ESP_OK) {
                memcpy(settings.key, next.key, sizeof settings.key);
                updated = true;
            }
        }
    }
    esp_http_client_cleanup(client);
    memset(&next, 0, sizeof next);
    return updated;
}
#endif

static void put32(uint8_t *out, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i)
        out[i] = value >> (8 * i);
}

static const char *transcribe(const uint8_t *pcm, size_t size, uint8_t *out, cJSON **json)
{
    uint8_t header[44] = {
        'R','I','F','F',0,0,0,0,'W','A','V','E','f','m','t',' ',16,0,0,0,
        1,0,1,0,0x80,0x3e,0,0,0x00,0x7d,0,0,2,0,16,0,'d','a','t','a',
    };
    put32(header + 4, size + 36);
    put32(header + 40, size);
    char boundary[32];
    snprintf(boundary, sizeof boundary, "watcher-%08lx%08lx",
             (unsigned long)esp_random(), (unsigned long)esp_random());
    char first[256], last[40], type[72];
    snprintf(first, sizeof first,
             "--%s\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-1\r\n"
             "--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"voice.wav\"\r\n"
             "Content-Type: audio/wav\r\n\r\n", boundary, boundary);
    snprintf(last, sizeof last, "\r\n--%s--\r\n", boundary);
    snprintf(type, sizeof type, "multipart/form-data; boundary=%s", boundary);
    part_t parts[] = {{first, strlen(first)}, {header, sizeof header}, {pcm, size}, {last, strlen(last)}};
    int length = request(BASE "audio/transcriptions", type, parts, 4, out, TEXT_MAX - 1);
    if (length < 0)
        return NULL;
    out[length] = 0;
    *json = cJSON_Parse((char *)out);
    return cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(*json, "text"));
}

static int request_json(const char *url, cJSON *json, uint8_t *out, size_t size)
{
    char *body = cJSON_PrintUnformatted(json);
    if (!body)
        return -1;
    part_t part = {body, strlen(body)};
    int length = request(url, "application/json", &part, 1, out, size);
    cJSON_free(body);
    return length;
}

static void message(cJSON *messages, const char *role, const char *text)
{
    cJSON *entry = cJSON_CreateObject();
    if (entry) {
        cJSON_AddStringToObject(entry, "role", role);
        cJSON_AddStringToObject(entry, "content", text);
        if (!cJSON_AddItemToArray(messages, entry))
            cJSON_Delete(entry);
    }
}

static char *chat(const char *text, uint8_t *out)
{
    static char *previous_question;
    static char *previous_answer;
    cJSON *req = cJSON_CreateObject();
    cJSON *messages = cJSON_AddArrayToObject(req, "messages");
    cJSON_AddStringToObject(req, "model", "qwen3.5-2b");
    cJSON_AddNumberToObject(req, "max_tokens", 160);
    message(messages, "system", "用用户的语言简短回答，中文最多三十字，适合直接朗读。");
    if (previous_question && previous_answer) {
        message(messages, "user", previous_question);
        message(messages, "assistant", previous_answer);
    }
    message(messages, "user", text);
    int length = request_json(BASE "chat/completions", req, out, TEXT_MAX - 1);
    cJSON_Delete(req);
    if (length < 0)
        return NULL;
    out[length] = 0;
    cJSON *response = cJSON_Parse((char *)out);
    const cJSON *choice = cJSON_GetArrayItem(cJSON_GetObjectItemCaseSensitive(response, "choices"), 0);
    const char *content = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(
        cJSON_GetObjectItemCaseSensitive(choice, "message"), "content"));
    char *answer = content && *content ? strdup(content) : NULL;
    cJSON_Delete(response);
    if (answer) {
        free(previous_question);
        free(previous_answer);
        previous_question = strdup(text);
        previous_answer = strdup(answer);
    }
    return answer;
}

static bool speak(const char *text)
{
    // Kokoro returns signed 16-bit LE, 24 kHz, mono PCM.
    size_t capacity = TTS_MAX;
    int16_t *samples = heap_caps_malloc(capacity, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!samples)
        return false;
    cJSON *json = cJSON_CreateObject();
    cJSON_AddStringToObject(json, "model", "kokoro");
    cJSON_AddStringToObject(json, "input", text);
    cJSON_AddStringToObject(json, "response_format", "pcm");
    int got = request_json(BASE "audio/speech", json, (uint8_t *)samples, capacity);
    cJSON_Delete(json);
    // Convert each three source samples to two 16 kHz samples with a weighted mean.
    size_t out = 0;
    for (int i = 0; got > 0 && i + 2 < got / 2; i += 3) {
        int16_t a = samples[i], b = samples[i + 1], c = samples[i + 2];
        samples[out++] = (2 * a + b) / 3;
        samples[out++] = (b + 2 * c) / 3;
    }
    esp_codec_dev_handle_t speaker = bsp_audio_get_speaker();
    bool played = speaker && out;
    if (played && !atomic_load(&stop_speech))
        atomic_store(&voice_stage, 5);
    for (size_t offset = 0; played && offset < out && !atomic_load(&stop_speech); offset += 512) {
        size_t span = out - offset > 512 ? 512 : out - offset;
        unsigned sum = 0;
        for (size_t i = 0; i < span; ++i)
            sum += abs(samples[offset + i]);
        unsigned level = sum / span / 410;
        atomic_store(&mouth_level, level > 6 ? 6 : level);
        if (esp_codec_dev_write(speaker, samples + offset, span * 2) != ESP_CODEC_DEV_OK)
            played = false;
    }
    atomic_store(&mouth_level, 0);
    free(samples);
    return played;
}

void watcher_home_voice_reply(uint8_t *pcm, size_t size)
{
    bool played = false;
    voice_auth_failed = false;
    voice_request_failed = false;
    wifi_ps_type_t prior_ps;
    bool restore_ps = false;
    uint8_t *out = size >= 6400 && watcher_home_voice_online() ? malloc(TEXT_MAX) : NULL;
    if (out) {
        restore_ps = esp_wifi_get_ps(&prior_ps) == ESP_OK && prior_ps != WIFI_PS_NONE &&
                     esp_wifi_set_ps(WIFI_PS_NONE) == ESP_OK;
        atomic_store(&voice_stage, 2);
        cJSON *json = NULL;
        const char *text = transcribe(pcm, size, out, &json);
#if CONFIG_BODY_WATCHER_REMOTE_OTA
        if (!atomic_load(&stop_speech) && voice_auth_failed && refresh_voice_key()) {
            voice_auth_failed = false;
            text = transcribe(pcm, size, out, &json);
        }
#endif
        if (!atomic_load(&stop_speech) && text && *text) {
            set_subtitle(text);
            atomic_store(&voice_stage, 3);
            char *answer = chat(text, out);
            if (answer && !atomic_load(&stop_speech)) {
                set_subtitle(answer);
                atomic_store(&voice_stage, 4);
                played = speak(answer);
            }
            free(answer);
        }
        cJSON_Delete(json);
        free(out);
    }
    if (restore_ps)
        esp_wifi_set_ps(prior_ps);
    if (atomic_exchange(&stop_speech, false)) {
        set_subtitle("");
        atomic_store(&voice_stage, 0);
        return;
    }
    if (!played) {
        if (!watcher_home_voice_online())
            set_subtitle("Wi-Fi 已断开，请检查网络");
        else if (size < 6400)
            set_subtitle("说话太短，请按住滚轮再试");
        else if (voice_auth_failed)
            set_subtitle("AI Key 无效，请重新配网");
        else if (atomic_load(&voice_stage) == 2)
            set_subtitle(voice_request_failed ? "语音上传失败，请重试" : "没听清，请再说一次");
        else if (atomic_load(&voice_stage) == 3)
            set_subtitle("对话服务暂未回复，请重试");
        else if (atomic_load(&voice_stage) == 4)
            set_subtitle("语音播报失败，请重试");
        else
            set_subtitle("暂时无法语音回复，请再试一次");
    }
    atomic_store(&voice_stage, played ? 6 : 7);
    if (!played)
        play_failure_bark();
}

bool watcher_home_display_ready(void)
{
    return atomic_load(&display_ready);
}
