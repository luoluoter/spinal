#include "body_ota.h"

#include <stdbool.h>
#include <inttypes.h>
#include <string.h>

#include "esp_app_desc.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_ota_ops.h"
#include "esp_random.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "mbedtls/md.h"
#include "mbedtls/pk.h"

#include "ota_key.inc"

enum { INFO = 1, BEGIN, CHUNK, FINISH, REBOOT, CONFIRM };
enum { OTA_OK, OTA_DENIED, OTA_INVALID, OTA_FLASH_ERROR };

static const esp_partition_t *target;
static esp_ota_handle_t handle;
static bool writing, staged, challenge_live;
static uint32_t expected_size, written;
static uint8_t challenge[32], expected_digest[32];
static mbedtls_md_context_t digest;
static SemaphoreHandle_t trial_lock;
static bool (*board_ready)(void);

bool body_ota_key_is_configured(void) { return ota_key_configured; }

bool body_ota_transfer_active(void) { return writing || staged; }

static uint32_t read_le32(const uint8_t *data) {
    return (uint32_t)data[0] | ((uint32_t)data[1] << 8) |
           ((uint32_t)data[2] << 16) | ((uint32_t)data[3] << 24);
}

static void write_le32(uint8_t *data, uint32_t value) {
    for (unsigned i = 0; i < 4; i++)
        data[i] = (uint8_t)(value >> (i * 8));
}

static bool equal(const uint8_t *a, const uint8_t *b, size_t size) {
    volatile uint8_t difference = 0;
    for (size_t i = 0; i < size; i++)
        difference |= a[i] ^ b[i];
    return difference == 0;
}

bool body_ota_verify_signature(const uint8_t *message, size_t length,
                               const uint8_t *signature, size_t signature_length) {
    if (!ota_key_configured || !signature_length || signature_length > 80)
        return false;
    uint8_t hash[32];
    mbedtls_pk_context key;
    mbedtls_pk_init(&key);
    bool ok = mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), message, length, hash) == 0 &&
              mbedtls_pk_parse_public_key(&key, ota_key, sizeof ota_key) == 0 &&
              mbedtls_pk_verify(&key, MBEDTLS_MD_SHA256, hash, sizeof hash,
                                signature, signature_length) == 0;
    mbedtls_pk_free(&key);
    return ok;
}

static bool authorized(uint8_t op, const uint8_t *data, size_t signed_size, size_t total) {
    if (!ota_key_configured || !challenge_live || total <= signed_size || total > signed_size + 80)
        return false;
    challenge_live = false;
    uint8_t message[32 + 1 + 36];
    memcpy(message, challenge, 32);
    message[32] = op;
    memcpy(message + 33, data, signed_size);
    return body_ota_verify_signature(message, signed_size + 33,
                                     data + signed_size, total - signed_size);
}

static void discard_image(void) {
    if (writing) {
        esp_ota_abort(handle);
        mbedtls_md_free(&digest);
    }
    writing = false;
}

void body_ota_end_session(void) {
    discard_image();
    challenge_live = false;
    staged = false;
}

static void encode_slots(uint8_t *out) {
    for (unsigned i = 0; i < 2; i++) {
        const esp_partition_t *slot = esp_partition_find_first(
            ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0 + i, NULL);
        write_le32(out + i * 8, slot ? slot->address : 0);
        write_le32(out + i * 8 + 4, slot ? slot->size : 0);
    }
}

static bool pending(void) {
    esp_ota_img_states_t state;
    return esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK &&
           state == ESP_OTA_IMG_PENDING_VERIFY;
}

static void trial_watchdog(void *args) {
    (void)args;
    vTaskDelay(pdMS_TO_TICKS(90000));
    xSemaphoreTake(trial_lock, portMAX_DELAY);
    if (pending()) {
        ESP_LOGW("ota", "trial confirmation expired, rolling back");
        esp_ota_mark_app_invalid_rollback_and_reboot();
        esp_restart();
    }
    xSemaphoreGive(trial_lock);
    vTaskDelete(NULL);
}

void body_ota_start_trial(bool (*health_check)(void)) {
    board_ready = health_check;
    if (!pending())
        return;
    trial_lock = xSemaphoreCreateMutex();
    if (trial_lock == NULL || xTaskCreate(trial_watchdog, "ota_trial", 3072, NULL, 4, NULL) != pdPASS)
        esp_restart();
}

