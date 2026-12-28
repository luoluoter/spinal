#include "body_cloud_ota.h"

#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "body_ota.h"
#include "esp_app_desc.h"
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
#include "esp_delta_ota.h"
#endif
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_mac.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "mbedtls/md.h"
#include "nvs.h"
#include "nvs_flash.h"

#define NAMESPACE "watcher-ota"
#define MANIFEST_BYTES 110
#define MANIFEST_V2_BYTES 142
#define MANIFEST_CAPACITY (MANIFEST_V2_BYTES + 80)
#define HASH_BYTES 32
#define TRANSFER_BYTES 4096
#define POLL_MS 15000
#define TRIAL_MS 65000

static const body_cloud_ota_config_t *board;
static SemaphoreHandle_t flash_lock;
static esp_err_t storage_error;
static TickType_t boot_tick;

typedef struct {
    uint32_t previous;
    uint8_t target[HASH_BYTES];
    uint8_t attempted;
} trial_t;

static trial_t trial;
static atomic_bool trial_boot;
static bool rolled_back;
static uint8_t blocked[HASH_BYTES];
static uint8_t mac[6];

typedef enum { REQUEST_NONE, REQUEST_CHECK, REQUEST_APPLY } request_t;
static portMUX_TYPE manual_lock = portMUX_INITIALIZER_UNLOCKED;
static body_cloud_ota_snapshot_t manual_snapshot;
static request_t manual_request;
static TaskHandle_t worker_task;

static void set_state(body_cloud_ota_state_t state, uint8_t percent, const char *version)
{
    if (!board || !board->manual)
        return;
    portENTER_CRITICAL(&manual_lock);
    manual_snapshot.state = state;
    manual_snapshot.percent = percent;
    if (version)
        memcpy(manual_snapshot.version, version, 32);
    portEXIT_CRITICAL(&manual_lock);
}

void body_cloud_ota_snapshot(body_cloud_ota_snapshot_t *snapshot)
{
    portENTER_CRITICAL(&manual_lock);
    *snapshot = manual_snapshot;
    portEXIT_CRITICAL(&manual_lock);
}

static bool request_manual(request_t request, const char *version)
{
    if (!board || !board->manual)
        return false;
    portENTER_CRITICAL(&manual_lock);
    TaskHandle_t task = worker_task;
    body_cloud_ota_state_t state = manual_snapshot.state;
    bool active = state == BODY_CLOUD_CHECKING || state == BODY_CLOUD_DOWNLOADING ||
                  state == BODY_CLOUD_VERIFYING || state == BODY_CLOUD_RESTARTING || state == BODY_CLOUD_TRIAL;
    bool accepted = task && manual_request == REQUEST_NONE && !active &&
                    (request == REQUEST_CHECK || (state == BODY_CLOUD_AVAILABLE &&
                     (!version || !strcmp(version, manual_snapshot.version))));
    if (accepted) {
        manual_request = request;
        manual_snapshot.state = request == REQUEST_CHECK ? BODY_CLOUD_CHECKING : BODY_CLOUD_DOWNLOADING;
        manual_snapshot.percent = 0;
        manual_snapshot.transfer = 0;
        manual_snapshot.received = 0;
        manual_snapshot.total = 0;
        if (request == REQUEST_CHECK)
            memset(manual_snapshot.version, 0, sizeof manual_snapshot.version);
    }
    portEXIT_CRITICAL(&manual_lock);
    if (accepted)
        xTaskNotifyGive(task);
    return accepted;
}

bool body_cloud_ota_check(void) { return request_manual(REQUEST_CHECK, NULL); }
bool body_cloud_ota_apply(void) { return request_manual(REQUEST_APPLY, NULL); }
bool body_cloud_ota_apply_version(const char *version)
{
    return version && *version && request_manual(REQUEST_APPLY, version);
}


static const uint8_t *running_hash(void)
{
    return esp_app_get_description()->app_elf_sha256;
}

static esp_err_t persist_trial(const trial_t *value)
{
    nvs_handle_t nvs;
    esp_err_t error = nvs_open(NAMESPACE, NVS_READWRITE, &nvs);
    if (error != ESP_OK)
        return error;
    error = nvs_set_blob(nvs, "trial", value, sizeof *value);
    if (error == ESP_OK)
        error = nvs_commit(nvs);
    nvs_close(nvs);
    return error;
}

static esp_err_t finish_trial(bool reject)
{
    nvs_handle_t nvs;
    esp_err_t error = nvs_open(NAMESPACE, NVS_READWRITE, &nvs);
    if (error != ESP_OK)
        return error;
    if (reject)
        error = nvs_set_blob(nvs, "blocked", trial.target, sizeof trial.target);
    if (error == ESP_OK)
        error = nvs_erase_key(nvs, "trial");
    if (error == ESP_OK || error == ESP_ERR_NVS_NOT_FOUND)
        error = nvs_commit(nvs);
    nvs_close(nvs);
    if (error == ESP_OK && reject)
        memcpy(blocked, trial.target, sizeof blocked);
    return error;
}

