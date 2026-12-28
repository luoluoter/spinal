/* test_frame —— 帧层单测。向量与 core/PROTOCOL.md §1 一一对应,改动先改 spec。*/

#include <stdio.h>
#include <string.h>

#include "frame.h"

static int fails = 0;

#define CHECK(cond)                                                                                \
    do {                                                                                           \
        if (!(cond)) {                                                                             \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);                        \
            fails++;                                                                               \
        }                                                                                          \
    } while (0)

int main(void) {
    /* spec 向量:CRC-16/CCITT-FALSE("123456789") = 0x29B1 */
    CHECK(body_crc16((const uint8_t *)"123456789", 9) == 0x29B1);

    uint8_t buf[BODY_FRAME_MAX];
    body_frame_t f;

    /* roundtrip:零长 payload */
    size_t n = body_frame_encode(buf, sizeof buf, BODY_FTYPE_CMD, NULL, 0);
    CHECK(n == BODY_FRAME_OVERHEAD);
    CHECK(body_frame_decode(buf, n, &f) == n);
    CHECK(f.type == BODY_FTYPE_CMD && f.length == 0 && f.payload == NULL);

    /* roundtrip:最大 payload */
    uint8_t big[BODY_PAYLOAD_MAX];
    for (size_t i = 0; i < sizeof big; i++)
        big[i] = (uint8_t)(i * 7);
    n = body_frame_encode(buf, sizeof buf, BODY_FTYPE_EVENT, big, BODY_PAYLOAD_MAX);
    CHECK(n == BODY_FRAME_MAX);
    CHECK(body_frame_decode(buf, n, &f) == n);
    CHECK(f.type == BODY_FTYPE_EVENT && f.length == BODY_PAYLOAD_MAX);
    CHECK(memcmp(f.payload, big, sizeof big) == 0);

    /* 拒绝:超预算 / 缓冲不足 / NULL payload 带长度 */
    CHECK(body_frame_encode(buf, sizeof buf, BODY_FTYPE_CMD, big, BODY_PAYLOAD_MAX + 1) == 0);
    CHECK(body_frame_encode(buf, 10, BODY_FTYPE_CMD, big, 100) == 0);
    CHECK(body_frame_encode(buf, sizeof buf, BODY_FTYPE_CMD, NULL, 4) == 0);

    /* 损坏检测:payload 翻 1 位 → CRC 拒 */
    n = body_frame_encode(buf, sizeof buf, BODY_FTYPE_CMD, (const uint8_t *)"Hi", 2);
    CHECK(n == BODY_FRAME_OVERHEAD + 2);
    buf[7] ^= 0x01;
    CHECK(body_frame_decode(buf, n, &f) == 0);

    /* 损坏检测:魔数 / 版本 / 截断 */
    n = body_frame_encode(buf, sizeof buf, BODY_FTYPE_CMD, (const uint8_t *)"Hi", 2);
    buf[0] = 'x';
    CHECK(body_frame_decode(buf, n, &f) == 0);

    n = body_frame_encode(buf, sizeof buf, BODY_FTYPE_CMD, (const uint8_t *)"Hi", 2);
    buf[2] = BODY_VERSION + 1;
    CHECK(body_frame_decode(buf, n, &f) == 0);

    n = body_frame_encode(buf, sizeof buf, BODY_FTYPE_CMD, big, 100);
    CHECK(body_frame_decode(buf, n - 1, &f) == 0);

    if (fails != 0) {
        fprintf(stderr, "test_frame: %d failure(s)\n", fails);
        return 1;
    }
    puts("test_frame OK");
    return 0;
}
