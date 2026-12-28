#ifndef BODY_SIM_BMP_H
#define BODY_SIM_BMP_H

#include "fb.h"

/* RGB565 帧缓冲 → 24bpp BMP(无压缩、零依赖,随处可看/可 diff)。成功返回 0。*/
int body_bmp_write(const char *path, const body_fb_t *fb);

#endif
