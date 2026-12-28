#include "body_elf_slot.h"
#include "app_runtime.h"

#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>

#include "body_ota.h"
#include "esp_mac.h"
#include "mbedtls/pk.h"
#include "mbedtls/version.h"
#include "release_key.inc"
#include "mbedtls/md.h"
#include "nvs.h"

#define SLOT_NAMESPACE "body_apps"
#define SLOT_KEY "hid_slot"
#define ELF_LIMIT 8192
#define PUBLISHER_KEY_SIZE 91
#define TRUST_KEY "app_trust"
#define EXTERNAL_APP 0x80u

typedef struct {
    uint32_t release;
    uint8_t app;
    uint8_t reserved;
    uint16_t publisher_epoch;
    _Alignas(4) uint8_t elf[];
} slot_record_t;

_Static_assert(offsetof(slot_record_t, elf) == 8, "Preserve the existing NVS record header");

static const body_elf_policy_t *policy;
static uint8_t resident;
static uint16_t resident_epoch;
typedef struct {
    uint16_t epoch;
    uint8_t key[PUBLISHER_KEY_SIZE];
} publisher_trust_t;
static publisher_trust_t publisher;
typedef struct { publisher_trust_t trust; uint16_t marker; } owner_record_t;
static bool owned, trust_error;
static uint32_t owner_boot;
static const uint32_t *owner_generation;

void body_elf_signed_owner_enable(uint32_t boot, const uint32_t *generation) {
    owner_boot = boot;
    owner_generation = generation;
}
bool body_elf_owned(void) { return owned; }
static uint32_t installed_release;
static slot_record_t *staged;
static size_t expected, received;
static uint8_t sha256[32];

static uint32_t le32(const uint8_t *bytes) {
    return (uint32_t)bytes[0] | (uint32_t)bytes[1] << 8 |
           (uint32_t)bytes[2] << 16 | (uint32_t)bytes[3] << 24;
}

static bool publisher_allows(uint16_t epoch) {
    return !epoch || (publisher.key[0] && publisher.epoch == epoch);
}

static bool verify_public_key(const uint8_t *der, const uint8_t *message, size_t length,
                              const uint8_t *signature, size_t signature_length) {
    uint8_t hash[32];
    mbedtls_pk_context key;
    mbedtls_pk_init(&key);
    bool valid = mbedtls_pk_parse_public_key(&key, der, PUBLISHER_KEY_SIZE) == 0 &&
                 mbedtls_pk_get_bitlen(&key) == 256;
#if MBEDTLS_VERSION_MAJOR >= 4
    valid = valid && mbedtls_pk_can_do_psa(&key, PSA_ALG_ECDSA(PSA_ALG_SHA_256), PSA_KEY_USAGE_VERIFY_HASH);
#else
    valid = valid && mbedtls_pk_can_do(&key, MBEDTLS_PK_ECDSA);
#endif
    bool ok = valid && (!signature ||
        (mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), message, length, hash) == 0 &&
         mbedtls_pk_verify(&key, MBEDTLS_MD_SHA256, hash, sizeof hash, signature, signature_length) == 0));
    mbedtls_pk_free(&key);
    return ok;
}

static void put32(uint8_t *dst, uint32_t value) {
    for (unsigned i = 0; i < 4; i++)
        dst[i] = value >> (8 * i);
}

void body_elf_slot_trust_status(uint8_t out[40]) {
    memset(out, 0, 40);
    esp_efuse_mac_get_default(out);
    out[6] = publisher.epoch;
    out[7] = publisher.epoch >> 8;
    if (publisher.key[0])
        mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                   publisher.key, sizeof publisher.key, out + 8);
}

bool body_elf_owner_change(const uint8_t *key) {
    if (trust_error || staged || publisher.epoch == UINT16_MAX || (key && owned) ||
        (key && !verify_public_key(key, NULL, 0, NULL, 0)))
        return false;
    owner_record_t record = {.trust.epoch = publisher.epoch + 1, .marker = 0xb001};
    if (key)
        memcpy(record.trust.key, key, sizeof record.trust.key);
    nvs_handle_t nvs;
    if (nvs_open(SLOT_NAMESPACE, NVS_READWRITE, &nvs) != ESP_OK)
        return false;
    bool ok = nvs_set_blob(nvs, TRUST_KEY, &record, sizeof record) == ESP_OK &&
              nvs_commit(nvs) == ESP_OK;
    nvs_close(nvs);
    if (ok) {
        publisher = record.trust;
        owned = key != NULL;
    }
    return ok;
}

