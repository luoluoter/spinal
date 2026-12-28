#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "bsp_display.h"
#include "esp_err.h"
#include "session.h"

#define WATCHER_DISPLAY_W BSP_LCD_H_RES
#define WATCHER_DISPLAY_H BSP_LCD_V_RES

esp_err_t watcher_display_init(void);
unsigned watcher_display_redraw_epoch(void);
/* Body 画布的落点,只有会话任务调用。板载 App 占屏时返回 BODY_BLIT_BUSY。*/
int watcher_display_blit(void *ctx, const body_canvas_t *canvas);
/* 占屏期间只有 App 任务推屏。交还时先重画最近一张 Body 画面(没有则清屏),再放行 Body 画面。*/
void watcher_display_claim(void);
bool watcher_display_lamp(bool enabled);
void watcher_display_release(void);
/* 把一块小端 RGB565 画布推上屏,行之间不留间隔。*/
int watcher_display_push(const uint16_t *pixels, int x, int y, int w, int h);
int watcher_display_push_home(const uint16_t *pixels, int x, int y, int w, int h);