static bool confirm_running_partition(void)
{
    esp_ota_img_states_t state;
    return esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) != ESP_OK ||
           state != ESP_OTA_IMG_PENDING_VERIFY ||
           esp_ota_mark_app_valid_cancel_rollback() == ESP_OK;
}

static void rollback(void)
{
    const esp_partition_t *previous = esp_partition_find_first(
        ESP_PARTITION_TYPE_APP, (esp_partition_subtype_t)trial.previous, NULL);
    if (!previous || previous == esp_ota_get_running_partition())
        return;
    esp_ota_img_states_t previous_state, running_state;
    // Preserve the previous slot's VALID record when the bootloader supports rollback.
    if (esp_ota_get_state_partition(previous, &previous_state) == ESP_OK &&
        (previous_state == ESP_OTA_IMG_VALID || previous_state == ESP_OTA_IMG_UNDEFINED) &&
        esp_ota_get_state_partition(esp_ota_get_running_partition(), &running_state) == ESP_OK &&
        running_state == ESP_OTA_IMG_PENDING_VERIFY)
        esp_ota_mark_app_invalid_rollback_and_reboot();
    if (esp_ota_set_boot_partition(previous) == ESP_OK)
        esp_restart();
}

void body_cloud_ota_boot(const body_cloud_ota_config_t *config)
{
    board = config;
    boot_tick = xTaskGetTickCount();
    storage_error = nvs_flash_init();
    flash_lock = xSemaphoreCreateMutex();
    if (storage_error != ESP_OK)
        return;
    nvs_handle_t nvs;
    if (nvs_open(NAMESPACE, NVS_READONLY, &nvs) != ESP_OK)
        return;
    size_t size = sizeof blocked;
    nvs_get_blob(nvs, "blocked", blocked, &size);
    size = sizeof trial;
    bool has_trial = nvs_get_blob(nvs, "trial", &trial, &size) == ESP_OK &&
                     size == sizeof trial && trial.previous >= 0x10 && trial.previous <= 0x11;
    nvs_close(nvs);
    if (!has_trial)
        return;
    if (memcmp(trial.target, running_hash(), HASH_BYTES) != 0) {
        // Explicit slot selection can mark the known previous image as a new trial.
        const esp_partition_t *running = esp_ota_get_running_partition();
        if (!running || running->subtype != trial.previous || !confirm_running_partition())
            return;
        rolled_back = finish_trial(true) == ESP_OK;
        if (rolled_back)
            set_state(BODY_CLOUD_ROLLED_BACK, 0, NULL);
        return;
    }
    if (trial.attempted)
        rollback();
    trial_boot = true;
    set_state(BODY_CLOUD_TRIAL, 100, NULL);
    trial.attempted = 1;
    if (persist_trial(&trial) != ESP_OK)
        rollback();
}

bool body_cloud_ota_is_trial(void) { return atomic_load(&trial_boot); }

bool body_cloud_ota_session_enter(void)
{
    return !flash_lock || xSemaphoreTake(flash_lock, 0) == pdTRUE;
}

void body_cloud_ota_session_leave(void)
{
    if (flash_lock)
        xSemaphoreGive(flash_lock);
}

static void hex(char *out, const uint8_t *data, size_t size)
{
    for (size_t i = 0; i < size; ++i)
        snprintf(out + 2 * i, 3, "%02x", data[i]);
}

