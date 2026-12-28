#ifndef BODY_FRAME_H
#define BODY_FRAME_H

#include <stddef.h>
#include <stdint.h>

/* 帧层 —— core/PROTOCOL.md §1 的唯一实现。改动先改 spec。*/

#define BODY_FRAME_MAX 4104 /* 帧总长上限(2026-11-23 重审:减块数降 RTT;PROTOCOL.md §1) */
#define BODY_FRAME_OVERHEAD 8
#define BODY_PAYLOAD_MAX (BODY_FRAME_MAX - BODY_FRAME_OVERHEAD) /* 904 */

#define BODY_VERSION 1

#define BODY_FTYPE_EVENT 0x41 /* 设备 → agent */
#define BODY_FTYPE_CMD 0x42   /* agent → 设备 */
#define BODY_FTYPE_RET 0x43   /* 设备 → agent,回执 */

typedef struct {
    uint8_t type;           /* BODY_FTYPE_* */
    uint16_t length;        /* payload 字节数 */
    const uint8_t *payload; /* 指向解码输入缓冲内部,无须释放;length==0 时为 NULL */
} body_frame_t;

/* CRC-16/CCITT-FALSE:多项式 0x1021,初值 0xFFFF,无反射,无异出。*/
uint16_t body_crc16(const uint8_t *data, size_t n);

/* 编码一帧。返回帧总长;缓冲不足或参数非法返回 0。
 * payload 可为 NULL 当且仅当 len == 0。*/
size_t body_frame_encode(uint8_t *buf, size_t cap, uint8_t type, const uint8_t *payload,
                         uint16_t len);

/* 解码一个完整帧(流式重组属 session,M2)。
 * 魔数/版本/长度/CRC 任一不符返回 0;成功返回帧总长。*/
size_t body_frame_decode(const uint8_t *buf, size_t n, body_frame_t *out);

#endif
