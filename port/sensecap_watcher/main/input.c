#include "sdkconfig.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
#include "watcher_lens.h"
#endif
#include "input.h"
#include "voice.h"
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
#include "standby.h"
#include "home_voice.h"
#endif
#include "peripherals.h"
#include "watcher_app.h"

#include "bsp_io_expander.h"
#include "bsp_knob.h"
#include "bsp_pins.h"
#include "bsp_touch.h"

#define WATCHER_WHEEL_EVENT 0x30
#define WATCHER_HOLD_MS 500
#define WATCHER_TOUCH_ATTEMPTS 4

static esp_lcd_touch_handle_t touch;
static body_touch_t point;
static bool touching;
static bool pressed;
static bool reported, app_touch;
static unsigned button_samples;
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
static bool swallow_wake_press, menu_press, home_touch, long_press;
static TickType_t pressed_at;
#endif

#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
void watcher_input_ignore_wake_press(void)
{
    swallow_wake_press = true;
    pressed = true;
    button_samples = 0;
}
#endif

esp_err_t watcher_input_init(void)
{
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    int level = 1;
    swallow_wake_press = watcher_standby_button_wake() &&
        bsp_io_expander_get_level(BSP_EXP_PIN_KNOB_BTN, &level) == ESP_OK && level == 0;
    pressed = swallow_wake_press;
#endif
    esp_err_t result = bsp_knob_init();
    if (result != ESP_OK)
        return result;

    for (int attempt = 1; attempt <= WATCHER_TOUCH_ATTEMPTS; ++attempt) {
        result = bsp_touch_init(&touch);
        if (result == ESP_OK || result == ESP_ERR_INVALID_STATE)
            break;
        if (attempt < WATCHER_TOUCH_ATTEMPTS)
            vTaskDelay(pdMS_TO_TICKS(200));
    }
    if (result != ESP_OK)
        ESP_LOGW("watcher_input", "touch unavailable: %s; continuing with knob",
                 esp_err_to_name(result));
    return ESP_OK;
}

int watcher_input_poll(const body_session_cfg_t *session)
{
    int delta = 0;
    if (bsp_knob_get_delta(&delta) == ESP_OK && delta) {
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
        watcher_lens_wheel(delta);
#elif defined(CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE)
        watcher_standby_activity();
        if (!pressed && !watcher_home_menu_turn(delta)) {
            watcher_volume_turn(delta);
            watcher_home_volume_feedback();
        }
#endif
        watcher_ble_input(delta, pressed);
        uint32_t value = (uint32_t)delta;
        uint8_t event[] = {WATCHER_WHEEL_EVENT, value, value >> 8, value >> 16, value >> 24};
        if (body_session_send(session, BODY_FTYPE_EVENT, event, sizeof event))
            return -1;
    }

    int level = 1;
    esp_err_t button_read = bsp_io_expander_get_level(BSP_EXP_PIN_KNOB_BTN, &level);
    bool sampled_button = level == 0;
    if (button_read != ESP_OK || sampled_button == pressed) {
        button_samples = 0;
    } else if (++button_samples >= 3) {
        pressed = sampled_button;
        button_samples = 0;
        watcher_ble_input(0, pressed);
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
        if (pressed)
            watcher_lens_activity();
#elif defined(CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE)
        watcher_standby_activity();
        if (swallow_wake_press)
            swallow_wake_press = pressed;
        else {
            if (pressed) {
                menu_press = watcher_home_menu_open();
                pressed_at = xTaskGetTickCount();
                long_press = false;
            } else if (long_press) {
                if (!menu_press)
                    watcher_voice_button(false);
            } else if (menu_press == watcher_home_menu_open()) {
                watcher_home_button_short();
            }
        }
#else
        watcher_voice_button(pressed);
#endif
        uint8_t event[] = {BODY_MSG_BTN_ID, 1, pressed};
        if (body_session_send(session, BODY_FTYPE_EVENT, event, sizeof event))
            return -1;
    }

#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    if (button_read == ESP_OK && sampled_button && pressed && !swallow_wake_press && !long_press &&
        xTaskGetTickCount() - pressed_at >= pdMS_TO_TICKS(WATCHER_HOLD_MS)) {
        long_press = true;
        if (menu_press)
            watcher_home_menu_close();
        else if (!watcher_home_menu_open() && !watcher_app_owns(WATCHER_APP_DISPLAY))
            watcher_voice_button(true);
    }
#endif
    if (!touch || esp_lcd_touch_read_data(touch) != ESP_OK)
        return 0;
    esp_lcd_touch_point_data_t sample = {0};
    uint8_t points = 0;
    if (esp_lcd_touch_get_data(touch, &sample, &points, 1) != ESP_OK)
        return 0;
    bool owned = watcher_app_owns(WATCHER_APP_TOUCH);
    bool changed = points && (!touching || point.x != sample.x || point.y != sample.y);
    if (!points && !touching)
        return 0;
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    if (points && !touching) {
        watcher_standby_activity();
        home_touch = !owned && watcher_home_touch(sample.x, sample.y);
    }
#endif

    point.phase = points ? (touching ? 1 : 0) : 2;
    if (points) {
        point.x = sample.x;
        point.y = sample.y;
    }
    touching = points != 0;
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    if (home_touch) {
        if (touching)
            watcher_standby_activity();
        watcher_home_touch_track(point.x, point.y, touching);
        if (!touching)
            home_touch = false;
        return 0;
    }
#endif

    // A gesture starts on one side. End any host press when ownership changes.
    if (point.phase == 0)
        app_touch = owned;
    if (app_touch && owned && (changed || point.phase == 2))
        watcher_app_touch(point.x, point.y, point.phase);
    if (!owned || !touching)
        app_touch = false;

    bool send = reported ? (changed || !touching || owned) : (!owned && point.phase == 0);
    if (!send)
        return 0;
    if (owned)
        point.phase = 2;
    reported = point.phase != 2;
    uint8_t event[BODY_MSG_TOUCH_LEN];
    int length = body_msg_touch_encode(event, sizeof event, &point);
    return body_session_send(session, BODY_FTYPE_EVENT, event, length);
}

void watcher_input_disconnect(void)
{
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    if (home_touch) {
        watcher_home_touch_track(point.x, point.y, false);
        home_touch = false;
    }
#endif
    if (app_touch)
        watcher_app_touch(point.x, point.y, 2);
    app_touch = false;
    reported = false;
}
