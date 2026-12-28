#pragma once

#include <stdbool.h>
#include <stdint.h>

enum { SPECTRUM_START, SPECTRUM_TICK, SPECTRUM_DESCRIBE = 3 };
enum { SPECTRUM_ABI = 0x53504331 };

typedef struct {
    int width, height;
    void *canvas;
    void (*fill)(void *, int, int, int, int, uint16_t);
    void (*flush)(void *, int, int, int, int);
    bool (*pcm)(int16_t *);
} spectrum_io_t;
