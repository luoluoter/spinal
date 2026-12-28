#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define CAMERA_PAIR_SCAN_WIDTH 640
#define CAMERA_PAIR_SCAN_HEIGHT 480

bool camera_preview_init(void);
bool camera_preview_configured(void);
bool camera_preview_infrastructure_online(void);
bool camera_preview_is_standby(void);
bool camera_preview_scan_enabled(void);
bool camera_preview_direct(void);
void camera_preview_cancel_pairing(void);
#ifdef BODY_LENS_WATCHER
void camera_preview_pair_status(uint8_t out[19]);
#endif
void camera_preview_recover_binding(void);
void camera_preview_scan(const uint8_t *jpeg, size_t size, unsigned width, unsigned height);
void camera_preview_publish(const uint8_t *jpeg, size_t size);
int camera_preview_take_shutter(bool *vga);
bool camera_preview_resolution(bool *vga);
void camera_preview_publish_still(const uint8_t *jpeg, size_t size);
