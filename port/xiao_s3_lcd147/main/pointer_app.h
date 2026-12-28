#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "fb.h"

enum pointer_start_stage {
    POINTER_START_IDLE, POINTER_START_SLOT_READ, POINTER_START_ELF_INIT, POINTER_START_RELOCATE,
    POINTER_START_RESET, POINTER_START_BLE, POINTER_START_READY,
};
enum pointer_start_stage pointer_app_start_diagnostic(int *code);
bool pointer_app_start(body_fb_t *fb);
bool pointer_app_start_game(body_fb_t *fb);
void pointer_app_tick(body_fb_t *fb);
void pointer_app_stop(void);
bool pointer_app_sample(uint8_t buttons, bool paused);
