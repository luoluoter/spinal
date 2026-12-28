#pragma once

#include <stdbool.h>
#include "session.h"
int watcher_peripheral_command(const body_session_cfg_t *session, const body_frame_t *frame);
int watcher_peripheral_pump(const body_session_cfg_t *session);
bool watcher_peripherals_start(void);
int watcher_display_brightness(void);

#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
void watcher_volume_turn(int delta);
void watcher_recording_light(bool active);
void watcher_brightness_turn(int delta);
int watcher_volume_level(void);
#endif

void watcher_ble_input(int delta, bool pressed);
