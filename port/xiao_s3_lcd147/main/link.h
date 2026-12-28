#ifndef BODY_LINK_H
#define BODY_LINK_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"
#include "session.h"

/* 通道装配层:serial/wifi 共用一份会话服务循环,
 * 传输差异全部收进 ops —— "一份通道装配,两份纯传输"。*/

typedef struct {
    void *(*accept)(void); /* 等待一个对端,返回 io 句柄;NULL=本轮无 */
    int (*recv)(void *io, uint8_t *buf, size_t n, int timeout_ms);
    int (*send)(void *io, const uint8_t *buf, size_t n);
    void (*close)(void *io);
    int (*pump)(void *io,
                const body_session_cfg_t *cfg); /* 通常=device_pump;串口包一层 HELLO 重发 */
} link_ops_t;

/* 永不返回;由各传输的专属任务调用。 */
void link_serve(const link_ops_t *ops, const char *tag);

esp_err_t link_store_nerve(const char *nerve);
esp_err_t link_store_nerve_trial(const char *nerve);

/* 文本配网行喂入(SCAN/WIFI:/NERVE:/SLOT:);serial/wifi 双链共用。
 * 首字节非帧魔数的会话为文本窗口,recv 侧自行判定后喂入。 */
void link_text_feed(const uint8_t *buf, int len, void *io, bool physical_usb,
                    int (*send_reply)(void *, const uint8_t *, size_t));

#endif