static esp_http_client_handle_t client_for_timeout(const char *url, esp_http_client_method_t method, int timeout_ms)
{
    const esp_http_client_config_t config = {
        .url = url, .method = method, .cert_pem = board->certificate,
        .timeout_ms = timeout_ms, .buffer_size = 4096, .disable_auto_redirect = true,
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (client && esp_http_client_set_header(client, "Authorization", board->authorization) != ESP_OK) {
        esp_http_client_cleanup(client);
        return NULL;
    }
    return client;
}

typedef struct {
    int64_t read_us, write_us, hash_us, report_us, elapsed_us;
} ota_timing_t;

static bool report_status_timed(const char *state, uint32_t received, uint32_t total,
                                const ota_timing_t *timing)
{
    if (!board)
        return false;
    char identity[13], build[65], json[384];
    hex(identity, mac, sizeof mac);
    hex(build, running_hash(), HASH_BYTES);
    snprintf(json, sizeof json,
             "{\"mac\":\"%s\",\"build\":\"%s\",\"stage\":\"%s\",\"slot\":%u}",
             identity, build, state, (unsigned)esp_ota_get_running_partition()->subtype);
    if (board->report_reset_reason &&
        (!strcmp(state, "booted") || !strcmp(state, "woke") || !strcmp(state, "rolled_back"))) {
        size_t at = strlen(json);
        snprintf(json + at - 1, sizeof json - at + 1,
                 ",\"reset_reason\":%u}", (unsigned)esp_reset_reason());
    }
    if (total) {
        size_t at = strlen(json);
        snprintf(json + at - 1, sizeof json - at + 1,
                 ",\"received\":%u,\"total\":%u}", (unsigned)received, (unsigned)total);
    }
    if (timing) {
        size_t at = strlen(json);
        snprintf(json + at - 1, sizeof json - at + 1,
                 ",\"read_ms\":%u,\"write_ms\":%u,\"hash_ms\":%u,\"report_ms\":%u,\"elapsed_ms\":%u}",
                 (unsigned)(timing->read_us / 1000), (unsigned)(timing->write_us / 1000),
                 (unsigned)(timing->hash_us / 1000), (unsigned)(timing->report_us / 1000),
                 (unsigned)(timing->elapsed_us / 1000));
    }
    char url[256];
    snprintf(url, sizeof url, "%s/status", board->base_url);
    esp_http_client_handle_t client = client_for_timeout(url, HTTP_METHOD_POST, (total || !strcmp(state, "standby") || !strcmp(state, "trial")) ? 900 : 6500);
    if (!client)
        return false;
    esp_http_client_set_header(client, "Content-Type", "application/json");
    esp_http_client_set_post_field(client, json, strlen(json));
    bool ok = esp_http_client_perform(client) == ESP_OK && esp_http_client_get_status_code(client) == 204;
    esp_http_client_cleanup(client);
    return ok;
}


static bool report_status(const char *state, uint32_t received, uint32_t total)
{
    return report_status_timed(state, received, total, NULL);
}

static esp_http_client_handle_t client_for(const char *url, esp_http_client_method_t method)
{
    return client_for_timeout(url, method, 6500);
}

bool body_cloud_ota_report(const char *state)
{
    return report_status(state, 0, 0);
}

static bool open_get(esp_http_client_handle_t client, int64_t *length)
{
    if (!client || esp_http_client_open(client, 0) != ESP_OK)
        return false;
    *length = esp_http_client_fetch_headers(client);
    return esp_http_client_get_status_code(client) == 200;
}

static int read_exact(esp_http_client_handle_t client, uint8_t *data, int size)
{
    int read = 0;
    while (read < size) {
        int n = esp_http_client_read(client, (char *)data + read, size - read);
        if (n <= 0)
            return -1;
        read += n;
    }
    return read;
}

static uint32_t le32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static uint32_t manifest_size(const uint8_t *manifest)
{
    return le32(manifest + 74);
}

typedef enum { MANIFEST_INVALID, MANIFEST_NONE, MANIFEST_OK } manifest_result_t;

static size_t checked_manifest_length;

static manifest_result_t read_manifest(uint8_t manifest[MANIFEST_CAPACITY])
{
    char url[256];
    snprintf(url, sizeof url, "%s/manifest", board->base_url);
    esp_http_client_handle_t client = client_for(url, HTTP_METHOD_GET);
    if (client) {
        char build[65];
        hex(build, running_hash(), HASH_BYTES);
        esp_http_client_set_header(client, "X-Body-Firmware-Build", build);
    }
    int64_t length = 0;
    bool ok = open_get(client, &length) && length > MANIFEST_BYTES && length <= MANIFEST_CAPACITY &&
              read_exact(client, manifest, (int)length) == length;
    int status = client ? esp_http_client_get_status_code(client) : 0;
    if (client)
        esp_http_client_cleanup(client);
    if (status == 404)
        return MANIFEST_NONE;
    if (!ok)
        return MANIFEST_INVALID;
    bool versioned = memcmp(manifest, "WOT2", 4) == 0;
    size_t signed_size = versioned ? MANIFEST_V2_BYTES : MANIFEST_BYTES;
    if ((!versioned && memcmp(manifest, "WOT1", 4) != 0) ||
        length <= (int64_t)signed_size || length - (int64_t)signed_size > 80 ||
        memcmp(manifest + 4, mac, sizeof mac) != 0 ||
        !body_ota_verify_signature(manifest, signed_size, manifest + signed_size,
                                   (size_t)length - signed_size))
        return MANIFEST_INVALID;
    if (memcmp(manifest + 42, running_hash(), HASH_BYTES) == 0)
        return MANIFEST_NONE;
    if (memcmp(manifest + 10, running_hash(), HASH_BYTES) != 0 ||
        memcmp(manifest + 42, blocked, HASH_BYTES) == 0)
        return MANIFEST_INVALID;
    if (versioned) {
        bool seen = false;
        for (size_t i = MANIFEST_BYTES; i < MANIFEST_V2_BYTES && manifest[i]; i++) {
            if (manifest[i] < 32 || manifest[i] > 126)
                return MANIFEST_INVALID;
            seen = true;
        }
        if (!seen)
            return MANIFEST_INVALID;
    } else if (board->manual) {
        // Manual confirmation requires a version authenticated by the manifest.
        return MANIFEST_INVALID;
    }
    checked_manifest_length = length;
    return MANIFEST_OK;
}

static bool commit_image(const esp_partition_t *running, const esp_partition_t *target,
                         const uint8_t *manifest)
{
    esp_app_desc_t candidate;
    if (esp_ota_get_partition_description(target, &candidate) != ESP_OK ||
        memcmp(candidate.app_elf_sha256, manifest + 42, HASH_BYTES) != 0 ||
        (memcmp(manifest, "WOT2", 4) == 0 &&
         strncmp(candidate.version, (const char *)manifest + MANIFEST_BYTES, sizeof candidate.version) != 0) ||
        strncmp(candidate.project_name, esp_app_get_description()->project_name, sizeof candidate.project_name) != 0)
        return false;
    trial_t next = {.previous = running->subtype};
    memcpy(next.target, candidate.app_elf_sha256, HASH_BYTES);
    if (persist_trial(&next) != ESP_OK)
        return false;
    if (esp_ota_set_boot_partition(target) != ESP_OK) {
        finish_trial(false);
        return false;
    }
    return true;
}

static void transfer_progress(uint32_t received, uint32_t total)
{
    portENTER_CRITICAL(&manual_lock);
    manual_snapshot.received = received;
    manual_snapshot.total = total;
    if (total)
        manual_snapshot.percent = (uint64_t)received * 100 / total;
    portEXIT_CRITICAL(&manual_lock);
}

typedef struct {
    QueueHandle_t queue;
    SemaphoreHandle_t done;
    uint32_t total;
    int64_t report_us;
} progress_reporter_t;

static void full_progress_worker(void *arg)
{
    progress_reporter_t *reporter = arg;
    uint32_t received;
    while (xQueueReceive(reporter->queue, &received, portMAX_DELAY) == pdTRUE && received) {
        int64_t start = esp_timer_get_time();
        report_status("downloading", received, reporter->total);
        reporter->report_us += esp_timer_get_time() - start;
    }
    xSemaphoreGive(reporter->done);
    vTaskDelete(NULL);
}

static bool start_progress_reporter(progress_reporter_t *reporter)
{
    reporter->queue = xQueueCreate(1, sizeof(uint32_t));
    reporter->done = xSemaphoreCreateBinary();
    return reporter->queue && reporter->done &&
           xTaskCreate(full_progress_worker, "ota_progress", 6144, reporter, 2, NULL) == pdPASS;
}

static void stop_progress_reporter(progress_reporter_t *reporter, bool started)
{
    if (started) {
        const uint32_t stop = 0;
        xQueueOverwrite(reporter->queue, &stop);
        xSemaphoreTake(reporter->done, portMAX_DELAY);
    }
    if (reporter->queue)
        vQueueDelete(reporter->queue);
    if (reporter->done)
        vSemaphoreDelete(reporter->done);
    reporter->queue = NULL;
    reporter->done = NULL;
}

static bool install_full(const uint8_t *manifest)
{
    const esp_partition_t *running = esp_ota_get_running_partition();
    const esp_partition_t *target = esp_ota_get_next_update_partition(NULL);
    uint32_t size = manifest_size(manifest);
    if (!running || running->subtype < 0x10 || running->subtype > 0x11 ||
        !target || target == running || target->subtype < 0x10 || target->subtype > 0x11 ||
        !size || size > target->size)
        return false;
    uint8_t *buffer = heap_caps_malloc(TRANSFER_BYTES, MALLOC_CAP_8BIT);
    if (!buffer)
        return false;
    char digest[65];
    hex(digest, manifest + 78, HASH_BYTES);
    char url[256];
    snprintf(url, sizeof url, "%s/image/%s", board->base_url, digest);
    esp_http_client_handle_t client = client_for(url, HTTP_METHOD_GET);
    esp_ota_handle_t handle = 0;
    bool writing = false;
    bool ok = false;
    mbedtls_md_context_t sha;
    mbedtls_md_init(&sha);
    int64_t length = 0;
    const int64_t transfer_start = esp_timer_get_time();
    ota_timing_t timing = {0};
    progress_reporter_t reporter = {.total = size};
    bool reporting = false;
    if (!open_get(client, &length) || length != size ||
        mbedtls_md_setup(&sha, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 0) != 0 ||
        mbedtls_md_starts(&sha) != 0)
        goto done;
    timing.read_us = esp_timer_get_time() - transfer_start;
    int64_t start = esp_timer_get_time();
    if (esp_ota_begin(target, OTA_WITH_SEQUENTIAL_WRITES, &handle) != ESP_OK)
        goto done;
    timing.write_us += esp_timer_get_time() - start;
    writing = true;
    reporting = start_progress_reporter(&reporter);
    transfer_progress(0, size);
    uint32_t next_report = 25;
    for (uint32_t offset = 0; offset < size;) {
        int chunk = size - offset > TRANSFER_BYTES ? TRANSFER_BYTES : size - offset;
        start = esp_timer_get_time();
        if (read_exact(client, buffer, chunk) != chunk)
            goto done;
        timing.read_us += esp_timer_get_time() - start;
        start = esp_timer_get_time();
        if (mbedtls_md_update(&sha, buffer, chunk) != 0)
            goto done;
        timing.hash_us += esp_timer_get_time() - start;
        start = esp_timer_get_time();
        if (esp_ota_write(handle, buffer, chunk) != ESP_OK)
            goto done;
        timing.write_us += esp_timer_get_time() - start;
        offset += chunk;
        transfer_progress(offset, size);
        if (next_report < 100 && (uint64_t)offset * 100 >= (uint64_t)size * next_report) {
            if (reporting)
                xQueueOverwrite(reporter.queue, &offset);
            next_report += 25;
        }
        vTaskDelay(1);
    }
    timing.elapsed_us = esp_timer_get_time() - transfer_start;
    esp_http_client_cleanup(client);
    client = NULL;
    set_state(BODY_CLOUD_VERIFYING, 100, NULL);
    stop_progress_reporter(&reporter, reporting);
    reporting = false;
    timing.report_us = reporter.report_us;
    report_status_timed("verifying", size, size, &timing);
    uint8_t actual[HASH_BYTES];
    if (mbedtls_md_finish(&sha, actual) != 0 || memcmp(actual, manifest + 78, HASH_BYTES) != 0)
        goto done;
    esp_err_t result = esp_ota_end(handle);
    writing = false;
    ok = result == ESP_OK && commit_image(running, target, manifest);
done:
    stop_progress_reporter(&reporter, reporting);
    if (writing)
        esp_ota_abort(handle);
    if (client)
        esp_http_client_cleanup(client);
    mbedtls_md_free(&sha);
    free(buffer);
    return ok;
}

#ifdef CONFIG_BODY_EE05_CLOUD_OTA
enum { DELTA_BASE_SIZE = 69, DELTA_BASE_SHA = 73, DELTA_SIG_CAPACITY = 80 };
/* WDP1 / algorithm / WOT2 SHA256 / base build / base length / base SHA256 /
 * patch length / patch SHA256. The ECDSA signature follows that fixed body. */
enum { WDP_BODY = 141, WDP_PATCH_SIZE = 105, WDP_PATCH_SHA = 109 };
static const char delta_domain[] = "BODY-FW-DELTA-V1";

typedef struct {
    const esp_partition_t *source;
    uint32_t source_size;
    uint32_t target_size;
    uint32_t written;
    esp_ota_handle_t ota;
    mbedtls_md_context_t output_hash;
} delta_output_t;

static esp_err_t delta_read(uint8_t *buffer, size_t length, int offset, void *user)
{
    const delta_output_t *state = user;
    if (offset < 0 || (uint32_t)offset > state->source_size ||
        length > state->source_size - (uint32_t)offset)
        return ESP_ERR_INVALID_SIZE;
    return esp_partition_read(state->source, offset, buffer, length);
}

static esp_err_t delta_write(const uint8_t *buffer, size_t length, void *user)
{
    delta_output_t *state = user;
    if (length > state->target_size - state->written ||
        mbedtls_md_update(&state->output_hash, buffer, length))
        return ESP_ERR_INVALID_SIZE;
    esp_err_t result = esp_ota_write(state->ota, buffer, length);
    if (result == ESP_OK)
        state->written += length;
    return result;
}

static void delta_mode(uint8_t mode)
{
    portENTER_CRITICAL(&manual_lock);
    manual_snapshot.transfer = mode;
    portEXIT_CRITICAL(&manual_lock);
}

static bool verify_base(delta_output_t *state, uint8_t buffer[TRANSFER_BYTES], const uint8_t *expected)
{
    const mbedtls_md_info_t *info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    mbedtls_md_context_t hash;
    mbedtls_md_init(&hash);
    bool ok = mbedtls_md_setup(&hash, info, 0) == 0 && mbedtls_md_starts(&hash) == 0;
    for (uint32_t offset = 0; ok && offset < state->source_size;) {
        size_t count = state->source_size - offset;
        if (count > TRANSFER_BYTES)
            count = TRANSFER_BYTES;
        ok = delta_read(buffer, count, offset, state) == ESP_OK && mbedtls_md_update(&hash, buffer, count) == 0;
        offset += count;
        vTaskDelay(1);
    }
    uint8_t actual[HASH_BYTES];
    ok = ok && mbedtls_md_finish(&hash, actual) == 0 && !memcmp(actual, expected, HASH_BYTES);
    mbedtls_md_free(&hash);
    return ok;
}

static bool read_delta_desc(const uint8_t *manifest, uint8_t description[WDP_BODY])
{
    if (!checked_manifest_length || memcmp(manifest, "WOT2", 4))
        return false;
    char digest[65], url[256];
    uint8_t hash[HASH_BYTES];
    if (mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), manifest,
                   checked_manifest_length, hash))
        return false;
    hex(digest, hash, HASH_BYTES);
    snprintf(url, sizeof url, "%s/delta/%s", board->base_url, digest);
    esp_http_client_handle_t client = client_for(url, HTTP_METHOD_GET);
    int64_t length = 0;
    uint8_t data[WDP_BODY + DELTA_SIG_CAPACITY];
    bool ok = open_get(client, &length) && length > WDP_BODY && length <= (int64_t)sizeof data &&
              read_exact(client, data, (int)length) == length &&
              !memcmp(data, "WDP1", 4) && data[4] == 1 &&
              !memcmp(data + 5, hash, HASH_BYTES) &&
              !memcmp(data + 37, running_hash(), HASH_BYTES);
    if (client)
        esp_http_client_cleanup(client);
    if (!ok)
        return false;
    uint8_t signed_data[sizeof delta_domain - 1 + WDP_BODY];
    memcpy(signed_data, delta_domain, sizeof delta_domain - 1);
    memcpy(signed_data + sizeof delta_domain - 1, data, WDP_BODY);
    if (!body_ota_verify_signature(signed_data, sizeof signed_data, data + WDP_BODY, length - WDP_BODY))
        return false;
    memcpy(description, data, WDP_BODY);
    return true;
}

