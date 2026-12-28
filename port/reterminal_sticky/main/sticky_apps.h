#pragma once
#include <stdbool.h>
#include "session.h"
void sticky_apps_init(void);
bool sticky_app_active(void);
bool sticky_app_autostart(void);
bool sticky_vocabulary_counts(uint32_t counts[4]);
void sticky_app_input(uint8_t input, uint16_t x, uint16_t y);
void sticky_app_disconnect(void);
int sticky_app_command(const body_session_cfg_t *session, const body_frame_t *frame);
void sticky_submit(const uint8_t *image, bool full, uint32_t ticket);
void sticky_restore_host(void);
