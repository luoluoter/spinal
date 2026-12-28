#pragma once

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

enum { HWCHECK_APP = 6, HWCHECK_ABI = 0x48574331 };
enum { HWCHECK_START, HWCHECK_TICK, HWCHECK_DESCRIBE = 3 };

typedef struct {
    uint32_t battery, uptime, taps;
    unsigned mic, backlight;
    int x, y, gyro[3], accel[3];
    bool motion_ok, mic_ok, usr1, usr2, linked;
    const char *nerve;
} hwcheck_status_t;

typedef struct {
    void *canvas;
    void (*text)(void *canvas, int x, int y, const char *text);
    void (*clear)(void *canvas);
    void (*flush)(void *canvas);
    uint32_t (*battery)(void);
    bool (*sample)(hwcheck_status_t *);
    void (*fill)(void *, int, int, int, int, uint16_t);
    void (*label)(void *, int, int, const char *, uint16_t);
    int (*format)(char *, size_t, const char *, ...);
} hwcheck_io_t;
