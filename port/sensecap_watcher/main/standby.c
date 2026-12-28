#include "standby.h"

#include "body_ota.h"
#include "bsp_audio.h"
#include "bsp_display.h"
#include "bsp_io_expander.h"
#include "bsp_pins.h"
#include "esp_attr.h"
#include "esp_sleep.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "home_voice.h"
#include "input.h"
#include "voice.h"
#include "watcher_app.h"
#include "watcher_face.h"
#include "peripherals.h"
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
#include "remote_ota.h"
#endif

#define IDLE_MS 90000
#define RETRY_MS 10000
#define DOZE_MS 4800
#define DOZE_FRAME_MS 400

static TickType_t last_activity;
static bool knob_wake;
static RTC_NOINIT_ATTR uint32_t standby_restart;
#define BUTTON_RESTART 0x57535442u

bool watcher_standby_button_wake(void)
{
    return knob_wake;
}

void watcher_standby_boot(void)
{
    knob_wake = esp_reset_reason() == ESP_RST_SW && standby_restart == BUTTON_RESTART;
    standby_restart = 0;
    watcher_standby_activity();
}

void watcher_standby_activity(void)
{
    last_activity = xTaskGetTickCount();
}

static bool knob_pressed(void)
{
    int knob = 1;
    return bsp_io_expander_get_level(BSP_EXP_PIN_KNOB_BTN, &knob) == ESP_OK && knob == 0;
}

static void restart_for_button(void)
{
    standby_restart = BUTTON_RESTART;
    esp_restart();
}

static bool show_doze(void)
{
    int brightness = watcher_display_brightness();
    watcher_face_t view = {
        .phase = 3, .battery = -1, .volume = watcher_volume_level(),
        .caption = "", .setup_code = "", .sleeping = true,
    };
    TickType_t start = xTaskGetTickCount();
    for (unsigned frame = 0; frame < DOZE_MS / DOZE_FRAME_MS; ++frame) {
        int level = brightness < 8 ? brightness : 8;
        if (frame < 3)
            level += (brightness - level) * (2 - frame) / 3;
        bsp_display_set_brightness(level);
        view.blink = frame ? 3 : 1;
        view.breathe = frame % 4 == 2;
        view.sleep_frame = 1 + frame % 3;
        watcher_face_draw(&view);
        TickType_t deadline = start + pdMS_TO_TICKS((frame + 1) * DOZE_FRAME_MS);
        while ((int32_t)(deadline - xTaskGetTickCount()) > 0) {
            if (knob_pressed())
                return false;
            vTaskDelay(pdMS_TO_TICKS(20));
        }
    }
    return true;
}

static void sleep_with_button_poll(void)
{
    // The expander interrupt covers several inputs. Poll only the physical knob.
    for (;;) {
        if (knob_pressed()) {
            vTaskDelay(pdMS_TO_TICKS(20));
            if (knob_pressed())
                restart_for_button();
        }
        if (esp_sleep_enable_timer_wakeup(70000) != ESP_OK || esp_light_sleep_start() != ESP_OK)
            vTaskDelay(pdMS_TO_TICKS(30));
    }
}

void watcher_standby_pump(void)
{
    TickType_t now = xTaskGetTickCount();
    if (now - last_activity < pdMS_TO_TICKS(IDLE_MS))
        return;
    last_activity = now - pdMS_TO_TICKS(IDLE_MS - RETRY_MS);
    if (watcher_app_owns(WATCHER_APP_DISPLAY | WATCHER_APP_TOUCH))
        return;
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    if (!watcher_remote_ota_usb_enter())
        return;
#endif
    if (body_ota_transfer_active() || !watcher_voice_reserve_ota())
        goto unlock;
    if (knob_pressed() || !watcher_voice_room_quiet()) {
        watcher_voice_release_ota();
        goto unlock;
    }

    if (!show_doze()) {
        bsp_display_set_brightness(watcher_display_brightness());
        watcher_input_ignore_wake_press();
        watcher_standby_activity();
        watcher_voice_release_ota();
        goto unlock;
    }
    esp_codec_dev_handle_t mic = bsp_audio_get_mic();
    if (mic)
        esp_codec_dev_close(mic);
    bsp_audio_set_mute(true);
    bsp_display_set_brightness(0);
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    if (watcher_home_voice_online())
        watcher_remote_ota_report_standby();
#endif
    // The expander must stay powered for the physical knob poll.
    bsp_io_expander_set_level(BSP_EXP_PIN_PWR_LCD, 0);
    bsp_io_expander_set_level(BSP_EXP_PIN_PWR_CODEC_PA, 0);
    bsp_io_expander_set_level(BSP_EXP_PIN_PWR_BAT_ADC, 0);
    esp_wifi_stop();
    vTaskDelay(pdMS_TO_TICKS(120));
    sleep_with_button_poll();

unlock:
#ifdef CONFIG_BODY_WATCHER_REMOTE_OTA
    watcher_remote_ota_usb_leave();
    return;
#else
    return;
#endif
}