static bool install_delta(const uint8_t *manifest, const uint8_t *desc)
{
    const esp_partition_t *source = esp_ota_get_running_partition();
    const esp_partition_t *target = esp_ota_get_next_update_partition(NULL);
    delta_output_t state = {.source = source, .source_size = le32(desc + DELTA_BASE_SIZE),
                            .target_size = manifest_size(manifest)};
    uint32_t patch_size = le32(desc + WDP_PATCH_SIZE);
    if (!source || !target || target == source || source->subtype < 0x10 || source->subtype > 0x11 ||
        target->subtype < 0x10 || target->subtype > 0x11 || !state.source_size ||
        state.source_size > source->size || !state.target_size || state.target_size > target->size ||
        !patch_size || 5ULL * patch_size > 4ULL * state.target_size)
        return false;
    uint8_t *buffer = heap_caps_malloc(TRANSFER_BYTES, MALLOC_CAP_8BIT);
    if (!buffer)
        return false;
    bool writing = false, ok = false;
    esp_http_client_handle_t client = NULL;
    esp_delta_ota_handle_t decoder = NULL;
    mbedtls_md_context_t patch_hash;
    mbedtls_md_init(&patch_hash);
    mbedtls_md_init(&state.output_hash);
    const mbedtls_md_info_t *info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!verify_base(&state, buffer, desc + DELTA_BASE_SHA) ||
        mbedtls_md_setup(&patch_hash, info, 0) || mbedtls_md_starts(&patch_hash) ||
        mbedtls_md_setup(&state.output_hash, info, 0) || mbedtls_md_starts(&state.output_hash))
        goto done;
    char digest[65], url[256];
    hex(digest, desc + WDP_PATCH_SHA, HASH_BYTES);
    snprintf(url, sizeof url, "%s/patch/%s", board->base_url, digest);
    client = client_for(url, HTTP_METHOD_GET);
    int64_t length = 0;
    if (!open_get(client, &length) || length != patch_size ||
        esp_ota_begin(target, OTA_WITH_SEQUENTIAL_WRITES, &state.ota) != ESP_OK)
        goto done;
    writing = true;
    esp_delta_ota_cfg_t config = {.user_data = &state, .read_cb_with_user_data = delta_read,
                                  .write_cb_with_user_data = delta_write};
    decoder = esp_delta_ota_init(&config);
    if (!decoder)
        goto done;
    delta_mode(1);
    transfer_progress(0, patch_size);
    body_cloud_ota_report("delta_downloading");
    uint32_t next_report = 25;
    for (uint32_t offset = 0; offset < patch_size;) {
        int chunk = patch_size - offset > TRANSFER_BYTES ? TRANSFER_BYTES : patch_size - offset;
        if (read_exact(client, buffer, chunk) != chunk || mbedtls_md_update(&patch_hash, buffer, chunk) ||
            esp_delta_ota_feed_patch(decoder, buffer, chunk) != ESP_OK)
            goto done;
        offset += chunk;
        transfer_progress(offset, patch_size);
        unsigned progress = (uint64_t)offset * 100 / patch_size;
        if (progress >= next_report) {
            set_state(BODY_CLOUD_DOWNLOADING, progress, NULL);
            report_status("delta_downloading", offset, patch_size);
            next_report = progress + 25;
        }
        vTaskDelay(1);
    }
    uint8_t actual[HASH_BYTES];
    if (mbedtls_md_finish(&patch_hash, actual) || memcmp(actual, desc + WDP_PATCH_SHA, HASH_BYTES) ||
        esp_delta_ota_finalize(decoder) != ESP_OK || state.written != state.target_size ||
        mbedtls_md_finish(&state.output_hash, actual) || memcmp(actual, manifest + 78, HASH_BYTES))
        goto done;
    set_state(BODY_CLOUD_VERIFYING, 100, NULL);
    report_status("verifying", state.target_size, state.target_size);
    esp_err_t result = esp_ota_end(state.ota);
    writing = false;
    ok = result == ESP_OK && commit_image(source, target, manifest);
