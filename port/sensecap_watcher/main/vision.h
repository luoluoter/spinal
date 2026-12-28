#pragma once

#include <stdbool.h>
#include "session.h"

bool watcher_vision_init(void);
bool watcher_vision_request(uint16_t sequence, uint8_t command, uint8_t action, uint8_t model);
void watcher_vision_watch(uint16_t interval, uint8_t mode);
bool watcher_vision_maintenance(void);
void watcher_vision_follow(bool enabled);
bool watcher_vision_following(void);
int watcher_vision_gaze(void);
int watcher_vision_pump(const body_session_cfg_t *session);
