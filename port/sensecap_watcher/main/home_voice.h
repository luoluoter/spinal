#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

void watcher_home_voice_start(void);
void watcher_home_voice_pump(void);
bool watcher_home_touch(unsigned x, unsigned y);
void watcher_home_touch_track(unsigned x, unsigned y, bool active);
void watcher_home_volume_feedback(void);
bool watcher_home_stop_speech(void);
bool watcher_home_cancel_reply(void);
bool watcher_home_menu_turn(int delta);
bool watcher_home_menu_open(void);
void watcher_home_menu_close(void);
void watcher_home_button_short(void);
void watcher_home_voice_status(uint8_t out[3]);
void watcher_home_voice_recording(void);
void watcher_home_voice_audio_error(bool microphone);
bool watcher_home_voice_online(void);
void watcher_home_voice_reply(uint8_t *pcm, size_t size);

bool watcher_home_display_ready(void);

bool watcher_home_wifi_retry_saved(void);