done:
    if (decoder)
        esp_delta_ota_deinit(decoder);
    if (client)
        esp_http_client_cleanup(client);
    if (writing)
        esp_ota_abort(state.ota);
    mbedtls_md_free(&patch_hash);
    mbedtls_md_free(&state.output_hash);
    free(buffer);
    return ok;
}
#endif

static bool install(const uint8_t *manifest)
{
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
    uint8_t descriptor[WDP_BODY];
    if (read_delta_desc(manifest, descriptor)) {
        if (install_delta(manifest, descriptor))
            return true;
        delta_mode(2);
        transfer_progress(0, manifest_size(manifest));
        set_state(BODY_CLOUD_DOWNLOADING, 0, NULL);
        body_cloud_ota_report("delta_fallback");
    }
#endif
    return install_full(manifest);
}

static bool confirm_trial(void)
{
    return confirm_running_partition() && finish_trial(false) == ESP_OK;
}

static bool run_update(const uint8_t *manifest)
{
    if (xSemaphoreTake(flash_lock, 0) != pdTRUE)
        return false;
    bool permitted = !body_ota_transfer_active() && (!board->reserve || board->reserve());
    if (permitted) {
        body_cloud_ota_report("downloading");
        if (install(manifest)) {
            set_state(BODY_CLOUD_RESTARTING, 100, NULL);
            body_cloud_ota_report("staged");
            esp_restart();
        }
        set_state(BODY_CLOUD_FAILED, 0, NULL);
        body_cloud_ota_report("failed");
        if (board->release)
            board->release();
    }
    xSemaphoreGive(flash_lock);
    return permitted;
}

