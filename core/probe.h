#ifndef BODY_PROBE_H
#define BODY_PROBE_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "protocol_version.h"

#ifdef ESP_PLATFORM
#include "esp_app_desc.h"
#endif

#define BODY_PROBE_ID 0x3e
#define BODY_PROBE_VERSION_LEN 32
#define BODY_PROBE_LEN 17 /* opcode and 16 opaque challenge bytes */
#define BODY_PROBE_PROTOCOL_OFFSET (BODY_PROBE_LEN + BODY_PROBE_VERSION_LEN)
#define BODY_PROBE_REPLY_LEN (BODY_PROBE_PROTOCOL_OFFSET + 3)

static inline int body_probe_matches(const uint8_t *payload, size_t length)
{
    return length == BODY_PROBE_LEN && payload[0] == BODY_PROBE_ID;
}

/* Append the version of the image actually executing on the board. */
static inline size_t body_probe_reply(uint8_t *reply, const uint8_t *request)
{
    memcpy(reply, request, BODY_PROBE_LEN);
#ifdef ESP_PLATFORM
    memcpy(reply + BODY_PROBE_LEN, esp_app_get_description()->version, BODY_PROBE_VERSION_LEN);
#else
    memset(reply + BODY_PROBE_LEN, 0, BODY_PROBE_VERSION_LEN);
#endif
    reply[BODY_PROBE_PROTOCOL_OFFSET] = SPINAL_PROTOCOL_MAJOR;
    reply[BODY_PROBE_PROTOCOL_OFFSET + 1] = SPINAL_PROTOCOL_MINOR;
    reply[BODY_PROBE_PROTOCOL_OFFSET + 2] = SPINAL_PROTOCOL_PATCH;
    return BODY_PROBE_REPLY_LEN;
}

#endif
