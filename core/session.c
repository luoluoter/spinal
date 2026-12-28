#include "session.h"

#include <errno.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>

#include "frame.h"
#include "probe.h"
#include "stream.h"

/* ---- 内置 socket 适配(io_fd) ---- */

static int sock_recv(int fd, uint8_t *buf, size_t n, int timeout_ms) {
    fd_set rf;
    FD_ZERO(&rf);
    FD_SET(fd, &rf);
    struct timeval tv = {.tv_sec = timeout_ms / 1000, .tv_usec = (timeout_ms % 1000) * 1000};
    int r = select(fd + 1, &rf, NULL, NULL, &tv);
    if (r < 0)
        return (errno == EINTR) ? 0 : -2;
    if (r == 0 || !FD_ISSET(fd, &rf))
        return 0;
    ssize_t got = recv(fd, buf, n, 0);
    if (got == 0)
        return -1; /* 对端干净断开:会话正常结束 */
    return (got < 0) ? -2 : (int)got;
}

static int sock_send_all(int fd, const uint8_t *p, size_t n) {
    while (n > 0) {
        ssize_t w = send(fd, p, n, 0);
        if (w <= 0)
            return -1;
        p += w;
        n -= (size_t)w;
    }
    return 0;
}

/* ---- 统一传输门 ---- */

static int io_recv(const body_session_cfg_t *c, uint8_t *buf, size_t n, int ms) {
    if (c->recv != NULL)
        return c->recv(c->io, buf, n, ms);
    return sock_recv(c->io_fd, buf, n, ms);
}

static int io_send_all(const body_session_cfg_t *c, const uint8_t *p, size_t n) {
    if (c->send != NULL)
        return c->send(c->io, p, n);
    return sock_send_all(c->io_fd, p, n);
}

int body_session_send(const body_session_cfg_t *cfg, uint8_t type, const uint8_t *payload,
                      uint16_t len) {
    uint8_t fr[BODY_FRAME_MAX];
    size_t fn = body_frame_encode(fr, sizeof fr, type, payload, len);
    if (fn == 0)
        return -1;
    return io_send_all(cfg, fr, fn);
}

static int send_hello(const body_session_cfg_t *cfg) {
    uint8_t pl[BODY_MSG_HELLO_LEN];
    int n = body_msg_hello_encode(pl, sizeof pl, cfg->hello);
    if (n <= 0)
        return -1;
    return body_session_send(cfg, BODY_FTYPE_EVENT, pl, (uint16_t)n);
}

static int send_ret(const body_session_cfg_t *cfg, uint16_t seq, uint8_t status) {
    body_canvas_ret_t r = {.seq = seq, .status = status};
    uint8_t pl[BODY_MSG_CANVAS_RET_LEN];
    int n = body_msg_canvas_ret_encode(pl, sizeof pl, &r);
    if (n <= 0)
        return -1;
    return body_session_send(cfg, BODY_FTYPE_RET, pl, (uint16_t)n);
}

typedef struct {
    const body_session_cfg_t *cfg;
    body_session_stats_t *stats;
    int rst_streak;     /* 连续拒帧计数(风暴检测) */
    int aborted;        /* 风暴/异常 → 主动终结会话标志 */
    int batching;       /* BEGIN..END 之间:压逐块 RET(END 后汇总一条) */
    uint16_t batch_seq; /* 本帧最后一块 CANVAS 的 seq */
    uint8_t batch_status; /* 本帧最坏 status(0 ok / 1 rejected) */
} sess_ctx_t;

#define RST_STORM_LIMIT 50 /* 连续 50 拒 → 主动断(主机重连重同步) */

#define BODY_CMD_FRAME_BEGIN 0x04 /* 批量帧界(2026-11-23 复活,PROTOCOL.md §2) */
#define BODY_CMD_FRAME_END 0x05