static bool ganglion_request(char version[33])
{
    char url[256], json[192], identity[13], response[34];
    hex(identity, mac, sizeof mac);
    body_cloud_ota_snapshot_t snapshot;
    body_cloud_ota_snapshot(&snapshot);
    snprintf(url, sizeof url, "%s/ganglion", board->base_url);
    int length = snprintf(json, sizeof json,
                          "{\"mac\":\"%s\",\"version\":\"%s\",\"state\":%u,\"percent\":%u}",
                          identity, esp_app_get_description()->version,
                          (unsigned)snapshot.state, (unsigned)snapshot.percent);
    esp_http_client_handle_t client = client_for_timeout(url, HTTP_METHOD_POST, 2500);
    if (!client)
        return false;
    bool accepted = false;
    if (length > 0 && length < (int)sizeof json &&
        esp_http_client_set_header(client, "Content-Type", "application/json") == ESP_OK &&
        esp_http_client_open(client, length) == ESP_OK &&
        esp_http_client_write(client, json, length) == length) {
        int64_t bytes = esp_http_client_fetch_headers(client);
        if (esp_http_client_get_status_code(client) == 200 && bytes > 0 && bytes < (int)sizeof response &&
            read_exact(client, (uint8_t *)response, (int)bytes) == bytes) {
            response[bytes] = 0;
            if (bytes == 1 && response[0] == 'C') {
                version[0] = 0;
                accepted = true;
            } else if (bytes > 1 && response[0] == 'A' &&
                       strspn(response + 1, "0123456789.") == (size_t)bytes - 1) {
                memcpy(version, response + 1, (size_t)bytes);
                accepted = true;
            }
        }
    }
    esp_http_client_cleanup(client);
    return accepted;
}

