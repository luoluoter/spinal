#ifndef BODY_STREAM_H
#define BODY_STREAM_H

#include <stddef.h>

#include "frame.h"

/* 流式重组 —— core/PROTOCOL.md §3。平台无关,sim/设备共用。*/

#define BODY_STREAM_BUF (BODY_FRAME_MAX * 2)

typedef struct {
    uint8_t buf[BODY_STREAM_BUF];
    size_t len;
} body_stream_t;

void body_stream_init(body_stream_t *s);

/* 喂入 n 字节;每凑齐一个合法完整帧回调一次 on_frame(user, frame)
 * (frame->payload 指向流内部缓冲,回调内有效,回调后失效)。
 * 返回本次喂入吐出的帧数。规则见 spec §3。*/
size_t body_stream_feed(body_stream_t *s, const uint8_t *data, size_t n,
                        void (*on_frame)(const body_frame_t *f, void *user), void *user);

#endif