static void on_frame(const body_frame_t *f, void *user) {
    sess_ctx_t *c = user;
    if (f->type != BODY_FTYPE_CMD || f->length < 1)
        return;
    if (f->payload[0] == 0x3f) {
        const char *descriptor = c->cfg->descriptor_json;
        if (f->length == 5 && descriptor != NULL) {
            size_t length = strlen(descriptor);
            if (length <= 1024) {
                uint8_t reply[1029];
                memcpy(reply, f->payload, 5);
                memcpy(reply + 5, descriptor, length);
                if (body_session_send(c->cfg, BODY_FTYPE_RET, reply, (uint16_t)(length + 5)) != 0)
                    c->aborted = 1;
            }
        }
        return;
    }
    if (f->payload[0] == BODY_PROBE_ID) {
        if (body_probe_matches(f->payload, f->length)) {
            uint8_t reply[BODY_PROBE_REPLY_LEN];
            size_t length = body_probe_reply(reply, f->payload);
            if (body_session_send(c->cfg, BODY_FTYPE_RET, reply, (uint16_t)length) != 0)
                c->aborted = 1;
        }
        return;
    }
    if (f->payload[0] != BODY_MSG_CANVAS_ID) {
        if (f->payload[0] == BODY_CMD_FRAME_BEGIN && f->length >= 5) {
            c->batching = 1;
            c->batch_seq = 0;
            c->batch_status = 0;
        } else if (f->payload[0] == BODY_CMD_FRAME_END && f->length >= 1 && c->batching) {
            c->batching = 0;
            if (c->cfg->cmd != NULL)
                if (c->cfg->cmd(c->cfg->cmd_ctx, f) == BODY_BLIT_BUSY && !c->batch_status)
                    c->batch_status = 2;
            send_ret(c->cfg, c->batch_seq, c->batch_status);
            return;
        }
        /* 其余非 CANVAS 命令(如 BACKLIGHT):交 cmd 回调,不回执。*/
        if (c->cfg->cmd != NULL)
            c->cfg->cmd(c->cfg->cmd_ctx, f);
        return;
    }

    uint16_t seq =
        (f->length >= 3) ? (uint16_t)(f->payload[1] | ((uint16_t)f->payload[2] << 8)) : 0;
    body_canvas_t cv;
    int result = -1;
    if (body_msg_canvas_decode(f->payload, f->length, &cv) == 0 &&
        ((c->cfg->hello->codecs >> cv.codec) & 1) != 0 && cv.x + cv.w <= c->cfg->hello->w &&
        cv.y + cv.h <= c->cfg->hello->h && c->cfg->blit != NULL &&
        (result = c->cfg->blit(c->cfg->blit_ctx, &cv)) == 0) {
        if (c->stats != NULL)
            c->stats->ok++;
        c->rst_streak = 0;
        if (c->batching)
            c->batch_seq = cv.seq; /* 批内压 RET,只记尾 seq */
        else
            send_ret(c->cfg, cv.seq, 0); /* 一帧一 RET(D3) */
    } else if (result == BODY_BLIT_BUSY) {
        c->rst_streak = 0;
        if (c->batching) {
            c->batch_seq = seq;
            if (!c->batch_status)
                c->batch_status = 2;
        } else {
            send_ret(c->cfg, seq, 2);
        }
    } else {
        if (c->stats != NULL)
            c->stats->rej++;
        c->rst_streak++;
        if (c->batching) {
            c->batch_seq = seq;
            c->batch_status = 1;
        } else {
            send_ret(c->cfg, seq, 1);
        }
    }
}

int body_session_run(const body_session_cfg_t *cfg, body_session_stats_t *stats) {
    if (cfg == NULL || cfg->hello == NULL || (cfg->recv == NULL && cfg->io_fd < 0))
        return -1;
    int poll_ms = (cfg->poll_ms > 0) ? cfg->poll_ms : 20;
    body_session_stats_t local = {0, 0};

    if (send_hello(cfg) != 0)
        return -1;

    /* 大缓冲不进栈(真机 8KB 栈爆栈前科),也不做函数 static(双神经并发
     * 会话互踩 = 撕裂根因):由 port 分配、经 cfg 传入,会话间互不干扰。*/
    if (cfg->stream == NULL || cfg->rx_buf == NULL || cfg->rx_buf_len < 4096)
        return -1;
    body_stream_init(cfg->stream);
    sess_ctx_t ctx = {.cfg = cfg, .stats = &local, .aborted = 0};

    for (;;) {
        if (ctx.rst_streak >= RST_STORM_LIMIT) {
            /* 拒帧风暴(失步/锁拒洪):主动终结会话——port 侧释放锁并
             * 重新 accept,主机收到断开后重连,字节流从头干净同步。*/
            ctx.aborted = 1;
            break;
        }
        int got = io_recv(cfg, cfg->rx_buf, cfg->rx_buf_len, poll_ms);
        if (got == -1)
            break; /* 对端干净断开:会话正常结束 */
        if (got < 0)
            return -1; /* 本地 IO 错误 */
        if (got > 0)
            body_stream_feed(cfg->stream, cfg->rx_buf, (size_t)got, on_frame, &ctx);

        if (cfg->pump != NULL && cfg->pump(cfg->pump_ctx, cfg) < 0)
            break; /* 设备侧请求终结 */
        if (ctx.aborted)
            break; /* 拒帧风暴:终结(port 显示错误屏并重新 accept) */
    }

    if (stats != NULL)
        *stats = local;
    return ctx.aborted ? -3 : 0; /* -3 = 拒帧风暴终结 */
}
