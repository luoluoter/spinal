#pragma once

#include <stdbool.h>

void watcher_remote_ota_boot(void);
void watcher_remote_ota_start(void);
bool watcher_remote_ota_usb_enter(void);
void watcher_remote_ota_usb_leave(void);

void watcher_remote_ota_report_standby(void);
