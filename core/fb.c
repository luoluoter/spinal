#include "fb.h"

#include <stdlib.h>

static void clip_rect(int *x, int *y, int *w, int *h, int W, int H) {
    if (*x < 0) {
        *w += *x;
        *x = 0;
    }
    if (*y < 0) {
        *h += *y;
        *y = 0;
    }
    if (*w > W - *x)
        *w = W - *x;
    if (*h > H - *y)
        *h = H - *y;
}

uint16_t body_rgb565(uint8_t r, uint8_t g, uint8_t b) {
    return (uint16_t)(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
}

body_fb_t *body_fb_new(int w, int h) {
    if (w <= 0 || h <= 0)
        return NULL;
    body_fb_t *fb = malloc(sizeof(*fb));
    if (fb == NULL)
        return NULL;
    fb->w = w;
    fb->h = h;
    fb->px = calloc((size_t)w * (size_t)h, sizeof(uint16_t));
    if (fb->px == NULL) {
        free(fb);
        return NULL;
    }
    return fb;
}

void body_fb_free(body_fb_t *fb) {
    if (fb == NULL)
        return;
    free(fb->px);
    free(fb);
}

void body_fb_fill(body_fb_t *fb, int x, int y, int w, int h, uint16_t c) {
    if (fb == NULL)
        return;
    clip_rect(&x, &y, &w, &h, fb->w, fb->h);
    if (w <= 0 || h <= 0)
        return;
    for (int r = y; r < y + h; r++)
        for (int q = x; q < x + w; q++)
            fb->px[(size_t)r * fb->w + q] = c;
}

int body_fb_blit_le(body_fb_t *fb, int x, int y, int w, int h, const uint8_t *le, size_t n) {
    if (fb == NULL || le == NULL || w <= 0 || h <= 0)
        return -1;
    if (n < (size_t)w * (size_t)h * 2)
        return -1; /* 源必须完整覆盖原矩形 */

    int w0 = w; /* 原矩形宽 = 源行跨距 */
    int sx = (x < 0) ? -x : 0;
    int sy = (y < 0) ? -y : 0;
    clip_rect(&x, &y, &w, &h, fb->w, fb->h);
    if (w <= 0 || h <= 0)
        return 0; /* 完全出界:无事可做,不算错 */

    for (int r = 0; r < h; r++) {
        const uint8_t *src = le + 2 * ((size_t)(sy + r) * (size_t)w0 + (size_t)sx);
        uint16_t *dst = fb->px + (size_t)(y + r) * fb->w + x;
        for (int q = 0; q < w; q++)
            dst[q] = (uint16_t)(src[2 * q] | ((uint16_t)src[2 * q + 1] << 8));
    }
    return 0;
}

uint16_t body_fb_get(const body_fb_t *fb, int x, int y) {
    if (fb == NULL || x < 0 || y < 0 || x >= fb->w || y >= fb->h)
        return 0;
    return fb->px[(size_t)y * fb->w + x];
}

int body_fb_blit_rle16(body_fb_t *fb, int x, int y, int w, int h, const uint8_t *le, size_t n) {
    if (fb == NULL || le == NULL || w <= 0 || h <= 0)
        return -1;
    if (n < 4 || (n & 3) != 0) /* 每对 4 字节,长度必须 4 的倍数 */
        return -1;

    int sx = (x < 0) ? -x : 0;
    int sy = (y < 0) ? -y : 0;
    int w0 = w, h0 = h;
    clip_rect(&x, &y, &w, &h, fb->w, fb->h);
    if (w <= 0 || h <= 0)
        return 0; /* 完全出界:无事可做 */

    /* 行主流展开;总像素数必须恰好 w0*h0 */
    int total = w0 * h0;
    int p = 0;
    for (size_t o = 0; o + 4 <= n; o += 4) {
        int run = le[o] | (le[o + 1] << 8);
        int v = le[o + 2] | (le[o + 3] << 8);
        if (run <= 0 || p + run > total)
            return -1;
        for (int i = 0; i < run; i++, p++) {
            int tx = (p % w0) - sx, ty = (p / w0) - sy;
            if (tx >= 0 && tx < w && ty >= 0 && ty < h)
                fb->px[(size_t)(y + ty) * fb->w + (x + tx)] = (uint16_t)v;
        }
    }
    return (p == total) ? 0 : -1;
}
