#ifndef BODY_FB_H
#define BODY_FB_H

#include <stddef.h>
#include <stdint.h>

/* RGB565 帧缓冲,行主序,主机端 u16 语义。
 * 线格式(raw RGB565 小端字节)只出现在 blit_le 入口 —— 与 codec 0 逐字节相同,
 * 设备/sim 收到即贴,零转换。canvas 解码(M2)的落点就是这里。*/

typedef struct {
    int w, h;
    uint16_t *px; /* w*h 个 u16 */
} body_fb_t;

body_fb_t *body_fb_new(int w, int h);
void body_fb_free(body_fb_t *fb);

uint16_t body_rgb565(uint8_t r, uint8_t g, uint8_t b);

/* 填充矩形,自动裁剪到界内。*/
void body_fb_fill(body_fb_t *fb, int x, int y, int w, int h, uint16_t c);

/* LE 字节流(线格式)按行主序贴进矩形。
 * 源必须完整覆盖原矩形(n ≥ w*h*2,不足拒绝,不半贴);目标自动裁剪。
 * 返回 0 成功(含完全出界=无事),-1 参数/源非法。*/
int body_fb_blit_le(body_fb_t *fb, int x, int y, int w, int h, const uint8_t *le, size_t n);

/* RLE16 流(run u16 LE + value u16 LE 对)按行主序展开进矩形。
 * 展开总量必须恰好填满矩形(多=溢出拒,少=欠收拒);目标自动裁剪同上。
 * 返回语义同 blit_le。*/
int body_fb_blit_rle16(body_fb_t *fb, int x, int y, int w, int h, const uint8_t *le, size_t n);

/* 读像素;越界返回 0。*/
uint16_t body_fb_get(const body_fb_t *fb, int x, int y);

#endif
