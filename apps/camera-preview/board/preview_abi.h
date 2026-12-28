#pragma once
#include <stdbool.h>
#include <stdint.h>

enum { PREVIEW_START, PREVIEW_TICK, PREVIEW_DESCRIBE = 3 };
enum { PREVIEW_ABI = 0x50525631 };

typedef struct {
    bool (*configure)(const char *, const char *);
    void (*present)(void);
} preview_io_t;
