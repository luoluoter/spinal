/* sensors.c — EE05 nerve endings: 3 buttons + battery ADC.
 * Buttons report edges as BTN events (id 1..3, down=1/up=0).
 * Battery: ADC1 (no WiFi conflict), divider gated by BATT_ADC_EN. */

#include "sensors.h"

#include <string.h>
#include <stdatomic.h>

#include "driver/gpio.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#include "board.h"
#include "ee05_apps.h"
#include "frame.h"
#include "msg.h"

static const char *TAG = "sens";

/* ---- buttons: edge report, active low ---- */
static const uint8_t s_btn_pins[] = {BTN1_GPIO, BTN2_GPIO, BTN3_GPIO};
static bool s_btn_state[3], s_btn_raw[3];
static uint32_t s_btn_changed[3];
static bool s_btn_timestamp;
static atomic_uchar s_btn_mask;
static atomic_bool s_btn_session;
static QueueHandle_t s_btn_events;

typedef struct {
    uint32_t at_ms;
    uint8_t button;
    bool down;
} button_event_t;

/* ---- battery ---- */
static atomic_uint_least16_t s_batt_mv;
static atomic_uchar s_batt_pct_cache;

static void send_event(const body_session_cfg_t *cfg, uint8_t sub_id,
                       const uint8_t *data, uint8_t len) {
    uint8_t pl[16];
    pl[0] = sub_id;
    if (len > 15)
        len = 15;
    memcpy(pl + 1, data, len);
    body_session_send(cfg, BODY_FTYPE_EVENT, pl, len + 1);
}

void sensors_sample_battery(void) {
    const gpio_config_t en = {.pin_bit_mask = BIT64(BATT_ADC_EN),
                              .mode = GPIO_MODE_OUTPUT};
    gpio_config(&en);
    gpio_set_level(BATT_ADC_EN, 1); /* connect divider */
    vTaskDelay(pdMS_TO_TICKS(5));
    adc_oneshot_unit_handle_t adc;
    adc_oneshot_unit_init_cfg_t u = {.unit_id = ADC_UNIT_1};
    if (adc_oneshot_new_unit(&u, &adc) != ESP_OK) {
        gpio_set_level(BATT_ADC_EN, 0);
        return;
    }
    adc_oneshot_chan_cfg_t c = {.bitwidth = ADC_BITWIDTH_12, .atten = ADC_ATTEN_DB_12};
    esp_err_t result = adc_oneshot_config_channel(adc, ADC_CHANNEL_0, &c);
    int raw = 0;
    for (int i = 0; result == ESP_OK && i < 16; i++) {
        int v = 0;
        result = adc_oneshot_read(adc, ADC_CHANNEL_0, &v);
        raw += v;
    }
    adc_oneshot_del_unit(adc);
    gpio_set_level(BATT_ADC_EN, 0); /* divider off */
    if (result != ESP_OK)
        return;
    int mv_pin = raw / 16 * 3300 / 4095; /* rough mV, no cali (simple + good enough) */
    s_batt_mv = (uint16_t)(mv_pin * BATT_DIV_NUM / BATT_DIV_DEN);

    static const uint16_t curve[11] = {3300, 3450, 3550, 3630, 3690, 3730,
                                       3770, 3820, 3900, 4050, 4200};
    if (s_batt_mv >= curve[10])
        s_batt_pct_cache = 100;
    else if (s_batt_mv <= curve[0])
        s_batt_pct_cache = 0;
    else
        for (int i = 0; i < 10; i++)
            if (s_batt_mv < curve[i + 1]) {
                s_batt_pct_cache =
                    (uint8_t)(i * 10 + (s_batt_mv - curve[i]) * 10 / (curve[i + 1] - curve[i]));
                break;
            }
    ESP_LOGI(TAG, "battery %u mV (%u%%)", s_batt_mv, s_batt_pct_cache);
}

void sensors_init(void) {
    sensors_sample_battery();
    const gpio_config_t btn = {
        .pin_bit_mask = BIT64(BTN1_GPIO) | BIT64(BTN2_GPIO) | BIT64(BTN3_GPIO),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&btn);
    ESP_LOGI(TAG, "buttons idle: B1=%d B2=%d B3=%d",
             gpio_get_level(BTN1_GPIO), gpio_get_level(BTN2_GPIO),
             gpio_get_level(BTN3_GPIO));
    s_btn_events = xQueueCreate(16, sizeof(button_event_t));
    ESP_ERROR_CHECK(s_btn_events ? ESP_OK : ESP_ERR_NO_MEM);
    for (int i = 0; i < 3; i++) {
        s_btn_raw[i] = s_btn_state[i] = gpio_get_level(s_btn_pins[i]) == 0;
        if (s_btn_state[i])
            s_btn_mask |= 1 << i;
    }
}

static uint8_t sample_buttons(uint32_t now) {
    uint8_t mask = 0;
    for (unsigned i = 0; i < 3; i++) {
        bool down = gpio_get_level(s_btn_pins[i]) == 0;
        if (down != s_btn_raw[i]) {
            s_btn_raw[i] = down;
            s_btn_changed[i] = now;
        } else if (down != s_btn_state[i] && now - s_btn_changed[i] >= 25) {
            s_btn_state[i] = down;
        }
        if (s_btn_state[i])
            mask |= 1 << i;
    }
    s_btn_mask = mask;
    return mask;
}

static void button_task(void *ctx) {
    (void)ctx;
    uint8_t previous = 0;
    for (;;) {
        uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
        uint8_t forwarded = ee05_apps_buttons(sample_buttons(now), now);
        if (s_btn_session) {
            for (unsigned i = 0; i < 3; i++) {
                if ((previous ^ forwarded) & (1 << i)) {
                    button_event_t event = {now, i + 1, (forwarded & (1 << i)) != 0};
                    xQueueSend(s_btn_events, &event, 0);
                }
            }
        }
        previous = forwarded;
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

void sensors_start_buttons(void) {
    ESP_ERROR_CHECK(xTaskCreate(button_task, "ee05_buttons", 6144, NULL, 3, NULL) ==
                    pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
}

void sensors_button_session(bool enabled) {
    if (!enabled)
        s_btn_session = false;
    xQueueReset(s_btn_events);
    if (enabled)
        s_btn_session = true;
}

void sensors_poll(const body_session_cfg_t *cfg) {
    button_event_t event;
    while (xQueueReceive(s_btn_events, &event, 0) == pdPASS) {
        uint32_t at = event.at_ms;
        uint8_t data[] = {event.button, event.down, at, at >> 8, at >> 16, at >> 24};
        send_event(cfg, BODY_MSG_BTN_ID, data, s_btn_timestamp ? sizeof data : 2);
    }
}

void sensors_timestamp_buttons(bool enabled) {
    s_btn_timestamp = enabled;
}

uint8_t sensors_buttons(void) {
    return s_btn_mask;
}

uint8_t sensors_batt_pct(void) {
    return s_batt_pct_cache;
}

uint16_t sensors_battery_mv(void) {
    return s_batt_mv;
}

void sensors_set_backlight(uint8_t pct) {
    (void)pct; /* ePaper has no backlight; CMD 0x03 swallowed silently */
}
