#include <stdio.h>
#include <stdlib.h>

#include "button_route.h"
#include "esp_elf.h"
#include "esp_random.h"
#include "panel.h"
#include "pointer_slot.h"
#include "time_stop_abi.h"
#include "ui.h"

static esp_elf_t module;
static time_stop_io_t io;
static bool legacy, redraw;
static uint8_t held_key;
static int64_t edge_us, chord_us;
static int pending_action;

static void fill(void *canvas, int x, int y, int w, int h, uint16_t color) {
    body_fb_fill(canvas, x, y, w, h, color);
}

static void flush(void *canvas) {
    body_fb_t *fb = canvas;
    panel_flush_rect(fb, 0, 0, fb->w, fb->h);
}

static int request(int operation) {
    char *args[] = {(char *)&io, NULL};
    return esp_elf_request(&module, 0, operation, args);
}

bool time_stop_elf_start(body_fb_t *fb, bool chinese) {
    uint8_t *image;
    size_t size;
    if (!pointer_slot_read(TIME_STOP_APP, &image, &size))
        return false;
    if (esp_elf_init(&module)) {
        free(image);
        return false;
    }
    int result = esp_elf_relocate(&module, image, size);
    free(image);
    uint32_t abi = 0;
    char *descriptor[] = {(char *)&abi, NULL};
    if (result || esp_elf_request(&module, 0, TIME_STOP_DESCRIBE, descriptor) ||
        (abi != TIME_STOP_ABI && abi != TIME_STOP_ABI_V1)) {
        esp_elf_deinit(&module);
        return false;
    }
    legacy = abi == TIME_STOP_ABI_V1;
    held_key = 0;
    edge_us = chord_us = 0;
    pending_action = 0;
    redraw = false;
    io = (time_stop_io_t){
        .canvas = fb, .fill = fill, .label = ui_hwcheck_label, .flush = flush,
        .format = snprintf, .random = esp_random, .localized_label = ui_app_label,
        .button_hint = ui_app_key_hint, .chinese = chinese,
    };
    if (request(TIME_STOP_START)) {
        esp_elf_deinit(&module);
        return false;
    }
    return true;
}

/* Timestamp the press in the input task and commit the action on release.
 * The app task renders later so display work does not define the elapsed time. */
void time_stop_elf_button(uint8_t raw, uint8_t stable, uint8_t routed, bool suspended,
                          int64_t now) {
    const uint8_t both = LCD_BUTTON_USR1 | LCD_BUTTON_USR2;
    if (raw == both && stable == both && !chord_us)
        chord_us = now;
    if (chord_us && !raw && !stable) {
        if (!legacy && now - chord_us < LCD_BUTTON_HOLD_US) {
            io.chinese = !io.chinese;
            redraw = true;
        }
        chord_us = 0;
    }

    if (suspended) {
        pending_action = 0;
        redraw |= held_key != 0;
        held_key = 0;
    } else if (routed != held_key) {
        if (routed)
            edge_us = now;
        else if (held_key == LCD_BUTTON_USR2) {
            pending_action = !legacy && now - edge_us >= LCD_BUTTON_HOLD_US
                ? TIME_STOP_RESTART : TIME_STOP_PRESS;
            io.pressed_us = edge_us;
        }
        held_key = routed;
        redraw = true;
    }

    bool held = held_key && now - edge_us >= LCD_BUTTON_HOLD_US;
    bool upper = held_key == LCD_BUTTON_USR2, lower = held_key == LCD_BUTTON_USR1;
    redraw |= io.upper_pressed != upper || io.lower_pressed != lower ||
              io.upper_held != (upper && held) || io.lower_held != (lower && held);
    io.upper_pressed = upper;
    io.lower_pressed = lower;
    io.upper_held = upper && held;
    io.lower_held = lower && held;
}

void time_stop_elf_tick(body_fb_t *fb) {
    (void)fb;
    if (pending_action)
        request(pending_action);
    else if (redraw && !legacy)
        request(TIME_STOP_REFRESH);
    pending_action = 0;
    redraw = false;
}

void time_stop_elf_stop(void) {
    esp_elf_deinit(&module);
}