static unsigned begin(const uint8_t *data, size_t size) {
    if (size <= 36 || writing || staged || pending())
        return OTA_INVALID;
    if (!authorized(BEGIN, data, 36, size))
        return OTA_DENIED;
    target = esp_ota_get_next_update_partition(NULL);
    expected_size = read_le32(data);
    if (target == NULL || target == esp_ota_get_running_partition() ||
        expected_size == 0 || expected_size > target->size)
        return OTA_INVALID;
    memcpy(expected_digest, data + 4, 32);
    mbedtls_md_init(&digest);
    if (mbedtls_md_setup(&digest, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 0) ||
        mbedtls_md_starts(&digest) || esp_ota_begin(target, OTA_WITH_SEQUENTIAL_WRITES, &handle) != ESP_OK) {
        mbedtls_md_free(&digest);
        return OTA_FLASH_ERROR;
    }
    writing = true;
    written = 0;
    return OTA_OK;
}

static unsigned chunk(const uint8_t *data, size_t size) {
    if (!writing || size <= 4 || read_le32(data) != written || size - 4 > expected_size - written) {
        ESP_LOGW("ota", "out of order data: writing=%d size=%u received=%" PRIu32,
                 writing, (unsigned)size, written);
        discard_image();
        return OTA_INVALID;
    }
    if (esp_ota_write(handle, data + 4, size - 4) != ESP_OK ||
        mbedtls_md_update(&digest, data + 4, size - 4)) {
        discard_image();
        return OTA_FLASH_ERROR;
    }
    written += size - 4;
    return OTA_OK;
}

static unsigned finish(void) {
    uint8_t computed[32];
    if (!writing || written != expected_size || mbedtls_md_finish(&digest, computed) ||
        !equal(computed, expected_digest, sizeof computed)) {
        discard_image();
        return OTA_INVALID;
    }
    writing = false;
    mbedtls_md_free(&digest);
    if (esp_ota_end(handle) != ESP_OK)
        return OTA_FLASH_ERROR;

    esp_app_desc_t candidate;
    if (esp_ota_get_partition_description(target, &candidate) != ESP_OK ||
        strncmp(candidate.project_name, esp_app_get_description()->project_name,
                sizeof candidate.project_name) != 0 ||
        equal(candidate.app_elf_sha256, esp_app_get_description()->app_elf_sha256, 32))
        return OTA_INVALID;
    staged = true;
    return OTA_OK;
}

void body_ota_command(const uint8_t *payload, size_t size, body_ota_reply_fn reply, void *ctx) {
    if (size < 2 || payload[0] != BODY_OTA_CMD)
        return;
    const uint8_t op = payload[1];
    const uint8_t *data = payload + 2;
    size -= 2;
    uint8_t response[92] = {BODY_OTA_CMD, op, OTA_INVALID};
    uint16_t length = 3;
    bool reboot = false;

    if (op == INFO && size == 0) {
        esp_fill_random(challenge, sizeof challenge);
        challenge_live = true;
        response[2] = ota_key_configured ? OTA_OK : OTA_DENIED;
        response[3] = pending();
        response[4] = esp_ota_get_running_partition()->subtype;
        response[5] = (board_ready && board_ready());
        memcpy(response + 6, challenge, 32);
        memcpy(response + 38, esp_app_get_description()->app_elf_sha256, 32);
        encode_slots(response + 70);
        if (esp_efuse_mac_get_default(response + 86) != ESP_OK)
            response[2] = OTA_FLASH_ERROR;
        length = 92;
    } else if (op == BEGIN) {
        response[2] = begin(data, size);
    } else if (op == CHUNK) {
        response[2] = chunk(data, size);
        write_le32(response + 3, written);
        length = 7;
    } else if (op == FINISH && size == 0) {
        response[2] = finish();
    } else if (op == REBOOT && staged && !pending()) {
        if (!authorized(REBOOT, data, 0, size)) {
            response[2] = OTA_DENIED;
        } else if (esp_ota_set_boot_partition(target) == ESP_OK) {
            response[2] = OTA_OK;
            reboot = true;
        } else {
            response[2] = OTA_FLASH_ERROR;
        }
    } else if (op == CONFIRM && trial_lock != NULL) {
        xSemaphoreTake(trial_lock, portMAX_DELAY);
        if (pending() && (board_ready && board_ready()) && authorized(CONFIRM, data, 0, size))
            response[2] = esp_ota_mark_app_valid_cancel_rollback() == ESP_OK ? OTA_OK : OTA_FLASH_ERROR;
        xSemaphoreGive(trial_lock);
    }
    reply(ctx, response, length);
    if (reboot) {
        vTaskDelay(pdMS_TO_TICKS(120));
        esp_restart();
    }
}
