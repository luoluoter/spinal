#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include "esp_camera.h"

typedef void (*camera_app_reply_t)(void *, const uint8_t *, size_t);
void camera_app_init(void);
void camera_app_boot(void);
void camera_app_command(const uint8_t *data, size_t size, camera_app_reply_t reply);
void camera_app_abort_install(void);
bool camera_app_frame(const camera_fb_t *frame);