bool body_elf_slot_trust_update(uint32_t boot, uint32_t generation, const uint8_t *data, size_t size) {
    static const char domain[] = "SPINAL-APP-TRUST-V1";
    if (trust_error || staged || size < 4 || data[0] > 3 || publisher.epoch == UINT16_MAX ||
        (uint16_t)(data[1] | (data[2] << 8)) != publisher.epoch)
        return false;
    const bool bind = data[0] == 2, release = data[0] == 3;
    if (owned != release || ((bind || release) &&
            (!owner_generation || boot != owner_boot || generation != *owner_generation)))
        return false;
    const bool grant = data[0] == 1 || bind;
    size_t fields = 3 + (grant ? PUBLISHER_KEY_SIZE : 0);
    if (size <= fields || size > fields + 80 ||
        (grant && !verify_public_key(data + 3, NULL, 0, NULL, 0)))
        return false;
    uint8_t message[sizeof domain - 1 + 6 + 8 + 3 + PUBLISHER_KEY_SIZE];
    size_t at = sizeof domain - 1;
    memcpy(message, domain, at);
    if (esp_efuse_mac_get_default(message + at) != ESP_OK)
        return false;
    at += 6;
    put32(message + at, boot);
    put32(message + at + 4, generation);
    at += 8;
    memcpy(message + at, data, fields);
    if (release)
        return verify_public_key(publisher.key, message, at + fields, data + fields, size - fields) &&
               body_elf_owner_change(NULL);
    if (bind && release_key_configured && !memcmp(data + 3, release_key, PUBLISHER_KEY_SIZE))
        return false;
    if (!body_ota_verify_signature(message, at + fields, data + fields, size - fields))
        return false;
    if (bind)
        return body_elf_owner_change(data + 3);
    publisher_trust_t next = {.epoch = publisher.epoch + 1};
    if (grant)
        memcpy(next.key, data + 3, sizeof next.key);
    nvs_handle_t nvs;
    if (nvs_open(SLOT_NAMESPACE, NVS_READWRITE, &nvs) != ESP_OK)
        return false;
    bool ok = nvs_set_blob(nvs, TRUST_KEY, &next, sizeof next) == ESP_OK && nvs_commit(nvs) == ESP_OK;
    nvs_close(nvs);
    if (ok)
        publisher = next;
    return ok;
}

static const char *slot_key(uint8_t app, char key[8]) {
    if (!policy->separate_apps || app == policy->legacy_app)
        return SLOT_KEY;
    snprintf(key, 8, "app_%u", app);
    return key;
}

/* 板子没有另设上限时保持旧值。*/
static size_t app_limit(void) {
    return policy->limit ? policy->limit : (policy->separate_apps ? 4096 : ELF_LIMIT);
}

static slot_record_t *read_nvs_record(uint8_t app, size_t *length) {
    char key[8];
    const char *name = app ? slot_key(app, key) : SLOT_KEY;
    nvs_handle_t nvs;
    if (nvs_open(SLOT_NAMESPACE, NVS_READONLY, &nvs) != ESP_OK)
        return NULL;
    slot_record_t *record = NULL;
    if (nvs_get_blob(nvs, name, NULL, length) == ESP_OK &&
        *length >= offsetof(slot_record_t, elf) + 52 &&
        *length <= offsetof(slot_record_t, elf) + app_limit()) {
        record = malloc(*length);
        if (record) {
            bool read_ok = nvs_get_blob(nvs, name, record, length) == ESP_OK;
            bool external = read_ok && (record->app & EXTERNAL_APP);
            if (!read_ok || external != (record->publisher_epoch != 0) ||
                !policy->supports(record->app & ~EXTERNAL_APP)) {
                free(record);
                record = NULL;
            } else {
                record->app &= ~EXTERNAL_APP;
            }
        }
    }
    nvs_close(nvs);
    return record;
}

