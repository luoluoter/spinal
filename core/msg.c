#include "msg.h"

#include <string.h>

#define ENC_BEGIN(buf, cap, need, id)                                                              \
    do {                                                                                           \
        if (buf == NULL || cap < (need))                                                           \
            return 0;                                                                              \
        buf[0] = (id);                                                                             \
    } while (0)

static void put16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v & 0xFF);
    p[1] = (uint8_t)(v >> 8);
}

static void put32(uint8_t *p, uint32_t v) {
    for (int i = 0; i < 4; i++)
        p[i] = (uint8_t)(v >> (8 * i));
}

static uint16_t get16(const uint8_t *p) {
    return (uint16_t)(p[0] | ((uint16_t)p[1] << 8));
}

static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

int body_msg_hello_encode(uint8_t *buf, size_t cap, const body_hello_t *m) {
    ENC_BEGIN(buf, cap, BODY_MSG_HELLO_LEN, BODY_MSG_HELLO_ID);
    memcpy(buf + 1, m->devid, 8);
    put32(buf + 9, m->fw);
    put16(buf + 13, m->w);
    put16(buf + 15, m->h);
    buf[17] = m->codecs;
    return BODY_MSG_HELLO_LEN;
}

int body_msg_hello_decode(const uint8_t *p, size_t n, body_hello_t *m) {
    if (p == NULL || m == NULL || n != BODY_MSG_HELLO_LEN || p[0] != BODY_MSG_HELLO_ID)
        return -1;
    memcpy(m->devid, p + 1, 8);
    m->fw = get32(p + 9);
    m->w = get16(p + 13);
    m->h = get16(p + 15);
    m->codecs = p[17];
    return 0;
}

int body_msg_touch_encode(uint8_t *buf, size_t cap, const body_touch_t *m) {
    ENC_BEGIN(buf, cap, BODY_MSG_TOUCH_LEN, BODY_MSG_TOUCH_ID);
    put16(buf + 1, m->x);
    put16(buf + 2 + 1, m->y);
    buf[5] = m->phase;
    return BODY_MSG_TOUCH_LEN;
}

int body_msg_touch_decode(const uint8_t *p, size_t n, body_touch_t *m) {
    if (p == NULL || m == NULL || n != BODY_MSG_TOUCH_LEN || p[0] != BODY_MSG_TOUCH_ID)
        return -1;
    m->x = get16(p + 1);
    m->y = get16(p + 3);
    m->phase = p[5];
    return 0;
}

int body_msg_canvas_encode(uint8_t *buf, size_t cap, const body_canvas_t *m) {
    if (buf == NULL || m == NULL || m->w == 0 || m->h == 0 || m->pixels == NULL)
        return 0;
    if (m->codec == BODY_CODEC_RAW && m->pixlen != (size_t)m->w * (size_t)m->h * 2)
        return 0; /* 与 decode 对称的长度校验 */
    size_t need = BODY_MSG_CANVAS_HDR + m->pixlen;
    if (cap < need || need > BODY_PAYLOAD_MAX)
        return 0;
    buf[0] = BODY_MSG_CANVAS_ID;
    put16(buf + 1, m->seq);
    put16(buf + 3, m->x);
    put16(buf + 5, m->y);
    put16(buf + 7, m->w);
    put16(buf + 9, m->h);
    buf[11] = m->codec;
    memcpy(buf + BODY_MSG_CANVAS_HDR, m->pixels, m->pixlen);
    return (int)need;
}

int body_msg_canvas_decode(const uint8_t *p, size_t n, body_canvas_t *m) {
    if (p == NULL || m == NULL || n < BODY_MSG_CANVAS_HDR || p[0] != BODY_MSG_CANVAS_ID)
        return -1;
    m->seq = get16(p + 1);
    m->x = get16(p + 3);
    m->y = get16(p + 5);
    m->w = get16(p + 7);
    m->h = get16(p + 9);
    m->codec = p[11];
    m->pixels = p + BODY_MSG_CANVAS_HDR;
    m->pixlen = n - BODY_MSG_CANVAS_HDR;
    if (m->w == 0 || m->h == 0)
        return -1;
    if (m->codec == BODY_CODEC_RAW && m->pixlen != (size_t)m->w * (size_t)m->h * 2)
        return -1;
    return 0;
}

int body_msg_canvas_ret_encode(uint8_t *buf, size_t cap, const body_canvas_ret_t *m) {
    ENC_BEGIN(buf, cap, BODY_MSG_CANVAS_RET_LEN, BODY_MSG_CANVAS_RET_ID);
    put16(buf + 1, m->seq);
    buf[3] = m->status;
    return BODY_MSG_CANVAS_RET_LEN;
}

int body_msg_canvas_ret_decode(const uint8_t *p, size_t n, body_canvas_ret_t *m) {
    if (p == NULL || m == NULL || n != BODY_MSG_CANVAS_RET_LEN || p[0] != BODY_MSG_CANVAS_RET_ID)
        return -1;
    m->seq = get16(p + 1);
    m->status = p[3];
    return 0;
}
