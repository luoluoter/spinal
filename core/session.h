#ifndef BODY_SESSION_H
#define BODY_SESSION_H

#include <stddef.h>
#include <stdint.h>

#include "msg.h"

#define BODY_BLIT_BUSY 1
#include "stream.h"

/* 会话核心 —— 单会话公共骨架,sim 与 xiao(TCP/串口)共用。
 * 消费者已到第三个(socket / USB 串口 / 未来 BLE),io 抽象名正言顺。
 *
 * 语义(core/PROTOCOL.md §2):连接即会话;HELLO 立发;CANVAS 统一校验
 * (codec 支持位 + 尺寸边界 vs hello 声明)→ blit 落点 → 逐帧 CANVAS_RET;
 * 未知消息忽略;pump 每轮调用,供设备上行触摸等事件。*/

struct body_session_cfg;
typedef struct body_session_cfg body_session_cfg_t;

typedef struct {
    unsigned ok;  /* 回执 status=0 的帧数 */
    unsigned rej; /* 回执 status=1 的帧数 */
} body_session_stats_t;

/* 把一张合法 canvas 落到屏/帧缓冲。返回 0=ok，BODY_BLIT_BUSY=资源占用，负值=rejected。*/
typedef int (*body_blit_fn)(void *ctx, const body_canvas_t *cv);

/* 每轮循环调用(空闲时每 poll_ms 一次),可经 body_session_send 上行事件帧。
 * 返回 <0 = 主动终结会话。*/
typedef int (*body_pump_fn)(void *ctx, const body_session_cfg_t *cfg);

/* 非 CANVAS 的 CMD 帧回调(如 BACKLIGHT)。返回 0=已处理。*/
typedef int (*body_cmd_fn)(void *ctx, const body_frame_t *f);

/* 传输收:timeout_ms 内收 ≥1 字节,返回字节数;0=超时;-1=对端干净断开;
 * -2=本地 IO 错误。*/
typedef int (*body_io_recv_fn)(void *io, uint8_t *buf, size_t n, int timeout_ms);
/* 传输发:全部发出返回 0;-1=错误。*/
typedef int (*body_io_send_fn)(void *io, const uint8_t *buf, size_t n);

struct body_session_cfg {
    const body_hello_t *hello; /* 对外宣告的身份与能力(w/h/codecs) */
    const char *descriptor_json; /* Optional static UTF-8 organ descriptor. */
    body_blit_fn blit;
    void *blit_ctx;
    body_pump_fn pump;
    void *pump_ctx;
    body_cmd_fn cmd; /* 非 CANVAS 命令回调,可为 NULL */
    void *cmd_ctx;
    int poll_ms; /* 传输收超时 = pump 心跳周期;<=0 取 20 */
    /* 传输:自定义 io 优先;留空则 io_fd 走内置 socket 适配 */
    body_io_recv_fn recv;
    body_io_send_fn send;
    void *io;
    int io_fd;
    /* 会话私有流状态(双神经并发时各自持有;由 port 分配,通常 static)
     * —— 曾用函数级 static 被两个并发会话互踩,帧流损坏 = 撕裂/超时根因 */
    body_stream_t *stream; /* 流重组状态 */
    uint8_t *rx_buf;       /* 收包缓冲 */
    size_t rx_buf_len;
};

/* 阻塞运行直到对端断开或 pump 请求终结。
 * 返回 0=对端正常断开,-1=本地 IO 错误。stats 可为 NULL。*/
/* 返回 0=正常结束; -1=参数错/本地 IO; -3=拒帧风暴终结(port 应显示
 * 错误画面并重新 accept —— 主机断开后会自动重连重同步)。*/
int body_session_run(const body_session_cfg_t *cfg, body_session_stats_t *stats);

/* pump 等回调的上行通道:经会话当前传输发一帧。0=成功。*/
int body_session_send(const body_session_cfg_t *cfg, uint8_t type, const uint8_t *payload,
                      uint16_t len);

#endif
