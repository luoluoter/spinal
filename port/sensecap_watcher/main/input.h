#pragma once

#include "esp_err.h"
#include "session.h"

esp_err_t watcher_input_init(void);
int watcher_input_poll(const body_session_cfg_t *session);
void watcher_input_disconnect(void);

void watcher_input_ignore_wake_press(void);
