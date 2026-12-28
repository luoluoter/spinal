#include "serve.h"

#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#include "bmp.h"
#include "fb.h"
#include "frame.h"
#include "msg.h"
#include "session.h"

#define SIM_W 320
#define SIM_H 172
#define SIM_CODECS 0x03 /* bit0 raw + bit1 rle16(共用 core 解码) */

typedef struct {
    body_fb_t *fb;
    char line[64];
    size_t llen;
    int stdin_open;
} sim_ctx_t;

/* 会话核心的 blit 落点:贴进内存帧缓冲 */
static int sim_blit(void *ctx, const body_canvas_t *cv) {
    body_fb_t *fb = ctx;
    if (cv->codec == BODY_CODEC_RLE16)
        return body_fb_blit_rle16(fb, cv->x, cv->y, cv->w, cv->h, cv->pixels, cv->pixlen);
    return body_fb_blit_le(fb, cv->x, cv->y, cv->w, cv->h, cv->pixels, cv->pixlen);
}

/* 会话核心的 pump:stdin 非阻塞读 "touch x y phase" 行,上行 TOUCH 帧 */
static int sim_pump(void *ctx, const body_session_cfg_t *cfg) {
    sim_ctx_t *c = ctx;
    if (!c->stdin_open)
        return 0;
    for (;;) {
        char ch;
        ssize_t r = read(STDIN_FILENO, &ch, 1);
        if (r < 0)
            return 0; /* EAGAIN:本轮无数据 */
        if (r == 0) {
            c->stdin_open = 0; /* 触摸源断开,会话继续 */
            return 0;
        }
        if (ch == '\n' || ch == '\r') {
            c->line[c->llen] = '\0';
            int tx, ty, tp;
            if (sscanf(c->line, "touch %d %d %d", &tx, &ty, &tp) == 3 && tx >= 0 && tx < SIM_W &&
                ty >= 0 && ty < SIM_H && tp >= 0 && tp <= 2) {
                body_touch_t t = {.x = (uint16_t)tx, .y = (uint16_t)ty, .phase = (uint8_t)tp};
                uint8_t pl[BODY_MSG_TOUCH_LEN];
                uint8_t fr[BODY_FRAME_MAX];
                int n = body_msg_touch_encode(pl, sizeof pl, &t);
                size_t fn = body_frame_encode(fr, sizeof fr, BODY_FTYPE_EVENT, pl, (uint16_t)n);
                if (n > 0 && fn > 0 &&
                    body_session_send(cfg, BODY_FTYPE_EVENT, pl, (uint16_t)n) != 0)
                    return -1;
            } else if (c->llen > 0) {
                fprintf(stderr, "sim: bad stdin line: %s\n", c->line);
            }
            c->llen = 0;
            continue;
        }
        if (c->llen < sizeof c->line - 1)
            c->llen++;
        c->line[c->llen - 1] = ch;
    }
}

int serve_mode(int port, const char *dump) {
    int srv = socket(AF_INET, SOCK_STREAM, 0);
    if (srv < 0) {
        perror("socket");
        return 1;
    }
    int one = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons((uint16_t)port);
    if (bind(srv, (struct sockaddr *)&addr, sizeof addr) < 0 || listen(srv, 1) < 0) {
        perror("bind/listen");
        return 1;
    }
    fprintf(stderr, "sim: listening on %d\n", port);

    int c = accept(srv, NULL, NULL);
    close(srv);
    if (c < 0) {
        perror("accept");
        return 1;
    }
    fprintf(stderr, "sim: agent connected\n");

    body_fb_t *fb = body_fb_new(SIM_W, SIM_H);
    static body_stream_t st; /* 会话私有(双会话并发不互踩) */
    static uint8_t rx_buf[8192]; /* 帧预算 4104(2026-11-23) */
    sim_ctx_t ctx = {.fb = fb, .llen = 0, .stdin_open = 1};
    int fl = fcntl(STDIN_FILENO, F_GETFL, 0);
    fcntl(STDIN_FILENO, F_SETFL, fl | O_NONBLOCK);

    body_hello_t hello = {.fw = 1, .w = SIM_W, .h = SIM_H, .codecs = SIM_CODECS};
    memcpy(hello.devid, "BODYSIM1", 8);

    const body_session_cfg_t cfg = {
        .hello = &hello,
        .blit = sim_blit,
        .blit_ctx = fb,
        .pump = sim_pump,
        .pump_ctx = &ctx,
        .poll_ms = 20,
        .io_fd = c,
        .stream = &st,
        .rx_buf = rx_buf,
        .rx_buf_len = sizeof rx_buf,
    };
    body_session_stats_t stats = {0, 0};
    int rc = body_session_run(&cfg, &stats);

    close(c);
    if (body_bmp_write(dump, fb) != 0) {
        fprintf(stderr, "sim: dump %s failed\n", dump);
        return 1;
    }
    fprintf(stderr, "sim: session end rc=%d errno=%d, %u ok / %u rejected, dumped %s\n", rc, errno,
            stats.ok, stats.rej, dump);
    body_fb_free(fb);
    return 0;
}
