/* test_fb —— 帧缓冲单测:裁剪语义 / LE 线格式 / 源完整性。*/

#include <stdio.h>

#include "fb.h"

static int fails = 0;

#define CHECK(cond)                                                                                \
    do {                                                                                           \
        if (!(cond)) {                                                                             \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);                        \
            fails++;                                                                               \
        }                                                                                          \
    } while (0)

int main(void) {
    /* rgb565 锚点:手算值 */
    CHECK(body_rgb565(0, 0, 0) == 0x0000);
    CHECK(body_rgb565(255, 255, 255) == 0xFFFF);
    CHECK(body_rgb565(216, 168, 87) == 0xDD4A);

    body_fb_t *fb = body_fb_new(4, 4);
    CHECK(fb != NULL);

    /* fill:负原点裁剪后覆盖全屏 */
    body_fb_fill(fb, -2, -2, 8, 8, 0x1234);
    for (int y = 0; y < 4; y++)
        for (int x = 0; x < 4; x++)
            CHECK(body_fb_get(fb, x, y) == 0x1234);

    /* fill:越右界截断,右侧不带脏 */
    body_fb_fill(fb, 3, 0, 4, 1, 0xBEEF);
    CHECK(body_fb_get(fb, 3, 0) == 0xBEEF);
    CHECK(body_fb_get(fb, 2, 0) == 0x1234);

    /* get:越界返回 0 */
    CHECK(body_fb_get(fb, -1, 0) == 0);
    CHECK(body_fb_get(fb, 0, -1) == 0);
    CHECK(body_fb_get(fb, 4, 0) == 0);
    CHECK(body_fb_get(fb, 0, 4) == 0);

    /* blit_le:2×2 源,LE 字节序 */
    static const uint8_t src[8] = {0xEF, 0xBE, 0x00, 0x00, 0x34, 0x12, 0xAB, 0xCD};
    body_fb_fill(fb, 0, 0, 4, 4, 0);
    CHECK(body_fb_blit_le(fb, 1, 1, 2, 2, src, sizeof src) == 0);
    CHECK(body_fb_get(fb, 1, 1) == 0xBEEF);
    CHECK(body_fb_get(fb, 2, 1) == 0x0000);
    CHECK(body_fb_get(fb, 1, 2) == 0x1234);
    CHECK(body_fb_get(fb, 2, 2) == 0xCDAB);
    CHECK(body_fb_get(fb, 0, 0) == 0); /* 贴图区外不受影响 */

    /* blit_le:源不足 → 拒绝,不半贴 */
    body_fb_fill(fb, 0, 0, 4, 4, 0);
    CHECK(body_fb_blit_le(fb, 0, 0, 2, 2, src, 4) == -1);
    CHECK(body_fb_get(fb, 0, 0) == 0);

    /* blit_le:负原点部分出界 → 源按原点偏移正确对应 */
    body_fb_fill(fb, 0, 0, 4, 4, 0);
    CHECK(body_fb_blit_le(fb, -1, -1, 2, 2, src, sizeof src) == 0);
    CHECK(body_fb_get(fb, 0, 0) == 0xCDAB); /* 源 (1,1) 落到目标 (0,0) */
    CHECK(body_fb_get(fb, 1, 0) == 0);
    CHECK(body_fb_get(fb, 0, 1) == 0);

    /* 完全出界:成功无事 */
    CHECK(body_fb_blit_le(fb, 10, 10, 2, 2, src, sizeof src) == 0);

    /* ---- RLE16 展开 ---- */
    {
        body_fb_t *f2 = body_fb_new(6, 4);
        /* 2x2 全 BEEF:run=4 value=0xBEEF(LE 对) */
        static const uint8_t r1[] = {0x04, 0x00, 0xEF, 0xBE};
        CHECK(body_fb_blit_rle16(f2, 0, 0, 2, 2, r1, sizeof r1) == 0);
        CHECK(body_fb_get(f2, 0, 0) == 0xBEEF && body_fb_get(f2, 1, 1) == 0xBEEF);
        CHECK(body_fb_get(f2, 2, 0) == 0);
        /* 欠收:run=3 却要填 2x2 */
        static const uint8_t r2[] = {0x03, 0x00, 0xEF, 0xBE};
        CHECK(body_fb_blit_rle16(f2, 2, 0, 2, 2, r2, sizeof r2) == -1);
        /* 溢出:run=5 填 2x2 */
        static const uint8_t r3[] = {0x05, 0x00, 0xEF, 0xBE};
        CHECK(body_fb_blit_rle16(f2, 2, 0, 2, 2, r3, sizeof r3) == -1);
        /* 多对混合恰好填满 2x3:run2=AAAA + run4=1234 */
        static const uint8_t r4[] = {0x02, 0x00, 0xAA, 0xAA, 0x04, 0x00, 0x34, 0x12};
        CHECK(body_fb_blit_rle16(f2, 4, 0, 2, 3, r4, sizeof r4) == 0);
        CHECK(body_fb_get(f2, 4, 0) == 0xAAAA && body_fb_get(f2, 5, 1) == 0x1234);
        body_fb_free(f2);
    }

    body_fb_free(fb);

    if (fails != 0) {
        fprintf(stderr, "test_fb: %d failure(s)\n", fails);
        return 1;
    }
    puts("test_fb OK");
    return 0;
}
