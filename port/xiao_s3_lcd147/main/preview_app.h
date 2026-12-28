#pragma once
#include <stdbool.h>
#include "fb.h"

bool preview_app_start(body_fb_t *fb);
void preview_app_tick(body_fb_t *fb);
void preview_app_stop(void);
#include <stdint.h>
bool preview_app_button(uint8_t key, bool held, bool chinese);
void preview_app_hint(uint8_t key, bool held, bool chinese);

void preview_app_stats(uint32_t values[5]);
void preview_app_link_stats(uint32_t values[5]);

bool preview_app_wake(void);
