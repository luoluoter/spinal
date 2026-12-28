#ifndef EE05_APPS_H
#define EE05_APPS_H

#include <stdbool.h>
#include "session.h"
#include "esp_elf.h"
#include "esp_err.h"
#include "ee05_menu.h"
#include "ee05_wallpaper_abi.h"
#include "ee05_reader_abi.h"

bool ee05_reset_schedule(void);
bool ee05_reset_completed(void);
esp_err_t ee05_reset_resume(void);
void ee05_apps_init(void);
void ee05_apps_resume(bool maintenance);
void ee05_apps_lock(void);
void ee05_apps_unlock(void);
/* Caller holds the app lock. */
bool ee05_app_installing(void);
void ee05_apps_host_frame(void);
bool ee05_canvas_batching(void);
uint8_t ee05_apps_buttons(uint8_t buttons, uint32_t now_ms);
bool ee05_app_active(void);
int ee05_app_command(const body_session_cfg_t *cfg, const body_frame_t *frame, bool usb);
void ee05_app_render_menu(const ee05_menu_view_t *view, bool whole_menu);
bool ee05_app_render_canvas(esp_elf_t *module, bool timed, int operation);
void ee05_app_abort(const body_session_cfg_t *session, bool primary);
int ee05_wallpaper_command(const body_session_cfg_t *cfg, const body_frame_t *frame);
bool ee05_app_render_wallpaper(esp_elf_t *elf, int operation, ee05_wallpaper_frame_t *frame);
int ee05_reader_command(const body_session_cfg_t *cfg, const body_frame_t *frame);
bool ee05_app_render_reader(esp_elf_t *elf, int operation, ee05_reader_frame_t *frame);

#endif
