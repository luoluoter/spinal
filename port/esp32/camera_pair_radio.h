#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_wifi.h"
#include "camera_preview_wire.h"

typedef struct {
    char ssid[BODY_CAMERA_PAIR_SSID_LEN + 1];
    char token[BODY_PREVIEW_TOKEN_SIZE + 1];
} camera_radio_binding_t;

bool camera_radio_start(wifi_interface_t interface);
void camera_radio_stop(void);
bool camera_radio_request(const uint8_t recipient[6]);
bool camera_radio_receive_request(void);
void camera_radio_clear_request(void);
bool camera_radio_approve(const camera_radio_binding_t *binding);
bool camera_radio_receive_binding(camera_radio_binding_t *binding);
#ifdef BODY_LENS_WATCHER
void camera_radio_lens_status(uint8_t out[2]);
#endif
