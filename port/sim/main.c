/* body_sim —— 双模式:
 *   body_sim render [out.bmp]          M1:测试图全链自证(默认)
 *   body_sim serve <port> <dump.bmp>   M2:TCP 单会话服务,stdin 注入触摸,
 *                                      会话结束 dump BMP(e2e/开发用)*/

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "bmp.h"
#include "fb.h"
#include "frame.h"
#include "serve.h"

#define W 320 /* 真实面板分辨率(xiao_s3_lcd147) */
#define H 172

static int render_main(const char *out) {
    body_fb_t *src = body_fb_new(W, H);
    body_fb_t *dst = body_fb_new(W, H); /* 模拟设备侧收端 */
    if (src == NULL || dst == NULL)
        return 1;

    /* 测试图:8 色条 + 1px 白边 + 中央十字 */
    static const uint8_t bars[8][3] = {
        {255, 0, 0},   {0, 255, 0},   {0, 0, 255},     {255, 255, 0},
        {0, 255, 255}, {255, 0, 255}, {255, 255, 255}, {40, 40, 40},
    };
    for (int i = 0; i < 8; i++)
        body_fb_fill(src, i * 40, 0, 40, H, body_rgb565(bars[i][0], bars[i][1], bars[i][2]));
    body_fb_fill(src, 0, 0, W, 1, 0xFFFF);
    body_fb_fill(src, 0, H - 1, W, 1, 0xFFFF);
    body_fb_fill(src, W / 2 - 1, 0, 2, H, 0xFFFF);
    body_fb_fill(src, 0, H / 2 - 1, W, 2, 0xFFFF);

    /* 全链自证:每行序列化 → 编码成帧 → 解码 → 贴进收端帧缓冲。
     * 行 payload = W*2 = 640B ≤ 904B 预算,每行恰好 1 帧。*/
    uint8_t row[W * 2];
    uint8_t wire[BODY_FRAME_MAX];
    unsigned frames = 0;
    size_t wire_bytes = 0;
    for (int y = 0; y < H; y++) {
        for (int x = 0; x < W; x++) {
            uint16_t p = body_fb_get(src, x, y);
            row[2 * x] = (uint8_t)(p & 0xFF);
            row[2 * x + 1] = (uint8_t)(p >> 8);
        }
        size_t n = body_frame_encode(wire, sizeof wire, BODY_FTYPE_CMD, row, (uint16_t)sizeof row);
        if (n == 0) {
            fprintf(stderr, "sim: encode fail at y=%d\n", y);
            return 1;
        }
        body_frame_t f;
        if (body_frame_decode(wire, n, &f) != n) {
            fprintf(stderr, "sim: decode fail at y=%d\n", y);
            return 1;
        }
        if (body_fb_blit_le(dst, 0, y, W, 1, f.payload, f.length) != 0) {
            fprintf(stderr, "sim: blit fail at y=%d\n", y);
            return 1;
        }
        frames++;
        wire_bytes += n;
    }

    /* 收端逐像素对账 */
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++)
            if (body_fb_get(dst, x, y) != body_fb_get(src, x, y)) {
                fprintf(stderr, "sim: pixel mismatch at (%d,%d)\n", x, y);
                return 1;
            }

    if (body_bmp_write(out, dst) != 0) {
        fprintf(stderr, "sim: write %s failed\n", out);
        return 1;
    }

    printf("sim M1 OK: %ux%d, %u frames, %zu wire bytes (%.1fB/frame), -> %s\n", W, H, frames,
           wire_bytes, (double)wire_bytes / frames, out);
    return 0;
}

int main(int argc, char **argv) {
    if (argc > 1 && strcmp(argv[1], "serve") == 0) {
        int port = (argc > 2) ? atoi(argv[2]) : 7788;
        const char *dump = (argc > 3) ? argv[3] : "session.bmp";
        if (port <= 0 || port > 65535) {
            fprintf(stderr, "bad port: %s\n", argv[2]);
            return 1;
        }
        return serve_mode(port, dump);
    }
    return render_main((argc > 1) ? argv[1] : "testpattern.bmp");
}
