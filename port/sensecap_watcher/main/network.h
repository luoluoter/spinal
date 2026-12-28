#pragma once

#include <stdbool.h>
#include "esp_err.h"
#include "session.h"

bool watcher_network_start(void);
bool watcher_network_pending(void);
int watcher_network_take(void);
void watcher_network_closed(void);
bool watcher_network_configured(void);
bool watcher_network_online(void);
void watcher_network_status(uint8_t out[6]);
esp_err_t watcher_network_configure(const uint8_t *data, size_t size);
void watcher_network_reconnect(void);
