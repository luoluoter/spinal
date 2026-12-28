#ifndef BODY_UI_H
#define BODY_UI_H

#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

#include "fb.h"

/* 设备自述 UI:错误画面 + 诊断点(panel 锁内藏,调用方无须关心并发)*/

/* 通用错误画面:暗红底 + 大哭脸(几何绘制,无字库依赖)。永不黑屏。*/
void show_glass_error(void);

/* 玻璃诊断点:右上角 (300,8) 12x12 —— 会话状态自述。 */
void diag_dot(uint16_t color);

void ui_status_start(void);
void ui_authorization_show(bool chinese, bool granted);
void ui_install_authorization_prompt(bool chinese, bool ready);
void ui_child_lock_show(bool locked, bool has_app);
void ui_transfer_show(const char *phase, unsigned bytes, unsigned total);
void ui_authorization_hide(const body_fb_t *background);
void ui_recovery_show(body_fb_t *fb, const char *title, const char *line);
void ui_key_prompt(body_fb_t *fb, const char *title, const char *upper, const char *lower);
typedef enum { UI_KEY_NONE, UI_KEY_UPPER, UI_KEY_LOWER, UI_KEY_BOTH } ui_key_t;


void ui_pointer_show(body_fb_t *fb, const char *title, const char *line, int air_speed);
void ui_pointer_touchscreen(body_fb_t *fb, bool ready, int target_x, int target_y);
void ui_pointer_speed(body_fb_t *fb, int speed);

void ui_hwcheck_text(void *canvas, int x, int y, const char *text);
void ui_hwcheck_label(void *canvas, int x, int y, const char *text, uint16_t color);

void ui_app_hold(const body_fb_t *background, ui_key_t key, unsigned elapsed_ms, unsigned target_ms);
void ui_app_hold_hide(const body_fb_t *background);
typedef struct {
    bool chinese, details, bluetooth_allowed, bluetooth_error, held;
    ui_key_t pressed;
    unsigned battery_mv, battery_pct, uptime;
    size_t storage_used, storage_total;
    const char *id, *build, *mode, *ip, *bluetooth_status, *startup;
} ui_system_view_t;

void ui_system_page(body_fb_t *fb, const ui_system_view_t *view);
void ui_system_settings(body_fb_t *fb, bool chinese, const char *previous, const char *label,
                        const char *value, const char *next, bool editing, const char *message,
                        ui_key_t pressed, bool held);
void ui_system_confirm(body_fb_t *fb, bool chinese, const char *title,
                       const char *value, const char *message);
void ui_app_menu(body_fb_t *fb, const char *const *items, unsigned count,
                 unsigned selected, int startup, bool error, unsigned page, unsigned pages,
                 bool chinese, bool editing, bool save_boot, ui_key_t pressed, bool held);

#endif

void ui_app_label(void *canvas, int x, int y, const char *label, uint16_t color);
void ui_app_key_hint(void *canvas, bool upper, const char *short_label, const char *long_label,
                     bool pressed, bool held);
