#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "session.h"
#include "ui.h"

enum { BOARD_APP_DISPLAY = 1, BOARD_APP_MICROPHONE = 2, BOARD_APP_TOUCH = 4, BOARD_APP_IMU = 8 };

void board_app_init(void);
void board_app_boot(bool maintenance);
void board_app_lock(void);
void board_app_unlock(void);
bool board_app_active(void);
bool board_app_camera_active(void);
bool board_app_menu_visible(void);
bool board_app_canvas_active(void);
bool board_app_child_locked(void);
void board_app_toggle_child_lock(void);
bool board_app_owns(unsigned resources);
void board_app_session_begin(void);

void board_app_session_end(void);
void board_app_command(const body_session_cfg_t *cfg, const body_frame_t *frame);
void board_app_route_buttons(uint8_t raw, uint8_t stable, bool system);
void board_app_overlay_closed(void);
void board_app_confirm_exit(void);
void board_app_system_countdown(ui_key_t key, unsigned elapsed_ms, unsigned target_ms);
uint8_t board_app_host_buttons(void);
