#pragma once

#include <stdbool.h>

#include "fb.h"

bool spectrum_register_symbols(void);
bool spectrum_start(body_fb_t *fb);
void spectrum_tick(body_fb_t *fb);
void spectrum_stop(void);
