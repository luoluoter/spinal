/* test_stream —— 流式重组单测:随机切分 / 垃圾重入 / 坏帧丢弃 / 半帧保持。*/

#include <stdio.h>
#include <string.h>

#include "frame.h"
#include "stream.h"

static int fails = 0;

#define CHECK(cond)                                                                                \
    do {                                                                                           \
        if (!(cond)) {                                                                             \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);                        \
            fails++;                                                                               \
        }                                                                                          \
    } while (0)

#define MAXCAP 8
static body_frame_t got[MAXCAP];
static size_t got_n;

static uint8_t keep[MAXCAP][BODY_PAYLOAD_MAX]; /* 每槽独立续命缓冲 */

static void on_frame(const body_frame_t *f, void *user) {
    (void)user;
    if (got_n < MAXCAP) {
        got[got_n] = *f;
        if (f->length > 0) {
            memcpy(keep[got_n], f->payload, f->length);
            got[got_n].payload = keep[got_n];
        }
        got_n++;
    }
}

/* 确定性伪随机(测试可复现) */
static unsigned seed = 12345;
static unsigned nxt(void) {
    seed = seed * 1103515245 + 12345;
    return (seed >> 16) & 0x7FFF;
}

int main(void) {
    uint8_t wire[BODY_FRAME_MAX * 4];
    size_t total = 0;

    /* 造 5 个帧串起来:0 长 / 小 / 中 / 大 / 小 */
    uint8_t big[BODY_PAYLOAD_MAX];
    for (size_t i = 0; i < sizeof big; i++)
        big[i] = (uint8_t)(i * 13);
    static const uint8_t a[] = {1, 2, 3};
    total += body_frame_encode(wire + total, sizeof wire - total, BODY_FTYPE_CMD, NULL, 0);
    total += body_frame_encode(wire + total, sizeof wire - total, BODY_FTYPE_EVENT, a, sizeof a);
    total += body_frame_encode(wire + total, sizeof wire - total, BODY_FTYPE_RET, a, 2);
    total +=
        body_frame_encode(wire + total, sizeof wire - total, BODY_FTYPE_CMD, big, BODY_PAYLOAD_MAX);
    total += body_frame_encode(wire + total, sizeof wire - total, BODY_FTYPE_EVENT, a, 1);
    CHECK(total > 0);

    /* 1) 整块喂入 */
    body_stream_t s;
    body_stream_init(&s);
    got_n = 0;
    CHECK(body_stream_feed(&s, wire, total, on_frame, NULL) == 5);
    CHECK(got_n == 5);
    CHECK(got[0].length == 0 && got[1].length == 3 && got[2].length == 2);
    CHECK(got[3].length == BODY_PAYLOAD_MAX && got[4].length == 1);
    CHECK(memcmp(got[3].payload, big, BODY_PAYLOAD_MAX) == 0);

    /* 2) 逐字节喂入(最碎切分) */
    body_stream_init(&s);
    got_n = 0;
    size_t frames = 0;
    for (size_t i = 0; i < total; i++)
        frames += body_stream_feed(&s, wire + i, 1, on_frame, NULL);
    CHECK(frames == 5);
    CHECK(got_n == 5);

    /* 3) 随机块切分 */
    body_stream_init(&s);
    got_n = 0;
    frames = 0;
    {
        size_t off = 0;
        while (off < total) {
            size_t take = 1 + nxt() % 200;
            if (take > total - off)
                take = total - off;
            frames += body_stream_feed(&s, wire + off, take, on_frame, NULL);
            off += take;
        }
    }
    CHECK(frames == 5);
    CHECK(got_n == 5);

    /* 4) 帧间夹垃圾:能重入对齐 */
    uint8_t mix[BODY_FRAME_MAX * 4];
    size_t mlen = 0;
    const uint8_t junk[] = {0xFF, 0x00, 'x', 0x62};
    memcpy(mix + mlen, junk, sizeof junk);
    mlen += sizeof junk;
    mlen += body_frame_encode(mix + mlen, sizeof mix - mlen, BODY_FTYPE_CMD, a, sizeof a);
    const uint8_t junk2[] = {'o', 0x99, 0x99};
    memcpy(mix + mlen, junk2, sizeof junk2);
    mlen += sizeof junk2;
    body_stream_init(&s);
    got_n = 0;
    CHECK(body_stream_feed(&s, mix, mlen, on_frame, NULL) == 1);
    CHECK(got_n == 1 && got[0].length == 3);

    /* 5) 坏 CRC 帧:整帧丢弃,后续帧仍可解 */
    uint8_t two[BODY_FRAME_MAX * 2];
    size_t tn = body_frame_encode(two, sizeof two, BODY_FTYPE_CMD, a, 3);
    tn += body_frame_encode(two + tn, sizeof two - tn, BODY_FTYPE_RET, a, 2);
    two[7] ^= 0xFF; /* 破坏第一帧 payload → CRC 拒 */
    body_stream_init(&s);
    got_n = 0;
    CHECK(body_stream_feed(&s, two, tn, on_frame, NULL) == 1);
    CHECK(got_n == 1 && got[0].type == BODY_FTYPE_RET);

    /* 6) 半帧保持:喂一半,无输出;补齐后出帧 */
    uint8_t one[BODY_FRAME_MAX];
    size_t on = body_frame_encode(one, sizeof one, BODY_FTYPE_CMD, a, 3);
    body_stream_init(&s);
    got_n = 0;
    CHECK(body_stream_feed(&s, one, on / 2, on_frame, NULL) == 0);
    CHECK(got_n == 0);
    CHECK(body_stream_feed(&s, one + on / 2, on - on / 2, on_frame, NULL) == 1);
    CHECK(got_n == 1);

    if (fails != 0) {
        fprintf(stderr, "test_stream: %d failure(s)\n", fails);
        return 1;
    }
    puts("test_stream OK");
    return 0;
}
