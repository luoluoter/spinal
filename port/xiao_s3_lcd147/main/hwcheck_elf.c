#include <stdlib.h>
#include <stdio.h>
#include <string.h>

#include "board.h"
#include "driver/gpio.h"
#include "esp_timer.h"
#include "touch.h"
#include "recovery.h"

#include "esp_elf.h"
#include "hwcheck_abi.h"
#include "panel.h"
#include "pointer_slot.h"
#include "sensors.h"
#include "ui.h"

static esp_elf_t module;
static hwcheck_io_t io;
static int64_t next_sample;
static hwcheck_status_t status;
extern const char *g_nerve;
extern volatile bool g_session_live;

static bool sample(hwcheck_status_t *value) {
    int x, y, phase;
    if (!recovery_input_suspended() && touch_poll(&x, &y, &phase)) {
        status.x = x;
        status.y = y;
        if (phase == 0)
            status.taps++;
    }
    int64_t now = esp_timer_get_time();
    if (now < next_sample)
        return false;
    next_sample = now + 100000;
    status.uptime = now / 1000000;
    status.battery = sensors_battery_reading();
    status.motion_ok = sensors_read_motion(status.gyro, status.accel);
    status.mic_ok = sensors_mic_ok();
    status.mic = sensors_mic_level();
    status.backlight = sensors_backlight_level();
    status.usr1 = !recovery_input_suspended() && gpio_get_level(USR1_BTN) == 0;
    status.usr2 = !recovery_input_suspended() && gpio_get_level(USR2_BTN) == 0;
    status.nerve = !strcmp(g_nerve, "serial") ? "USB SERIAL" :
                   !strcmp(g_nerve, "ap") ? "WIFI SOFTAP" : "WIFI";
    status.linked = g_session_live;
    *value = status;
    return true;
}

static void fill(void *canvas, int x, int y, int w, int h, uint16_t color) {
    body_fb_fill(canvas, x, y, w, h, color);
}

static void clear(void *canvas) {
    body_fb_t *fb = canvas;
    body_fb_fill(fb, 0, 0, fb->w, fb->h, body_rgb565(12, 22, 32));
}

static void flush(void *canvas) {
    body_fb_t *fb = canvas;
    panel_flush_rect(fb, 0, 0, fb->w, fb->h);
}

bool hwcheck_elf_start(body_fb_t *fb) {
    uint8_t *image;
    size_t size;
    if (!pointer_slot_read(HWCHECK_APP, &image, &size))
        return false;
    if (esp_elf_init(&module)) {
        free(image);
        return false;
    }
    int result = esp_elf_relocate(&module, image, size);
    free(image);
    status = (hwcheck_status_t){.x = -1, .y = -1};
    next_sample = 0;
    io = (hwcheck_io_t){
        .canvas = fb, .text = ui_hwcheck_text, .clear = clear, .flush = flush,
        .battery = sensors_battery_reading, .sample = sample, .fill = fill,
        .label = ui_hwcheck_label, .format = snprintf,
    };
    char *args[] = {(char *)&io, NULL};
    if (result || esp_elf_request(&module, 0, HWCHECK_START, args)) {
        esp_elf_deinit(&module);
        return false;
    }
    return true;
}

void hwcheck_elf_tick(body_fb_t *fb) {
    (void)fb;
    char *args[] = {(char *)&io, NULL};
    esp_elf_request(&module, 0, HWCHECK_TICK, args);
}

void hwcheck_elf_stop(void) {
    esp_elf_deinit(&module);
}
