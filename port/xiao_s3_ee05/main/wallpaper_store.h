#ifndef EE05_WALLPAPER_STORE_H
#define EE05_WALLPAPER_STORE_H

#include <stdbool.h>
#include <stddef.h>
#include "ee05_wallpaper_abi.h"

void wallpaper_store_init(void);
uint8_t wallpaper_store_mask(void);
uint32_t wallpaper_store_crc(uint8_t slot);
const uint8_t *wallpaper_store_read(void *context, uint8_t slot);
bool wallpaper_store_read_chunk(uint8_t slot, size_t start, uint8_t *data, size_t size);
bool wallpaper_store_clear(uint8_t slot);
bool wallpaper_store_begin(uint8_t slot, uint32_t crc);
bool wallpaper_store_append(uint8_t slot, const uint8_t *data, size_t size);
bool wallpaper_store_commit(uint8_t slot);
void wallpaper_store_abort(void);

#endif
