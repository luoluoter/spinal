#pragma once

#include <stdbool.h>
#include "sdkconfig.h"
#include "session.h"

uint32_t watcher_voice_init(void);
void watcher_voice_button(bool pressed);
int watcher_voice_pump(const body_session_cfg_t *session);
int watcher_voice_command(void *ctx, const body_frame_t *frame);
void watcher_voice_disconnect(void);

bool watcher_voice_available(void);
bool watcher_voice_reserve_ota(void);
void watcher_voice_release_ota(void);

#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
bool watcher_voice_hears_sound(void);
bool watcher_voice_room_quiet(void);
#endif