static void ganglion_command(uint8_t manifest[MANIFEST_CAPACITY])
{
    char version[33];
    if (!board->healthy() || !ganglion_request(version))
        return;
    portENTER_CRITICAL(&manual_lock);
    bool accept = manual_request == REQUEST_NONE;
    if (accept) {
        manual_snapshot.state = BODY_CLOUD_CHECKING;
        manual_snapshot.percent = 0;
        manual_snapshot.version[0] = 0;
    }
    portEXIT_CRITICAL(&manual_lock);
    if (!accept)
        return;
    manifest_result_t result = read_manifest(manifest);
    if (result == MANIFEST_NONE) {
        set_state(BODY_CLOUD_NO_UPDATE, 0, NULL);
    } else if (result != MANIFEST_OK) {
        set_state(BODY_CLOUD_FAILED, 0, NULL);
    } else {
        const char *advertised = (const char *)manifest + MANIFEST_BYTES;
        if (!version[0]) {
            set_state(BODY_CLOUD_AVAILABLE, 0, advertised);
        } else if (strncmp(version, advertised, 32)) {
            set_state(BODY_CLOUD_FAILED, 0, NULL);
        } else {
            set_state(BODY_CLOUD_DOWNLOADING, 0, advertised);
            if (!run_update(manifest))
                set_state(BODY_CLOUD_BUSY, 0, NULL);
        }
    }
}

