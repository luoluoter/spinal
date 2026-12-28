#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

typedef enum {
    CAMERA_STORE_UNAVAILABLE,
    CAMERA_STORE_SD,
    CAMERA_STORE_INTERNAL,
} camera_store_kind_t;

typedef struct {
    camera_store_kind_t kind;
} camera_store_t;

/* Open and use the store from the camera worker. */
esp_err_t camera_store_open(camera_store_t *store);
esp_err_t camera_store_available(const camera_store_t *store, uint64_t *bytes);
esp_err_t camera_store_save(const camera_store_t *store, uint32_t id,
                             const uint8_t *jpeg, size_t size);
esp_err_t camera_store_read(const camera_store_t *store, uint32_t id,
                             uint8_t *jpeg, size_t capacity, size_t *size);
esp_err_t camera_store_adjacent(const camera_store_t *store, uint32_t id,
                                 bool newer, uint32_t *match);
esp_err_t camera_store_delete(const camera_store_t *store, uint32_t id);
