#include "stream.h"

#include <string.h>

void body_stream_init(body_stream_t *s) {
    if (s == NULL)
        return;
    s->len = 0;
}

size_t body_stream_feed(body_stream_t *s, const uint8_t *data, size_t n,
                        void (*on_frame)(const body_frame_t *f, void *user), void *user) {
    if (s == NULL || data == NULL || on_frame == NULL)
        return 0;
    if (s->len > BODY_STREAM_BUF)
        return 0; /* 不应发生:防御 */

    size_t emitted = 0;
    while (n > 0) {
        size_t space = BODY_STREAM_BUF - s->len;
        size_t take = (n < space) ? n : space;
        memcpy(s->buf + s->len, data, take);
        s->len += take;
        data += take;
        n -= take;

        /* 尽量消费缓冲中的完整帧 */
        for (;;) {
            if (s->len < 6)
                break; /* 头都不齐 */
            if (s->buf[0] != 'b' || s->buf[1] != 'o') {
                /* 魔数不符:滑掉 1 字节重新对齐 */
                memmove(s->buf, s->buf + 1, s->len - 1);
                s->len--;
                continue;
            }
            uint16_t len = (uint16_t)(s->buf[4] | ((uint16_t)s->buf[5] << 8));
            if (len > BODY_PAYLOAD_MAX) {
                /* 长度字段非法:当魔数误命中,滑 1 字节重对齐 */
                memmove(s->buf, s->buf + 1, s->len - 1);
                s->len--;
                continue;
            }
            size_t total = (size_t)BODY_FRAME_OVERHEAD + len;
            if (s->len < total)
                break; /* 半帧,等更多字节 */

            body_frame_t f;
            if (body_frame_decode(s->buf, total, &f) == total) {
                on_frame(&f, user);
                emitted++;
            }
            /* 魔数对但版本/CRC 错:整帧丢弃 */
            memmove(s->buf, s->buf + total, s->len - total);
            s->len -= total;
        }

        if (take == 0 && n > 0)
            break; /* 缓冲满且无法消费:防御,不死循环 */
    }
    return emitted;
}
