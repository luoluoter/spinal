#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum { SPECTRUM_APP = 1, POINTER_APP = 3, POINTER_GAME_APP = 4, PREVIEW_APP = 5 };

void pointer_slot_init(void);
void pointer_slot_refresh(void);
bool pointer_slot_present(uint8_t app);
bool pointer_slot_read(uint8_t app, uint8_t **image, size_t *size);
bool pointer_slot_install(unsigned op, uint8_t app, const uint8_t *data, size_t size);
