#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

enum { TIME_STOP_APP = 7, TIME_STOP_ABI_V1 = 0x54535431, TIME_STOP_ABI = 0x54535432 };
enum { TIME_STOP_START, TIME_STOP_PRESS, TIME_STOP_REFRESH, TIME_STOP_DESCRIBE, TIME_STOP_RESTART };

typedef struct {
    void *canvas;
    void (*fill)(void *, int, int, int, int, uint16_t);
    void (*label)(void *, int, int, const char *, uint16_t);
    void (*flush)(void *);
    int (*format)(char *, size_t, const char *, ...);
    uint32_t (*random)(void);
    int64_t pressed_us;
    void (*localized_label)(void *, int, int, const char *, uint16_t);
    void (*button_hint)(void *, bool upper, const char *short_label,
                        const char *long_label, bool pressed, bool held);
    bool chinese, upper_pressed, upper_held, lower_pressed, lower_held;
} time_stop_io_t;
