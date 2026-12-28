#pragma once
#include <stdint.h>

/* Slot 2 calls main(op, args) through esp_elf_request. The loader discards
 * the return value, so DESCRIBE writes the ABI and dimensions to args[0]. */
#define WATCHER_CANVAS_APP 2
#define WATCHER_CANVAS_ABI 0x41513131u
enum { WATCHER_CANVAS_DESCRIBE, WATCHER_CANVAS_START, WATCHER_CANVAS_TICK, WATCHER_CANVAS_STOP };

typedef struct {
    uint32_t abi;
    uint32_t width, height;
} watcher_canvas_info_t;

typedef struct {
    uint16_t *pixels; /* 宿主借出的 RGB565 小端画布,只在本次调用内有效 */
    int32_t x, y;     /* 手指坐标,画布像素 */
    int32_t down;     /* 非 0 = 按着 */
} watcher_canvas_frame_t;
