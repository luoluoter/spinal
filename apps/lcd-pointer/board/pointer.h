#pragma once

#include <stdint.h>

enum { POINTER_RESET, POINTER_STEP, POINTER_DESCRIBE, POINTER_ENABLE_TOUCHSCREEN };
enum { POINTER_TOUCHPAD, POINTER_AIR, POINTER_GAME, POINTER_TOUCHSCREEN };
enum {
    POINTER_SPEED_MIN = 50, POINTER_SPEED_DEFAULT = 100, POINTER_SPEED_MAX = 200,
    POINTER_TITLE_HEIGHT = 38,
    POINTER_SLIDER_TOP = 103, POINTER_PAUSE_TOP = 138,
    POINTER_SLIDER_LEFT = 116, POINTER_SLIDER_RIGHT = 297,
};

typedef struct {
    int x, y, phase;
    int gyro[3]; /* LSM6DS3 counts at ±245 degrees/s */
    int accel[3]; /* LSM6DS3 counts at ±2g */
    int gyro_valid, settings;
    int air, ready, speed;
    int mode, touch_button;
    int dx, dy;
} pointer_sample_t;