static void file_path(uint8_t app, uint8_t bank, char path[96]) {
    snprintf(path, 96, "%s/elf%u.%u", policy->directory, app, bank);
}

static slot_record_t *read_file_record(uint8_t app, uint8_t bank, size_t *length) {
    char path[96];
    file_path(app, bank, path);
    FILE *file = fopen(path, "rb");
    if (!file)
        return NULL;
    slot_record_t *record = NULL;
    if (fseek(file, 0, SEEK_END) == 0) {
        long size = ftell(file);
        if (size >= (long)(offsetof(slot_record_t, elf) + 52) &&
            (size_t)size <= offsetof(slot_record_t, elf) + app_limit() &&
            fseek(file, 0, SEEK_SET) == 0) {
            record = malloc(size);
            if (record && (fread(record, 1, size, file) != (size_t)size ||
                    (record->app & ~EXTERNAL_APP) != app ||
                    !!(record->app & EXTERNAL_APP) != !!record->publisher_epoch)) {
                free(record);
                record = NULL;
            }
            if (record) {
                record->app = app;
                *length = size;
            }
        }
    }
    fclose(file);
    return record;
}

static slot_record_t *read_record(uint8_t app, size_t *length) {
    if (!policy->directory)
        return read_nvs_record(app, length);
    if (!policy->supports(app))
        return NULL;
    nvs_handle_t nvs;
    uint8_t bank = 0;
    char key[8];
    bool has_file = false;
    if (nvs_open(SLOT_NAMESPACE, NVS_READONLY, &nvs) == ESP_OK) {
        has_file = nvs_get_u8(nvs, slot_key(app, key), &bank) == ESP_OK;
        nvs_close(nvs);
    }
    size_t total, used;
    if (has_file) {
        if (bank >= 2 || !policy->storage_space(&total, &used, false))
            return NULL;
        return read_file_record(app, bank, length);
    }
    /* Keep pre-migration firmware and its last shared ELF usable on rollback. */
    slot_record_t *legacy = read_nvs_record(0, length);
    if (legacy && legacy->app != app) {
        free(legacy);
        legacy = NULL;
    }
    return legacy;
}

static bool write_file_record(nvs_handle_t nvs, const char *key, uint8_t app, size_t size) {
    uint8_t old_bank = 0;
    bool previous = nvs_get_u8(nvs, key, &old_bank) == ESP_OK && old_bank < 2;
    uint8_t bank = previous ? 1 - old_bank : 0;
    char path[96];
    file_path(app, bank, path);
    FILE *file = fopen(path, "wb");
    if (!file)
        return false;
    bool written = fwrite(staged, 1, size, file) == size &&
                   fflush(file) == 0 && fsync(fileno(file)) == 0;
    bool closed = fclose(file) == 0;
    if (!written || !closed || nvs_set_u8(nvs, key, bank) != ESP_OK ||
            nvs_commit(nvs) != ESP_OK)
        return false;
    if (previous) {
        file_path(app, old_bank, path);
        unlink(path);
    }
    return true;
}

bool body_elf_boot_app_read(uint8_t *app) {
    nvs_handle_t handle;
    if (nvs_open("body", NVS_READONLY, &handle) != ESP_OK)
        return false;
    esp_err_t err = nvs_get_u8(handle, "boot_app", app);
    nvs_close(handle);
    return err == ESP_OK;
}

