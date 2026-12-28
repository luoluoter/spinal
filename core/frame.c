#include "frame.h"

#include <string.h>

uint16_t body_crc16(const uint8_t *data, size_t n) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < n; i++) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (int b = 0; b < 8; b++) {
            if (crc & 0x8000)
                crc = (uint16_t)((crc << 1) ^ 0x1021);
            else
                crc = (uint16_t)(crc << 1);
        }
    }
    return crc;
}

size_t body_frame_encode(uint8_t *buf, size_t cap, uint8_t type, const uint8_t *payload,
                         uint16_t len) {
    if (buf == NULL || (payload == NULL && len != 0) || len > BODY_PAYLOAD_MAX ||
        cap < (size_t)BODY_FRAME_OVERHEAD + len)
        return 0;

    buf[0] = 'b';
    buf[1] = 'o';
    buf[2] = BODY_VERSION;
    buf[3] = type;
    buf[4] = (uint8_t)(len & 0xFF);
    buf[5] = (uint8_t)(len >> 8);
    if (len != 0)
        memcpy(buf + 6, payload, len);

    uint16_t crc = body_crc16(buf, (size_t)6 + len);
    buf[6 + len] = (uint8_t)(crc & 0xFF);
    buf[7 + len] = (uint8_t)(crc >> 8);
    return (size_t)BODY_FRAME_OVERHEAD + len;
}

size_t body_frame_decode(const uint8_t *buf, size_t n, body_frame_t *out) {
    if (buf == NULL || n < BODY_FRAME_OVERHEAD)
        return 0;
    if (buf[0] != 'b' || buf[1] != 'o')
        return 0;
    if (buf[2] != BODY_VERSION)
        return 0;

    uint16_t len = (uint16_t)(buf[4] | ((uint16_t)buf[5] << 8));
    size_t total = (size_t)BODY_FRAME_OVERHEAD + len;
    if (len > BODY_PAYLOAD_MAX || total > n)
        return 0;

    uint16_t crc = body_crc16(buf, (size_t)6 + len);
    if (buf[6 + len] != (uint8_t)(crc & 0xFF) || buf[7 + len] != (uint8_t)(crc >> 8))
        return 0;

    if (out != NULL) {
        out->type = buf[3];
        out->length = len;
        out->payload = (len != 0) ? buf + 6 : NULL;
    }
    return total;
}
