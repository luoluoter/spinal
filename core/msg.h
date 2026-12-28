#ifndef BODY_MSG_H
#define BODY_MSG_H

#include <stddef.h>
#include <stdint.h>

#include "frame.h" /* 帧预算常量(BODY_PAYLOAD_MAX) */

/* 消息层 —— core/PROTOCOL.md §2 的唯一实现。改动先改 spec。
 * 约定:encode/decode 的缓冲均含子命令 id 首字节,直接挂到帧层 payload。*/

/* EVENT 子命令 id */
#define BODY_MSG_HELLO_ID 0x01
#define BODY_MSG_TOUCH_ID 0x02
/* CMD 子命令 id */
#define BODY_MSG_CANVAS_ID 0x01
/* RET 子命令 id */
#define BODY_MSG_CANVAS_RET_ID 0x01

/* 传感器事件子命令 id(EVENT 帧,设备→agent) */
#define BODY_MSG_IMU_ID 0x03   /* ax i16 ay i16 az i16 gx i16 gy i16 gz i16 */
#define BODY_MSG_BTN_ID 0x04   /* button u8 state u8 */
#define BODY_MSG_BATT_ID 0x05  /* mv u16 pct u8 */
#define BODY_MSG_SOUND_ID 0x06 /* rms u16 */
#define BODY_MSG_AUDIO_ID 0x07 /* PCM 16k/16bit/mono 原始样本(ear 模式,载荷不含 id) */
#define BODY_MSG_EE05_STATUS_ID 0x08 /* EVENT: tracked refresh and device status */
#define BODY_MSG_EE05_LINK_RET_ID 0x09
/* CMD 子命令 */
#define BODY_MSG_EE05_QUERY_ID 0x09
#define BODY_MSG_EE05_LINK_ID 0x0A
#define BODY_MSG_BACKLIGHT_ID 0x03 /* percent u8 */
#define BODY_MSG_FRAME_B_ID 0x04   /* w u16 h u16 — 批量帧开始 */
#define BODY_MSG_FRAME_E_ID 0x05   /* 无载荷 — 整帧上屏 */

/* codec */
#define BODY_CODEC_RAW 0
#define BODY_CODEC_RLE16 1 /* 格式已定义,未实现;caps 位不置即不存在 */
#define BODY_CODEC_ZLIB565 2 /* zlib-compressed RGB565 in panel byte order (BE) */

#define BODY_MSG_HELLO_LEN 18
#define BODY_MSG_TOUCH_LEN 6
#define BODY_MSG_CANVAS_RET_LEN 4
#define BODY_MSG_CANVAS_HDR 12 /* id + seq + x/y/w/h + codec */

typedef struct {
    uint8_t devid[8];
    uint32_t fw;
    uint16_t w, h;
    uint8_t codecs; /* bit0 raw */
} body_hello_t;

typedef struct {
    uint16_t x, y;
    uint8_t phase; /* 0 down / 1 move / 2 up */
} body_touch_t;

typedef struct {
    uint16_t seq, x, y, w, h;
    uint8_t codec;
    const uint8_t *pixels; /* 指向解码输入内部 */
    size_t pixlen;
} body_canvas_t;

typedef struct {
    uint16_t seq;
    uint8_t status; /* 0 ok / 1 rejected */
} body_canvas_ret_t;

/* encode 返回 payload 长度,错误返回 0;decode 返回 0,错误返回 -1。*/
int body_msg_hello_encode(uint8_t *buf, size_t cap, const body_hello_t *m);
int body_msg_hello_decode(const uint8_t *p, size_t n, body_hello_t *m);

int body_msg_touch_encode(uint8_t *buf, size_t cap, const body_touch_t *m);
int body_msg_touch_decode(const uint8_t *p, size_t n, body_touch_t *m);

int body_msg_canvas_encode(uint8_t *buf, size_t cap, const body_canvas_t *m);
int body_msg_canvas_decode(const uint8_t *p, size_t n, body_canvas_t *m);

int body_msg_canvas_ret_encode(uint8_t *buf, size_t cap, const body_canvas_ret_t *m);
int body_msg_canvas_ret_decode(const uint8_t *p, size_t n, body_canvas_ret_t *m);

#endif