bool body_elf_boot_app_write(uint8_t app) {
    nvs_handle_t handle;
    if (nvs_open("body", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    esp_err_t err = nvs_set_u8(handle, "boot_app", app);
    if (err == ESP_OK)
        err = nvs_commit(handle);
    nvs_close(handle);
    return err == ESP_OK;
}

void body_elf_slot_init(const body_elf_policy_t *configuration) {
    policy = configuration;
    owner_generation = NULL;
    resident = 0;
    resident_epoch = 0;
    installed_release = 0;
    owner_record_t stored = {0};
    size_t length = sizeof stored;
    nvs_handle_t nvs;
    esp_err_t err = nvs_open(SLOT_NAMESPACE, NVS_READONLY, &nvs);
    if (err == ESP_OK) {
        err = nvs_get_blob(nvs, TRUST_KEY, &stored, &length);
        nvs_close(nvs);
    }
    bool modern = length == sizeof stored && stored.marker == 0xb001;
    trust_error = err != ESP_ERR_NVS_NOT_FOUND &&
                  (err != ESP_OK || (!modern && length != sizeof publisher));
    publisher = err == ESP_OK && !trust_error ? stored.trust : (publisher_trust_t){0};
    owned = modern && publisher.key[0];
    if (policy->separate_apps)
        return;
    slot_record_t *record = read_record(0, &length);
    if (record) {
        resident = record->app;
        resident_epoch = record->publisher_epoch;
        installed_release = record->release;
        free(record);
    }
}

uint8_t body_elf_slot_current(void) { return publisher_allows(resident_epoch) ? resident : 0; }
uint32_t body_elf_slot_release(void) { return body_elf_slot_current() ? installed_release : 0; }

bool body_elf_slot_read(uint8_t app, uint8_t **image, size_t *size) {
    size_t length;
    slot_record_t *record = read_record(app, &length);
    if (!record || record->app != app || !publisher_allows(record->publisher_epoch)) {
        free(record);
        return false;
    }
    *size = length - offsetof(slot_record_t, elf);
    memmove(record, record->elf, *size);
    *image = (uint8_t *)record;
    return true;
}

bool body_elf_slot_present(uint8_t app) {
    size_t length;
    slot_record_t *record = read_record(app, &length);
    bool present = record && record->app == app && publisher_allows(record->publisher_epoch);
    free(record);
    return present;
}

size_t body_elf_slot_size(uint8_t app) {
    if (!policy->directory || !policy->supports(app))
        return 0;
    nvs_handle_t nvs;
    uint8_t bank;
    char key[8];
    if (nvs_open(SLOT_NAMESPACE, NVS_READONLY, &nvs) != ESP_OK)
        return 0;
    bool known = nvs_get_u8(nvs, slot_key(app, key), &bank) == ESP_OK;
    nvs_close(nvs);
    if (known) {
        if (bank >= 2)
            return 0;
        char path[96];
        struct stat info;
        file_path(app, bank, path);
        return stat(path, &info) == 0 && info.st_size >= offsetof(slot_record_t, elf)
            ? info.st_size - offsetof(slot_record_t, elf) : 0;
    }
    size_t length;
    slot_record_t *legacy = read_nvs_record(0, &length);
    size_t bytes = legacy && legacy->app == app ? length - offsetof(slot_record_t, elf) : 0;
    free(legacy);
    return bytes;
}

bool body_elf_slot_remove(uint8_t app) {
    if (!policy->directory || !policy->supports(app))
        return false;
    nvs_handle_t nvs;
    char key[8];
    const char *name = slot_key(app, key);
    if (nvs_open(SLOT_NAMESPACE, NVS_READWRITE, &nvs) != ESP_OK)
        return false;
    bool ok = nvs_set_u8(nvs, name, UINT8_MAX) == ESP_OK && nvs_commit(nvs) == ESP_OK;
    nvs_close(nvs);
    if (ok) {
        for (uint8_t bank = 0; bank < 2; bank++) {
            char path[96];
            file_path(app, bank, path);
            unlink(path);
        }
    }
    return ok;
}

uint32_t body_elf_slot_app_release(uint8_t app) {
    size_t length;
    slot_record_t *record = read_record(app, &length);
    uint32_t release = record && record->app == app && publisher_allows(record->publisher_epoch) ? record->release : 0;
    free(record);
    return release;
}

static uint32_t removed_release(uint8_t app) {
    nvs_handle_t nvs;
    if (nvs_open(SLOT_NAMESPACE, NVS_READONLY, &nvs) != ESP_OK)
        return 0;
    char key[8];
    slot_record_t removed;
    size_t length = sizeof removed;
    esp_err_t err = nvs_get_blob(nvs, slot_key(app, key), &removed, &length);
    nvs_close(nvs);
    return err == ESP_OK && length == sizeof removed && removed.app == app ? removed.release : 0;
}

bool body_elf_slot_remove_independent(uint8_t app) {
    if (!policy->separate_apps || !policy->supports(app) || staged)
        return false;
    uint32_t release = body_elf_slot_app_release(app);
    nvs_handle_t nvs;
    if (!release || nvs_open(SLOT_NAMESPACE, NVS_READWRITE, &nvs) != ESP_OK)
        return false;
    char key[8];
    slot_record_t removed = {.app = app, .release = release};
    bool ok = nvs_set_blob(nvs, slot_key(app, key), &removed, sizeof removed) == ESP_OK &&
              nvs_commit(nvs) == ESP_OK;
    nvs_close(nvs);
    return ok;
}

static void discard(void) {
    free(staged);
    staged = NULL;
    expected = received = 0;
}

bool body_elf_slot_matches_manifest(uint8_t app, const uint8_t *data, size_t size) {
    if (size < 41 || size > 120 || le32(data) > app_limit())
        return false;
    size_t length;
    slot_record_t *record = read_record(app, &length);
    uint8_t hash[32];
    bool matches = record && record->app == app && publisher_allows(record->publisher_epoch) &&
        record->release == le32(data + 4) && length == offsetof(slot_record_t, elf) + le32(data) &&
        mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), record->elf,
                   length - offsetof(slot_record_t, elf), hash) == 0 && !memcmp(hash, data + 8, sizeof hash);
    free(record);
    return matches;
}

