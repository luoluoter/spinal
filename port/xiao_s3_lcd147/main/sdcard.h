#pragma once

#include <stdbool.h>

#include "session.h"

void board_sd_mount(void);
bool board_sd_is_mounted(void);
bool board_sd_command(const body_session_cfg_t *cfg, const body_frame_t *frame);
