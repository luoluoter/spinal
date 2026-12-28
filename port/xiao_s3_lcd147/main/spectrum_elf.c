#include "spectrum.h"

#include <math.h>
#include <stdlib.h>

#include "esp_elf.h"
#include "panel.h"
#include "pointer_slot.h"
#include "sensors.h"
#include "spectrum_abi.h"

static esp_elf_t module;
static spectrum_io_t io;

extern float __divsf3(float, float);

bool spectrum_register_symbols(void) {
    static bool registered;
    static esp_elf_symbol_table_t symbols[] = {
        ESP_ELFSYM_EXPORT(__divsf3),
        ESP_ELFSYM_EXPORT(ceilf), ESP_ELFSYM_EXPORT(cosf), ESP_ELFSYM_EXPORT(sinf),
        ESP_ELFSYM_EXPORT(fmaxf), ESP_ELFSYM_EXPORT(fminf), ESP_ELFSYM_EXPORT(log10f),
        ESP_ELFSYM_EXPORT(powf), ESP_ELFSYM_END,
    };
    if (!registered)
        registered = esp_elf_register_symbol(symbols) == 0;
    return registered;
}

static void fill(void *canvas, int x, int y, int w, int h, uint16_t color) {
    body_fb_fill(canvas, x, y, w, h, color);
}

static void flush(void *canvas, int x, int y, int w, int h) {
    panel_flush_rect(canvas, x, y, w, h);
}

bool spectrum_start(body_fb_t *fb) {
    uint8_t *image;
    size_t size;
    if (!sensors_mic_ok() || !spectrum_register_symbols() ||
        !pointer_slot_read(SPECTRUM_APP, &image, &size))
        return false;
    if (esp_elf_init(&module) != 0) {
        free(image);
        return false;
    }
    int ret = esp_elf_relocate(&module, image, size);
    free(image);
    io = (spectrum_io_t){
        .width = fb->w, .height = fb->h, .canvas = fb,
        .fill = fill, .flush = flush, .pcm = sensors_local_pcm,
    };
    char *args[] = {(char *)&io, NULL};
    if (ret || esp_elf_request(&module, 0, SPECTRUM_START, args)) {
        esp_elf_deinit(&module);
        return false;
    }
    sensors_local_mic(true);
    return true;
}

void spectrum_tick(body_fb_t *fb) {
    (void)fb;
    char *args[] = {(char *)&io, NULL};
    esp_elf_request(&module, 0, SPECTRUM_TICK, args);
}

void spectrum_stop(void) {
    sensors_local_mic(false);
    esp_elf_deinit(&module);
}
