#ifndef BODY_PANEL_H
#define BODY_PANEL_H

#include <stdbool.h>

#include "esp_err.h"
#include "fb.h"

/* JD9853A 面板(rot1 横屏 320×172,20MHz SPI)。*/
esp_err_t panel_init(void);

/* 把 fb 的矩形推上玻璃:窗口 + 逐行字节序转换(存储 LE → 线 MSB-first)。*/
void panel_flush_rect(const body_fb_t *fb, int x, int y, int w, int h);

/* Confirmation screens block ordinary flushes while armed. */
void panel_show_banner(const body_fb_t *banner);
void panel_show_banner_on(const body_fb_t *banner, const body_fb_t *background, int y);
void panel_set_local(const body_fb_t *fb);
void panel_set_overlay(bool active);
void panel_flush_overlay(const body_fb_t *fb);

#endif

void panel_backlight(bool on);
