#pragma once
#include <stdint.h>

#define WATCHER_MESSAGE_APP 1
#define WATCHER_MESSAGE_ABI 0x574d5331u
enum { WATCHER_DESCRIBE, WATCHER_MESSAGE };

typedef struct {
    uint32_t sequence;
    char text[64];
} watcher_message_t;