bool body_elf_owner_check(uint8_t app, const uint8_t *key, const uint8_t *data, size_t size) {
    static const char domain[] = "BODY-APP-HID-SLOT-V1";
    if (!key || (release_key_configured && !memcmp(key, release_key, PUBLISHER_KEY_SIZE)) ||
        !policy->supports(app) || size <= 40 || size > 120 ||
        le32(data) < 52 || le32(data) > app_limit())
        return false;
    uint8_t message[sizeof domain + 40];
    memcpy(message, domain, sizeof domain - 1);
    message[sizeof domain - 1] = app;
    memcpy(message + sizeof domain, data, 40);
    return verify_public_key(key, message, sizeof message, data + 40, size - 40);
}

/* An owner may endorse one specific binary without granting its publisher a key.
 * A successful commit advances the board generation. Failed transfers can be retried. */
static bool endorsed(uint8_t app, const uint8_t *manifest, size_t size) {
    static const char domain[] = "BODY-APP-ONCE-V1";
    if (!owner_generation || !owned)
        return false;
    uint8_t message[sizeof domain - 1 + 6 + 4 + 4 + 2 + 1 + 40];
    memcpy(message, domain, sizeof domain - 1);
    uint8_t *p = message + sizeof domain - 1;
    if (esp_efuse_mac_get_default(p) != ESP_OK)
        return false;
    put32(p + 6, owner_boot);
    put32(p + 10, *owner_generation);
    p[14] = publisher.epoch;
    p[15] = publisher.epoch >> 8;
    p[16] = app;
    memcpy(p + 17, manifest, 40);
    return verify_public_key(publisher.key, message, sizeof message, manifest + 40, size - 40);
}

static enum body_app_result begin_signed(uint8_t app, const uint8_t *data, size_t size,
                                         const uint8_t *guest) {
    static const char domain[] = "BODY-APP-HID-SLOT-V1";
    discard();
    if (!policy->supports(app) || size <= 40 || size > 120)
        return BODY_APP_FAILED;
    uint32_t bytes = le32(data);
    uint32_t release = le32(data + 4);
    uint32_t minimum = body_elf_slot_release();
    if (policy->separate_apps) {
        minimum = body_elf_slot_app_release(app);
        if (!minimum)
            minimum = removed_release(app);
    }
    if (bytes < 52 || bytes > app_limit())
        return BODY_APP_FAILED;
    if (release <= minimum)
        return BODY_APP_OLDER_RELEASE;
    uint8_t signed_data[sizeof domain - 1 + 1 + 40];
    memcpy(signed_data, domain, sizeof domain - 1);
    signed_data[sizeof domain - 1] = app;
    memcpy(signed_data + sizeof domain, data, 40);
    uint16_t epoch = 0;
    bool built_in = body_ota_verify_signature(signed_data, sizeof signed_data, data + 40, size - 40) ||
        (release_key_configured && verify_public_key(release_key, signed_data, sizeof signed_data, data + 40, size - 40));
    if (!built_in) {
        if (!publisher.key[0] || (!verify_public_key(guest ? guest : publisher.key, signed_data,
                sizeof signed_data, data + 40, size - 40) && (guest || !endorsed(app, data, size))))
            return BODY_APP_BAD_SIGNATURE;
        epoch = publisher.epoch;
    }
    if (policy->directory) {
        size_t total, used;
        if (!policy->storage_space(&total, &used, true) || used > total ||
                bytes + offsetof(slot_record_t, elf) > total - used)
            return BODY_APP_FAILED;
    }
    staged = calloc(1, offsetof(slot_record_t, elf) + bytes);
    if (!staged)
        return BODY_APP_FAILED;
    staged->app = app;
    staged->release = release;
    staged->publisher_epoch = epoch;
    expected = bytes;
    memcpy(sha256, data + 8, sizeof sha256);
    return BODY_APP_APPLIED;
}

