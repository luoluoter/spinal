#pragma once
#include <stdint.h>
#include <stddef.h>

enum { CAMERA_APP_START, CAMERA_APP_FRAME, CAMERA_APP_DESCRIBE = 3 };
enum { CAMERA_APP_ABI = 0x43414d32, CAMERA_PREVIEW_APP_ID = 16, CAMERA_ECONOMY_APP_ID = 17 };

typedef struct {
    const uint8_t *jpeg;
    uint32_t length, sequence;
    uint16_t width, height;
    uint8_t deliver_usb;
    void (*publish)(const uint8_t *, size_t);
} camera_app_frame_t;
