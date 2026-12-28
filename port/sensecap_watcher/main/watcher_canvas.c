#include "watcher_canvas.h"

#include <math.h>
#include <stdatomic.h>
#include <stdlib.h>

#include "watcher_canvas_abi.h"
#include "esp_heap_caps.h"
#include "watcher_display.h"

extern float __divsf3(float, float);
/* 与 LCD147 的 canvas_elf.c 保持相同的数学函数导出表。*/
static esp_elf_symbol_table_t symbols[] = {
    ESP_ELFSYM_EXPORT(__divsf3), ESP_ELFSYM_EXPORT(atan2f), ESP_ELFSYM_EXPORT(ceilf),
    ESP_ELFSYM_EXPORT(cosf), ESP_ELFSYM_EXPORT(floorf), ESP_ELFSYM_EXPORT(fmaxf),
    ESP_ELFSYM_EXPORT(fminf), ESP_ELFSYM_EXPORT(rand), ESP_ELFSYM_EXPORT(sinf),
    ESP_ELFSYM_EXPORT(sqrtf), ESP_ELFSYM_END,
};

#define TOUCH_DOWN (1u << 31)

static uint16_t *canvas;
/* 触摸来自会话任务,tick 在 App 任务:两个锁存用原子量交接,与 LCD147 相同。*/
static atomic_uint touch_event, tap_event;
static unsigned tap_ticks, latched_tap;

static bool load(esp_elf_t *elf, uint8_t *image, size_t size)
{
    static bool symbols_ready;
    if (!symbols_ready)
        symbols_ready = esp_elf_register_symbol(symbols) == 0;
    if (!symbols_ready || esp_elf_init(elf))
        return false;
    watcher_canvas_info_t info = {0};
    char *args[] = {(char *)&info, NULL};
    /* 画布尺寸一并核对,装错板型的包在这里被拒。*/
    if (!esp_elf_relocate(elf, image, size) && !esp_elf_request(elf, 0, WATCHER_CANVAS_DESCRIBE, args) &&
        info.abi == WATCHER_CANVAS_ABI && info.width == WATCHER_DISPLAY_W && info.height == WATCHER_DISPLAY_H)
        return true;
    esp_elf_deinit(elf);
    return false;
}

static bool start(void)
{
    canvas = heap_caps_calloc(WATCHER_DISPLAY_W * WATCHER_DISPLAY_H, sizeof *canvas,
                              MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!canvas)
        return false;
    atomic_store(&touch_event, 0);
    atomic_store(&tap_event, 0);
    tap_ticks = latched_tap = 0;
    char *args[] = {NULL};
    if (watcher_app_request(WATCHER_CANVAS_START, args)) {
        free(canvas);
        canvas = NULL;
        return false;
    }
    return true;
}

/* 按下时锁存位置，保留 6 帧，避免遗漏快速点按。*/
static void touch(int x, int y, int phase)
{
    unsigned event = (unsigned)x | (unsigned)y << 10;
    if (phase != 2)
        event |= TOUCH_DOWN;
    atomic_store(&touch_event, event);
    if (phase == 0)
        atomic_store(&tap_event, event);
}

static int tick(const body_session_cfg_t *session)
{
    (void)session;
    unsigned tap = atomic_exchange(&tap_event, 0);
    if (tap) {
        latched_tap = tap;
        tap_ticks = 6;
    }
    unsigned event = atomic_load(&touch_event);
    if (!(event & TOUCH_DOWN) && tap_ticks)
        event = latched_tap;
    if (tap_ticks)
        tap_ticks--;
    watcher_canvas_frame_t frame = {
        .pixels = canvas, .x = event & 1023, .y = (event >> 10) & 1023, .down = !!(event & TOUCH_DOWN),
    };
    char *args[] = {(char *)&frame, NULL};
    if (watcher_app_request(WATCHER_CANVAS_TICK, args))
        return 1;
    return watcher_display_push(canvas, 0, 0, WATCHER_DISPLAY_W, WATCHER_DISPLAY_H) != 0;
}

static void stop(void)
{
    char *args[] = {NULL};
    watcher_app_request(WATCHER_CANVAS_STOP, args);
    free(canvas);
    canvas = NULL;
}

const watcher_app_host_t watcher_canvas_host = {
    .id = WATCHER_CANVAS_APP,
    .resources = WATCHER_APP_DISPLAY | WATCHER_APP_TOUCH,
    .period_us = 40000,
    .worker = true,
    .load = load, .start = start, .tick = tick, .stop = stop, .touch = touch,
};