enum body_app_result body_elf_slot_begin(uint8_t app, const uint8_t *data, size_t size) {
    return begin_signed(app, data, size, NULL);
}

enum body_app_result body_elf_guest_begin(uint8_t app, const uint8_t *key,
                                          const uint8_t *data, size_t size) {
    if (!owned || !key)
        return BODY_APP_DENIED;
    return begin_signed(app, data, size, key);
}

static bool validate(void) {
    uint8_t digest[32];
    if (!publisher_allows(staged->publisher_epoch) || received != expected ||
        mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                   staged->elf, expected, digest) != 0 ||
        memcmp(digest, sha256, sizeof sha256))
        return false;
    return policy->validate(staged->app, staged->elf, expected);
}

static bool publish(void) {
    nvs_handle_t nvs;
    if (!validate() || nvs_open(SLOT_NAMESPACE, NVS_READWRITE, &nvs) != ESP_OK)
        return false;
    size_t size = offsetof(slot_record_t, elf) + expected;
    char key[8];
    uint8_t app = staged->app;
    const char *record_key = slot_key(app, key);
    // Older firmware rejects tagged third-party records even after rolling back.
    if (staged->publisher_epoch)
        staged->app |= EXTERNAL_APP;
    bool ok = policy->directory ? write_file_record(nvs, record_key, app, size) :
              nvs_set_blob(nvs, record_key, staged, size) == ESP_OK && nvs_commit(nvs) == ESP_OK;
    staged->app = app;
    nvs_close(nvs);
    if (ok) {
        resident = staged->app;
        resident_epoch = staged->publisher_epoch;
        installed_release = staged->release;
    }
    return ok;
}

enum body_app_result body_elf_slot_command(unsigned op, uint8_t app, const uint8_t *data,
                                           size_t size, uint8_t active) {
    if (!policy || !policy->supports(app))
        return BODY_APP_UNSUPPORTED;
    if (op == BODY_APP_BEGIN) {
        if (staged)
            return BODY_APP_BUSY;
        if (body_elf_slot_matches_manifest(app, data, size))
            return BODY_APP_ALREADY_INSTALLED;
        if (active == app)
            return BODY_APP_BUSY;
        return body_elf_slot_begin(app, data, size);
    }
    if (op < BODY_APP_APPEND || op > BODY_APP_ABORT)
        return BODY_APP_UNSUPPORTED;
    if (!staged || staged->app != app)
        return BODY_APP_STALE;
    if (op != BODY_APP_APPEND && size)
        return BODY_APP_FAILED;
    return body_elf_slot_install(op, app, data, size) ? BODY_APP_APPLIED : BODY_APP_FAILED;
}

bool body_elf_slot_install(unsigned op, uint8_t app, const uint8_t *data, size_t size) {
    if (op == BODY_APP_ABORT) {
        discard();
        return true;
    }
    if (op == BODY_APP_BEGIN)
        return body_elf_slot_begin(app, data, size) == BODY_APP_APPLIED;
    if (!staged || app != staged->app)
        return false;
    if (op == BODY_APP_APPEND && size && size <= expected - received) {
        memcpy(staged->elf + received, data, size);
        received += size;
        return true;
    }
    bool ok = op == BODY_APP_COMMIT && publish();
    discard();
    return ok;
}
