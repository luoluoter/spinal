#include "bmp.h"

#include <stdio.h>
#include <string.h>

static void put16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v & 0xFF);
    p[1] = (uint8_t)(v >> 8);
}

static void put32(uint8_t *p, uint32_t v) {
    for (int i = 0; i < 4; i++)
        p[i] = (uint8_t)(v >> (8 * i));
}

int body_bmp_write(const char *path, const body_fb_t *fb) {
    if (path == NULL || fb == NULL || fb->px == NULL)
        return -1;

    const int pad = (4 - (fb->w * 3) % 4) % 4;
    const uint32_t row_bytes = (uint32_t)(fb->w * 3 + pad);
    const uint32_t image_bytes = row_bytes * (uint32_t)fb->h;

    uint8_t hdr[54] = {0};
    hdr[0] = 'B';
    hdr[1] = 'M';
    put32(hdr + 2, 54 + image_bytes); /* 文件总长 */
    put32(hdr + 10, 54);              /* 像素数据偏移 */
    put32(hdr + 14, 40);              /* BITMAPINFOHEADER */
    put32(hdr + 18, (uint32_t)fb->w);
    put32(hdr + 22, (uint32_t)fb->h); /* 正值 = bottom-up */
    put16(hdr + 26, 1);               /* planes */
    put16(hdr + 28, 24);              /* bpp */
    put32(hdr + 34, image_bytes);
    put32(hdr + 38, 2835); /* 72 DPI */
    put32(hdr + 42, 2835);

    FILE *fp = fopen(path, "wb");
    if (fp == NULL)
        return -1;
    if (fwrite(hdr, 1, sizeof hdr, fp) != sizeof hdr) {
        fclose(fp);
        return -1;
    }

    uint8_t row[fb->w * 3 + 8]; /* VLA + 余量放 pad;w 有上限(面板级),可接受 */
    for (int y = fb->h - 1; y >= 0; y--) {
        uint8_t *q = row;
        for (int x = 0; x < fb->w; x++) {
            uint16_t p = fb->px[(size_t)y * fb->w + x];
            /* 5/6/5 → 8/8/8,位复制扩展,梯度不失真 */
            uint8_t r5 = (uint8_t)((p >> 11) & 0x1F);
            uint8_t g6 = (uint8_t)((p >> 5) & 0x3F);
            uint8_t b5 = (uint8_t)(p & 0x1F);
            *q++ = (uint8_t)((b5 << 3) | (b5 >> 2)); /* BGR 序 */
            *q++ = (uint8_t)((g6 << 2) | (g6 >> 4));
            *q++ = (uint8_t)((r5 << 3) | (r5 >> 2));
        }
        for (int i = 0; i < pad; i++)
            *q++ = 0;
        if (fwrite(row, 1, (size_t)(fb->w * 3 + pad), fp) != (size_t)(fb->w * 3 + pad)) {
            fclose(fp);
            return -1;
        }
    }
    fclose(fp);
    return 0;
}
