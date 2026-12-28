/* test_msg —— 消息层单测。向量与 core/PROTOCOL.md §2 一一对应。*/

#include <stdio.h>
#include <string.h>

#include "msg.h"

static int fails = 0;

#define CHECK(cond)                                                                                \
    do {                                                                                           \
        if (!(cond)) {                                                                             \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);                        \
            fails++;                                                                               \
        }                                                                                          \
    } while (0)

static size_t hexnibble(char c) {
    return (c <= '9') ? (size_t)(c - '0') : (size_t)(c - 'A' + 10);
}

static size_t parsehex(const char *hex, uint8_t *out, size_t cap) {
    size_t n = 0;
    for (const char *p = hex; p[0] != '\0' && p[1] != '\0' && n < cap; p += 2)
        out[n++] = (uint8_t)(hexnibble(p[0]) * 16 + hexnibble(p[1]));
    return n;
}

int main(void) {
    uint8_t buf[BODY_PAYLOAD_MAX];
    uint8_t expect[BODY_PAYLOAD_MAX];

    /* ---- spec 向量:HELLO ---- */
    body_hello_t hello = {.fw = 1, .w = 320, .h = 172, .codecs = 0x01};
    memcpy(hello.devid, "BODYSIM1", 8);
    int n = body_msg_hello_encode(buf, sizeof buf, &hello);
    CHECK(n == BODY_MSG_HELLO_LEN);
    CHECK(parsehex("01424F445953494D31010000004001AC0001", expect, sizeof expect) == 18);
    CHECK(memcmp(buf, expect, 18) == 0);
    body_hello_t h2;
    CHECK(body_msg_hello_decode(buf, 18, &h2) == 0);
    CHECK(h2.fw == 1 && h2.w == 320 && h2.h == 172 && h2.codecs == 0x01);
    CHECK(memcmp(h2.devid, "BODYSIM1", 8) == 0);
    CHECK(body_msg_hello_decode(buf, 17, &h2) == -1);   /* 长度不符 */
    CHECK(body_msg_hello_encode(buf, 17, &hello) == 0); /* 缓冲不足 */

    /* ---- spec 向量:TOUCH ---- */
    body_touch_t t = {.x = 160, .y = 86, .phase = 0};
    n = body_msg_touch_encode(buf, sizeof buf, &t);
    CHECK(n == BODY_MSG_TOUCH_LEN);
    CHECK(parsehex("02A000560000", expect, sizeof expect) == 6);
    CHECK(memcmp(buf, expect, 6) == 0);
    body_touch_t t2;
    CHECK(body_msg_touch_decode(buf, 6, &t2) == 0);
    CHECK(t2.x == 160 && t2.y == 86 && t2.phase == 0);
    CHECK(body_msg_touch_decode(buf, 5, &t2) == -1);

    /* ---- spec 向量:CANVAS ---- */
    static const uint8_t px[4] = {0xEF, 0xBE, 0x34, 0x12};
    body_canvas_t c = {
        .seq = 7, .x = 0, .y = 0, .w = 2, .h = 1, .codec = 0, .pixels = px, .pixlen = 4};
    n = body_msg_canvas_encode(buf, sizeof buf, &c);
    CHECK(n == 16);
    CHECK(parsehex("010700000000000200010000"
                   "EFBE3412",
                   expect, sizeof expect) == 16);
    CHECK(memcmp(buf, expect, 16) == 0);
    body_canvas_t c2;
    CHECK(body_msg_canvas_decode(buf, 16, &c2) == 0);
    CHECK(c2.seq == 7 && c2.x == 0 && c2.y == 0 && c2.w == 2 && c2.h == 1);
    CHECK(c2.codec == 0 && c2.pixlen == 4 && memcmp(c2.pixels, px, 4) == 0);

    /* CANVAS 拒绝:零尺寸 / 坏长度 / 截断头 */
    body_canvas_t bad = c;
    bad.w = 0;
    CHECK(body_msg_canvas_encode(buf, sizeof buf, &bad) == 0);
    bad = c;
    bad.pixlen = 3;
    CHECK(body_msg_canvas_encode(buf, sizeof buf, &bad) == 0);
    bad = c;
    CHECK(body_msg_canvas_encode(buf, 0, &bad) == 0); /* cap=0 */
    body_msg_canvas_encode(buf, sizeof buf, &bad);
    CHECK(body_msg_canvas_decode(buf, 10, &c2) == -1); /* < 12 头 */
    buf[7] = 0;                                        /* w=0 伪造 */
    buf[8] = 0;
    CHECK(body_msg_canvas_decode(buf, 16, &c2) == -1);

    /* CANVAS 满预算:12 + 4084 = 4096 恰好一帧 */
    body_canvas_t full = {
        .seq = 1, .x = 0, .y = 0, .w = 2042, .h = 1, .codec = 0, .pixels = expect, .pixlen = 4084};
    CHECK(body_msg_canvas_encode(buf, sizeof buf, &full) == BODY_PAYLOAD_MAX);

    /* ---- spec 向量:CANVAS_RET ---- */
    body_canvas_ret_t r = {.seq = 7, .status = 0};
    n = body_msg_canvas_ret_encode(buf, sizeof buf, &r);
    CHECK(n == BODY_MSG_CANVAS_RET_LEN);
    CHECK(parsehex("01070000", expect, sizeof expect) == 4);
    CHECK(memcmp(buf, expect, 4) == 0);
    body_canvas_ret_t r2;
    CHECK(body_msg_canvas_ret_decode(buf, 4, &r2) == 0);
    CHECK(r2.seq == 7 && r2.status == 0);
    CHECK(body_msg_canvas_ret_decode(buf, 3, &r2) == -1);

    if (fails != 0) {
        fprintf(stderr, "test_msg: %d failure(s)\n", fails);
        return 1;
    }
    puts("test_msg OK");
    return 0;
}
