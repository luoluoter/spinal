#pragma once

#include <stdbool.h>
#include <stdint.h>

void watcher_lens_request_light(uint8_t level);
uint8_t watcher_lens_light_state(void);
void watcher_lens_pump(void);
void watcher_lens_wheel(int delta);

bool watcher_lens_start(void);
void watcher_lens_activity(void);
void watcher_lens_status(uint8_t out[21]);