static void manual_worker(void)
{
    uint8_t manifest[MANIFEST_CAPACITY];
    bool announced = false;
    for (;;) {
        if (!announced && board->healthy())
            announced = body_cloud_ota_report(rolled_back ? "rolled_back" :
                board->woke && board->woke() ? "woke" : "booted");
        TickType_t interval = board->ganglion ? pdMS_TO_TICKS(8000) :
                              announced ? portMAX_DELAY : pdMS_TO_TICKS(POLL_MS);
        if (!ulTaskNotifyTake(pdTRUE, interval)) {
            if (board->ganglion)
                ganglion_command(manifest);
            continue;
        }
        portENTER_CRITICAL(&manual_lock);
        request_t request = manual_request;
        manual_request = REQUEST_NONE;
        portEXIT_CRITICAL(&manual_lock);
        if (!board->healthy()) {
            set_state(BODY_CLOUD_OFFLINE, 0, NULL);
            continue;
        }
        if (request == REQUEST_CHECK) {
            manifest_result_t result = read_manifest(manifest);
            if (result == MANIFEST_OK)
                set_state(BODY_CLOUD_AVAILABLE, 0, (const char *)manifest + MANIFEST_BYTES);
            else
                set_state(result == MANIFEST_NONE ? BODY_CLOUD_NO_UPDATE : BODY_CLOUD_FAILED, 0, NULL);
        } else if (request == REQUEST_APPLY && !run_update(manifest)) {
            set_state(BODY_CLOUD_BUSY, 0, NULL);
        }
    }
}

static void remote_worker(void *arg)
{
    if (esp_efuse_mac_get_default(mac) != ESP_OK || !body_ota_key_is_configured() ||
        storage_error != ESP_OK || !flash_lock) {
        if (trial_boot)
            rollback();
        vTaskDelete(NULL);
        return;
    }
    bool started_trial = body_cloud_ota_is_trial();
    bool attempted_report = false;
    while (trial_boot) {
        bool healthy = board->healthy();
        // A missing relay must never veto local confirmation. Skip telemetry near the deadline.
        if (healthy && !attempted_report && xTaskGetTickCount() - boot_tick < pdMS_TO_TICKS(TRIAL_MS - 5000)) {
            attempted_report = true;
            (void)body_cloud_ota_report("trial");
            healthy = board->healthy();
        }
        if (healthy && confirm_trial()) {
            trial_boot = false;
            break;
        }
        if (xTaskGetTickCount() - boot_tick >= pdMS_TO_TICKS(TRIAL_MS))
            rollback();
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
    if (board->manual) {
        if (started_trial)
            set_state(BODY_CLOUD_CONFIRMED, 100, NULL);
        portENTER_CRITICAL(&manual_lock);
        worker_task = xTaskGetCurrentTaskHandle();
        portEXIT_CRITICAL(&manual_lock);
        manual_worker();
        return;
    }
    bool announced = false;
    for (;;) {
        if (board->healthy()) {
            if (!announced)
                announced = body_cloud_ota_report(rolled_back ? "rolled_back" :
                    board->woke && board->woke() ? "woke" : "booted");
            uint8_t manifest[MANIFEST_CAPACITY];
            if (read_manifest(manifest) == MANIFEST_OK)
                run_update(manifest);
        } else {
            announced = false;
        }
        vTaskDelay(pdMS_TO_TICKS(POLL_MS));
    }
}

void body_cloud_ota_start(void)
{
    if (!board || !board->base_url || strncmp(board->base_url, "https://", 8) != 0 ||
        strlen(board->base_url) > 160 || !board->certificate || !board->authorization || !board->healthy)
        return;
    if (xTaskCreate(remote_worker, "body_cloud_ota", 10240, NULL, 3, NULL) != pdPASS && trial_boot)
        rollback();
}
