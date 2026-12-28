#pragma once
#include <stdbool.h>
#include "fb.h"

bool canvas_elf_present(void);
bool canvas_elf_remove(void);
size_t canvas_elf_size(void);
bool lcd_app_storage_space(size_t *total, size_t *used, bool initialize);
bool canvas_elf_start(body_fb_t *fb);
void canvas_elf_sample_touch(void);
void canvas_elf_tick(body_fb_t *fb);
void canvas_elf_stop(void);
int canvas_elf_install(unsigned op, const unsigned char *data, unsigned size);
