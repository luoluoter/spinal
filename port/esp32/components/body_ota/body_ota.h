#ifndef BODY_ESP32_OTA_H
#define BODY_ESP32_OTA_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define BODY_OTA_CMD 0x30
bool body_ota_key_is_configured(void);
bool body_ota_transfer_active(void);
void body_ota_start_trial(bool (*health_check)(void));
void body_ota_end_session(void);
typedef void (*body_ota_reply_fn)(void *ctx, const uint8_t *data, size_t length);
void body_ota_command(const uint8_t *payload, size_t length, body_ota_reply_fn reply, void *ctx);

bool body_ota_verify_signature(const uint8_t *message, size_t length,
                               const uint8_t *signature, size_t signature_length);

#endif
