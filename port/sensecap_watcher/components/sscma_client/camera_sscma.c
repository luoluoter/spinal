/*
 * Copyright (c) Meta Platforms, Inc. and affiliates.
 * Modified 2026 by CodeCraft AI Hardware contributors.
 * Derived from the imported hardware reference esp32/components/camera/camera_sscma.c (Apache 2.0).
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

/* The sequence and timings follow Seeed's sscma_client (SenseCAP-Watcher-Firmware,
 * Apache-2.0): reset held 100 ms then 200 ms to start, 2 ms between transfers,
 * 12 MHz SPI mode 0, and the image in the SAMPLE event after the response.
 * Unlike there, it doesn't wait for an INIT@STAT event, which the Watcher's
 * chip didn't send when tested. */

#include "camera_sscma.h"

#include <stdio.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

#include "cJSON.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_pm.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/idf_additions.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mbedtls/base64.h"
#include "nvs.h"
#include "sscma_proto.h"

static const char *TAG = "camera_sscma";

/* The vendor BSP runs this link at 12 MHz, but on the field unit MISO reads
 * degraded with speed (clean at 100 kHz, bit errors by 400 kHz, all-0xFF at
 * 1 MHz) while a 50 kHz GPIO bit-bang of the same pins was perfect. Until
 * that gap is understood, run conservatively: a 640x480 capture takes ~7 s. */
#define SPI_HZ (100 * 1000)
#define GAP_MS 2                 /* between transfers, as Seeed's client waits */
#define RESET_HOLD_MS 100
#define RESET_START_MS 200
#define BOOT_MS 5000             /* power-up to its first answer */
#define RAIL_BLEED_MS 500        /* off this long so the rail bleeds and the chip truly PORs */
#define BOOT_RETRY_MS 250        /* asks again this often while it boots */
#define REPLY_MS 12000           /* first cold-start SAMPLE can take seconds */
#define SAMPLE_MS 15000          /* the SAMPLE event, with the image */
#define POLL_MS 10
#define RX_MAX (512 * 1024)      /* a reply with a 640x480 JPEG in base64 fits well under this */

static camera_sscma_config_t s_cfg;
static bool s_configured;
static spi_device_handle_t s_dev;
static uint8_t *s_tx;            /* one packet, DMA-capable, while powered */
static uint8_t *s_rx;            /* one read, DMA-capable, while powered */
static sscma_rx_t s_replies = { .max = RX_MAX };
static bool s_faulted;
static bool s_model_read;
static uint8_t s_preferred_model;

static esp_err_t power_down(void);

/* Waits until the chip signals a waiting reply (it queues INIT@STAT? at the end
 * of its boot) or `ms` passes. Returns true if the pin asserted. */
static bool wait_sync(int ms)
{
    int64_t deadline = esp_timer_get_time() + ms * 1000LL;
    while (!s_cfg.has_data()) {
        if (esp_timer_get_time() >= deadline) {
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(POLL_MS));
    }
    return true;
}

#if CONFIG_PM_ENABLE
static esp_pm_lock_handle_t s_awake;   /* light sleep would stop the bus mid-capture */
static bool s_awake_held;
#endif

static esp_err_t transfer(const uint8_t *tx, uint8_t *rx, size_t n)
{
    vTaskDelay(pdMS_TO_TICKS(GAP_MS));
    spi_transaction_t t = {
        .length = n * 8,
        .rxlength = rx ? n * 8 : 0,
        .tx_buffer = tx,
        .rx_buffer = rx,
    };
    return spi_device_transmit(s_dev, &t);
}

static esp_err_t send_packet(uint8_t cmd, const uint8_t *payload, uint16_t len)
{
    sscma_packet(s_tx, cmd, payload, len);
    return transfer(s_tx, NULL, SSCMA_PACKET);
}

static esp_err_t command(const char *at)
{
    size_t n = strlen(at);
    for (size_t off = 0; off < n; off += SSCMA_MAX_PAYLOAD) {
        size_t part = n - off < SSCMA_MAX_PAYLOAD ? n - off : SSCMA_MAX_PAYLOAD;
        ESP_RETURN_ON_ERROR(send_packet(SSCMA_CMD_WRITE, (const uint8_t *)at + off, part), TAG, "write");
    }
    return ESP_OK;
}

/* Moves what the chip has waiting into s_replies; *got is how much. */
static esp_err_t receive(size_t *got)
{
    *got = 0;
    if (!s_cfg.has_data()) {
        return ESP_OK;
    }
    ESP_RETURN_ON_ERROR(send_packet(SSCMA_CMD_AVAILABLE, NULL, 0), TAG, "available");
    ESP_RETURN_ON_ERROR(transfer(NULL, s_rx, 2), TAG, "available length");
    size_t len = s_rx[0] << 8 | s_rx[1];
    if (len == 0xffff) {  /* 0xffff = empty */
        len = 0;
    }
    while (*got < len) {
        uint16_t part = len - *got < SSCMA_MAX_READ ? len - *got : SSCMA_MAX_READ;
        ESP_RETURN_ON_ERROR(send_packet(SSCMA_CMD_READ, NULL, part), TAG, "read");
        ESP_RETURN_ON_ERROR(transfer(NULL, s_rx, part), TAG, "read data");
        if (!sscma_rx_feed(&s_replies, s_rx, part)) {
            ESP_LOGW(TAG, "reply too big, dropped");
        }
        *got += part;
    }
    return ESP_OK;
}

static int int_field(const cJSON *j, const char *key)
{
    const cJSON *v = cJSON_GetObjectItem(j, key);
    return cJSON_IsNumber(v) ? v->valueint : -1;
}

/* The next reply of `type` whose name contains `name`, or NULL after timeout_ms.
 * Others (logs, earlier events) are dropped. The caller deletes it. */
static cJSON *wait_for(int type, const char *name, int timeout_ms)
{
    int64_t deadline = esp_timer_get_time() + timeout_ms * 1000LL;
    for (;;) {
        char *json;
        while ((json = sscma_rx_next(&s_replies))) {
            cJSON *j = cJSON_Parse(json);
            const char *n = cJSON_GetStringValue(cJSON_GetObjectItem(j, "name"));
            if (j && int_field(j, "type") == type && n && strstr(n, name)) {
                return j;
            }
            ESP_LOGD(TAG, "skipped: %.80s", json);
            cJSON_Delete(j);
        }
        if (esp_timer_get_time() >= deadline) {
            return NULL;
        }
        size_t got;
        if (receive(&got) != ESP_OK) {
            return NULL;
        }
        if (!got) {
            vTaskDelay(pdMS_TO_TICKS(POLL_MS));
        }
    }
}

/* Sends `at` and waits up to timeout_ms for its response; ESP_OK if the chip took it. */
static esp_err_t request(const char *at, const char *name, int timeout_ms)
{
    ESP_RETURN_ON_ERROR(command(at), TAG, "%s", name);
    cJSON *r = wait_for(SSCMA_TYPE_RESPONSE, name, timeout_ms);
    bool answered = r != NULL;
    int code = answered ? int_field(r, "code") : -1;
    cJSON_Delete(r);
    if (!answered) {
        return ESP_ERR_TIMEOUT;
    }
    if (code) {
        ESP_LOGW(TAG, "%s refused (code %d)", name, code);
        return ESP_FAIL;
    }
    return ESP_OK;
}

static cJSON *query_data(const char *at, const char *name)
{
    if (command(at) != ESP_OK)
        return NULL;
    cJSON *reply = wait_for(SSCMA_TYPE_RESPONSE, name, 2500);
    cJSON *data = NULL;
    if (reply && int_field(reply, "code") == 0)
        data = cJSON_DetachItemFromObject(reply, "data");
    cJSON_Delete(reply);
    return data;
}

static int model_id(void)
{
    cJSON *data = query_data("AT+MODEL?\r\n", "MODEL");
    int id = int_field(data, "id");
    cJSON_Delete(data);
    return id;
}

static esp_err_t select_model(uint8_t model)
{
    if (model_id() == model)
        return ESP_OK;
    char command[25];
    snprintf(command, sizeof command, "AT+MODEL=%u\r\n", model);
    esp_err_t error = request(command, "MODEL", REPLY_MS);
    if (error == ESP_OK && model_id() != model)
        error = ESP_ERR_INVALID_RESPONSE;
    return error;
}

static void read_model_preference(void)
{
    if (s_model_read)
        return;
    nvs_handle_t nvs;
    if (nvs_open("body-watcher", NVS_READONLY, &nvs) == ESP_OK) {
        nvs_get_u8(nvs, "model", &s_preferred_model);
        nvs_close(nvs);
    }
    s_model_read = true;
}

static esp_err_t save_model_preference(uint8_t model)
{
    nvs_handle_t nvs;
    esp_err_t error = nvs_open("body-watcher", NVS_READWRITE, &nvs);
    if (error != ESP_OK)
        return error;
    error = nvs_set_u8(nvs, "model", model);
    if (error == ESP_OK)
        error = nvs_commit(nvs);
    nvs_close(nvs);
    if (error == ESP_OK)
        s_preferred_model = model;
    return error;
}

static esp_err_t sscma_init(void)
{
    ESP_RETURN_ON_FALSE(!s_faulted, ESP_ERR_INVALID_STATE, TAG, "reset after incomplete cleanup");
    const spi_bus_config_t bus = {
        .sclk_io_num = s_cfg.sclk,
        .mosi_io_num = s_cfg.mosi,
        .miso_io_num = s_cfg.miso,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = SSCMA_MAX_READ + 1,
    };
    esp_err_t ret = spi_bus_initialize(s_cfg.host, &bus, SPI_DMA_CH_AUTO);
    ESP_RETURN_ON_FALSE(ret == ESP_OK || ret == ESP_ERR_INVALID_STATE, ret, TAG, "spi bus");
    const spi_device_interface_config_t dev = {
        .clock_speed_hz = SPI_HZ,
        .mode = 0,
        .input_delay_ns = 20,   /* GPIO-matrix MISO path delay */
        .cs_ena_pretrans = 8,   /* CS low this many APB cycles before the first clock */
        .spics_io_num = s_cfg.cs,
        .queue_size = 1,
    };
    if (!s_dev) {
        ESP_GOTO_ON_ERROR(spi_bus_add_device(s_cfg.host, &dev, &s_dev), fail, TAG, "spi device");
    }
#if CONFIG_PM_ENABLE
    if (!s_awake) {
        ESP_GOTO_ON_ERROR(esp_pm_lock_create(ESP_PM_NO_LIGHT_SLEEP, 0, "camera", &s_awake), fail, TAG, "pm lock");
    }
#endif
    if (s_cfg.reset) ESP_GOTO_ON_ERROR(s_cfg.reset(true), fail, TAG, "initial reset");
    return ESP_OK;

fail:
#if CONFIG_PM_ENABLE
    if (s_awake) {
        if (esp_pm_lock_delete(s_awake) == ESP_OK) s_awake = NULL;
        else s_faulted = true;
    }
#endif
    if (s_dev) {
        if (spi_bus_remove_device(s_dev) == ESP_OK) s_dev = NULL;
        else s_faulted = true;
    }
    /* SPI2 is shared board state; retain the bus for storage and later retry. */
    return ret;
}

/* The image in a SAMPLE event, decoded into `out`. */
static esp_err_t take_image(const cJSON *event, camera_frame_t *out)
{
    const cJSON *data = cJSON_GetObjectItem(event, "data");
    const char *b64 = cJSON_GetStringValue(cJSON_GetObjectItem(data, "image"));
    ESP_RETURN_ON_FALSE(b64 && *b64, 0x7901, TAG, "no image in the sample");
    size_t b64_len = strlen(b64), len = 0;
    uint8_t *jpeg = heap_caps_malloc(b64_len / 4 * 3 + 3, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    ESP_RETURN_ON_FALSE(jpeg, ESP_ERR_NO_MEM, TAG, "image buffer");
    if (mbedtls_base64_decode(jpeg, b64_len / 4 * 3 + 3, &len, (const unsigned char *)b64, b64_len) || len < 4
        || jpeg[0] != 0xff || jpeg[1] != 0xd8) {
        free(jpeg);
        ESP_LOGW(TAG, "the sample isn't a JPEG");
        return 0x7902;
    }
    const cJSON *res = cJSON_GetObjectItem(data, "resolution");
    out->jpeg = jpeg;
    out->len = len;
    out->width = cJSON_GetArraySize(res) == 2 ? cJSON_GetArrayItem(res, 0)->valueint : 0;
    out->height = cJSON_GetArraySize(res) == 2 ? cJSON_GetArrayItem(res, 1)->valueint : 0;
    return ESP_OK;
}

/* Powers the chip, waits for boot and sets resolution. Failure attempts shutdown;
 * an incomplete shutdown faults this backend until reset. */
static esp_err_t power_up(int resolution, bool apply_model)
{
    ESP_RETURN_ON_FALSE(!s_faulted, ESP_ERR_INVALID_STATE, TAG, "reset after incomplete cleanup");
    int64_t t0 = esp_timer_get_time();
#if CONFIG_PM_ENABLE
    ESP_RETURN_ON_ERROR(esp_pm_lock_acquire(s_awake), TAG, "stay awake");
    s_awake_held = true;
#endif
    /* Internal DMA RAM is scarce, so these are only held while it's on. */
    s_tx = heap_caps_malloc(SSCMA_PACKET, MALLOC_CAP_DMA);
    s_rx = heap_caps_malloc(SSCMA_MAX_READ + 1, MALLOC_CAP_DMA);
    /* The rail's capacitance keeps the chip alive across a short off, so it
     * never power-on resets and can stay wedged; bleed it first. */
    esp_err_t err = s_tx && s_rx ? s_cfg.power(false) : ESP_ERR_NO_MEM;
    if (err == ESP_OK) {
        vTaskDelay(pdMS_TO_TICKS(RAIL_BLEED_MS));
        err = s_cfg.power(true);
    }
    /* The vendor sequence: let the chip boot off the rail (SYNC asserts),
     * then pulse reset. Pulsing before the boot finished broke captures. */
    if (err == ESP_OK && s_cfg.reset) {
        wait_sync(BOOT_MS);
        err = s_cfg.reset(true);
        if (err == ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(RESET_HOLD_MS));
            err = s_cfg.reset(false);
        }
        if (err == ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(RESET_START_MS));
            wait_sync(BOOT_MS);
        }
    }
    if (err == ESP_OK) {
        /* The chip queues INIT@ events at the end of its boot; asking until
         * it answers covers the units whose SYNC line we can't see. */
        char at[32];
        snprintf(at, sizeof(at), "AT+SENSOR=1,1,%d\r\n", resolution);
        int64_t booted_by = esp_timer_get_time() + BOOT_MS * 1000LL;
        do {
            err = request(at, "SENSOR", BOOT_RETRY_MS);
        } while (err == ESP_ERR_TIMEOUT && esp_timer_get_time() < booted_by);
    }
    if (err == ESP_OK && apply_model) {
        read_model_preference();
        if (s_preferred_model)
            err = select_model(s_preferred_model);
    }
    if (err == ESP_OK) {
        ESP_LOGI(TAG, "camera up in %lld ms", (esp_timer_get_time() - t0) / 1000);
    } else {
        ESP_LOGW(TAG, "camera didn't start: %s", esp_err_to_name(err));
        power_down();
    }
    return err;
}

static esp_err_t power_down(void)
{
    esp_err_t ret = s_cfg.reset ? s_cfg.reset(true) : ESP_OK;
    esp_err_t power_ret = s_cfg.power(false);
    if (ret == ESP_OK) ret = power_ret;
    sscma_rx_free(&s_replies);
    free(s_tx);
    free(s_rx);
    s_tx = s_rx = NULL;
#if CONFIG_PM_ENABLE
    if (s_awake_held) {
        esp_err_t pm_ret = esp_pm_lock_release(s_awake);
        if (pm_ret == ESP_OK) s_awake_held = false;
        if (ret == ESP_OK) ret = pm_ret;
    }
#endif
    if (ret != ESP_OK) {
        s_faulted = true;
        ESP_LOGE(TAG, "camera shutdown incomplete; reset required");
    }
    return ret;
}

esp_err_t camera_sscma_begin_update(void)
{
    if (!s_dev) {
        esp_err_t error = sscma_init();
        if (error != ESP_OK)
            return error;
    }
    esp_err_t error = power_up(s_cfg.stream_resolution, false);
    if (error != ESP_OK)
        return error;
    error = command("AT+OTA\r\n");
    if (error == ESP_OK && s_cfg.reset) {
        vTaskDelay(pdMS_TO_TICKS(100));
        error = s_cfg.reset(true);
        if (error == ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(50));
            error = s_cfg.reset(false);
        }
    }
    if (error != ESP_OK)
        power_down();
    return error;
}

esp_err_t camera_sscma_end_update(void)
{
    return power_down();
}

static void append_model_info(cJSON *status)
{
    cJSON *reply = query_data("AT+INFO?\r\n", "INFO");
    const char *encoded = cJSON_GetStringValue(cJSON_GetObjectItem(reply, "info"));
    if (!encoded || strlen(encoded) > 7500) {
        cJSON_Delete(reply);
        return;
    }
    size_t capacity = strlen(encoded) / 4 * 3 + 4;
    char *decoded = malloc(capacity);
    size_t length;
    if (decoded && mbedtls_base64_decode((unsigned char *)decoded, capacity - 1, &length,
                                        (const unsigned char *)encoded, strlen(encoded)) == 0) {
        decoded[length] = 0;
        cJSON *data = cJSON_Parse(decoded);
        cJSON *compact = cJSON_CreateObject();
        const char *fields[] = {"uuid", "name", "version", "checksum"};
        if (compact) {
            for (size_t i = 0; i < sizeof fields / sizeof fields[0]; ++i) {
                const char *value = cJSON_GetStringValue(cJSON_GetObjectItem(data, fields[i]));
                if (value && strlen(value) <= 96)
                    cJSON_AddStringToObject(compact, fields[i], value);
            }
            if (!cJSON_GetArraySize(compact) || !cJSON_AddItemToObject(status, "info", compact))
                cJSON_Delete(compact);
        }
        cJSON_Delete(data);
    }
    free(decoded);
    cJSON_Delete(reply);
}

esp_err_t camera_sscma_models(int requested, char *output, size_t capacity)
{
    if (requested < -1 || requested > UINT8_MAX)
        return ESP_ERR_INVALID_ARG;
    if (!s_dev) {
        esp_err_t error = sscma_init();
        if (error != ESP_OK)
            return error;
    }
    read_model_preference();
    esp_err_t error = power_up(s_cfg.stream_resolution, requested == -1);
    if (error != ESP_OK)
        return error;

    cJSON *models = query_data("AT+MODELS?\r\n", "MODELS");
    if (!models)
        error = ESP_ERR_INVALID_RESPONSE;
    if (requested > 0 && error == ESP_OK) {
        cJSON *entries = cJSON_IsArray(models) ? models : cJSON_GetObjectItem(models, "models");
        cJSON *entry;
        bool found = false;
        cJSON_ArrayForEach(entry, entries)
            if (int_field(entry, "id") == requested)
                found = true;
        error = found ? select_model(requested) : ESP_ERR_NOT_FOUND;
    }
    int active = error == ESP_OK ? model_id() : -1;
    if (error == ESP_OK && active < 0)
        error = ESP_ERR_INVALID_RESPONSE;
    cJSON *status = error == ESP_OK ? cJSON_CreateObject() : NULL;
    if (error == ESP_OK && !status)
        error = ESP_ERR_NO_MEM;
    if (status) {
        cJSON_AddNumberToObject(status, "active_model", active);
        cJSON_AddNumberToObject(status, "preferred_model", requested < 0 ? s_preferred_model : requested);
        if (cJSON_AddItemToObject(status, "models", models)) {
            models = NULL;
            append_model_info(status);
            if (!cJSON_PrintPreallocated(status, output, capacity, false)) {
                cJSON_DeleteItemFromObject(status, "info");
                if (!cJSON_PrintPreallocated(status, output, capacity, false))
                    error = ESP_ERR_INVALID_SIZE;
            }
        } else {
            error = ESP_ERR_NO_MEM;
        }
    }
    cJSON_Delete(status);
    cJSON_Delete(models);
    esp_err_t cleanup = power_down();
    if (error == ESP_OK)
        error = cleanup;
    if (error == ESP_OK && requested >= 0)
        error = save_model_preference(requested);
    return error;
}

esp_err_t camera_sscma_infer(char *output, size_t capacity)
{
    if (!s_dev) {
        esp_err_t error = sscma_init();
        if (error != ESP_OK)
            return error;
    }
    esp_err_t error = power_up(s_cfg.stream_resolution, true);
    if (error != ESP_OK)
        return error;
    error = request("AT+INVOKE=1,0,1\r\n", "INVOKE", REPLY_MS);
    if (error == ESP_OK) {
        cJSON *event = wait_for(SSCMA_TYPE_EVENT, "INVOKE", SAMPLE_MS);
        cJSON *data = cJSON_GetObjectItem(event, "data");
        if (cJSON_IsObject(data) && int_field(event, "code") == 0) {
            cJSON_DeleteItemFromObject(data, "image");
            int active = model_id();
            if (active >= 0)
                cJSON_AddNumberToObject(data, "model_id", active);
            if (!cJSON_PrintPreallocated(data, output, capacity, false))
                error = ESP_ERR_INVALID_SIZE;
        } else {
            error = event ? ESP_ERR_INVALID_RESPONSE : ESP_ERR_TIMEOUT;
        }
        cJSON_Delete(event);
    }
    esp_err_t cleanup = power_down();
    return error == ESP_OK ? cleanup : error;
}

static esp_err_t sscma_capture(camera_frame_t *out)
{
    int64_t t0 = esp_timer_get_time();
    esp_err_t err = power_up(s_cfg.resolution, true);
    if (err != ESP_OK) {
        return err;
    }
    /* SSCMA queues a separate JPEG event for each requested sample. Keep
     * the sensor active across these frames so auto-exposure can settle. */
    err = request("AT+SAMPLE=4\r\n", "SAMPLE", REPLY_MS);
    if (err == ESP_OK) {
        for (int i = 0; i < 4; ++i) {
            cJSON *event = wait_for(SSCMA_TYPE_EVENT, "SAMPLE", i == 0 ? SAMPLE_MS : 1500);
            if (!event) {
                if (!out->jpeg)
                    err = ESP_ERR_TIMEOUT;
                break;
            }
            camera_frame_t next = {0};
            esp_err_t sample = take_image(event, &next);
            cJSON_Delete(event);
            if (sample == ESP_OK) {
                free((void *)out->jpeg);
                *out = next;
                err = ESP_OK;
            } else if (!out->jpeg) {
                err = sample;
            }
        }
    }
    if (err == 0x7901 || err == 0x7902) {
        esp_err_t invoke = request("AT+INVOKE=1,0,0\r\n", "INVOKE", REPLY_MS);
        if (invoke == ESP_OK) {
            cJSON *event = wait_for(SSCMA_TYPE_EVENT, "INVOKE", SAMPLE_MS);
            if (event)
                err = take_image(event, out);
            cJSON_Delete(event);
        }
    }
    esp_err_t cleanup = power_down();
    if (err == ESP_OK && cleanup != ESP_OK) {
        free((void *)out->jpeg);
        memset(out, 0, sizeof(*out));
        err = cleanup;
    }
    if (err == ESP_OK) {
        ESP_LOGI(TAG, "%dx%d JPEG, %u bytes in %lld ms", out->width, out->height, (unsigned)out->len,
                 (esp_timer_get_time() - t0) / 1000);
    } else {
        ESP_LOGW(TAG, "capture failed: %s", esp_err_to_name(err));
    }
    return err;
}

static void sscma_release(camera_frame_t *frame)
{
    free((void *)frame->jpeg);
}

/* ---- Stream ---- */

#define STREAM_STACK 8192
#define STREAM_FRAME_MS 1000     /* looks for a stop this often when no frame comes */
#define STREAM_STOP_MS 5000

static camera_frame_cb_t s_on_frame;
static void *s_frame_ctx;
static atomic_bool s_stop;
static SemaphoreHandle_t s_stopped;

/* The lens profile requests one image at a time. Some Himax firmware
 * acknowledges continuous sampling but never sends a SAMPLE event. */
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
static atomic_int lens_sample_result;

int camera_sscma_lens_sample_result(void)
{
    return atomic_load(&lens_sample_result);
}

static esp_err_t sample_for_lens(const char *at, const char *name, camera_frame_t *frame)
{
    esp_err_t result = request(at, name, REPLY_MS);
    if (result != ESP_OK)
        return result;
    cJSON *event = wait_for(SSCMA_TYPE_EVENT, name, SAMPLE_MS);
    result = event ? take_image(event, frame) : ESP_ERR_TIMEOUT;
    cJSON_Delete(event);
    return result;
}
#endif

/* Deliver each sample to the caller while keeping the sensor powered. */
static void stream_task(void *arg)
{
    (void)arg;
    while (!atomic_load(&s_stop)) {
        camera_frame_t frame = {0};
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
        esp_err_t result = sample_for_lens("AT+SAMPLE=1\r\n", "SAMPLE", &frame);
        if (result != ESP_OK && !atomic_load(&s_stop))
            result = sample_for_lens("AT+INVOKE=1,0,0\r\n", "INVOKE", &frame);
        atomic_store(&lens_sample_result, result);
        if (result != ESP_OK)
            continue;
#else
        cJSON *event = wait_for(SSCMA_TYPE_EVENT, "SAMPLE", STREAM_FRAME_MS);
        esp_err_t result = event ? take_image(event, &frame) : ESP_ERR_TIMEOUT;
        cJSON_Delete(event);
        if (result != ESP_OK)
            continue;
#endif
        s_on_frame(&frame, s_frame_ctx);
        free((void *)frame.jpeg);
    }
    if (request("AT+BREAK\r\n", "BREAK", REPLY_MS) != ESP_OK) {
        ESP_LOGW(TAG, "stream break failed; powering down");
    }
    power_down();
    s_on_frame = NULL;
    s_frame_ctx = NULL;
    ESP_LOGI(TAG, "stream stopped");
    xSemaphoreGive(s_stopped);
    vTaskDeleteWithCaps(NULL);
}

static esp_err_t sscma_stream_start(camera_frame_cb_t on_frame, void *ctx)
{
    ESP_RETURN_ON_FALSE(on_frame != NULL, ESP_ERR_INVALID_ARG, TAG, "frame callback");
    ESP_RETURN_ON_FALSE(!s_faulted, ESP_ERR_INVALID_STATE, TAG, "reset after incomplete cleanup");
    if (!s_stopped) {
        s_stopped = xSemaphoreCreateBinary();
        ESP_RETURN_ON_FALSE(s_stopped, ESP_ERR_NO_MEM, TAG, "stream semaphore");
    }
    ESP_RETURN_ON_ERROR(power_up(s_cfg.stream_resolution, true), TAG, "stream power up");
#ifdef CONFIG_BODY_WATCHER_LENS_ENABLE
    esp_err_t err = ESP_OK;
#else
    esp_err_t err = request("AT+SAMPLE=-1\r\n", "SAMPLE", REPLY_MS);
#endif
    if (err == ESP_OK) {
        s_on_frame = on_frame;
        s_frame_ctx = ctx;
        atomic_store(&s_stop, false);
        /* Its stack can be in PSRAM: the SPI buffers it hands the bus are internal. */
        if (xTaskCreateWithCaps(stream_task, "camera_stream", STREAM_STACK, NULL, 4, NULL,
                                MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT) != pdPASS) {
            err = ESP_ERR_NO_MEM;
        }
    }
    if (err != ESP_OK) {
        power_down();
        s_on_frame = NULL;
        s_frame_ctx = NULL;
    }
    return err;
}

static void sscma_stream_stop(void)
{
    atomic_store(&s_stop, true);
    /* Waits for the task however long it takes: until it powers down, it still
     * owns the chip and the SPI buffers. Callback duration and native SPI waits
     * are not bounded here; the warning interval is not a cancellation deadline. */
    if (xSemaphoreTake(s_stopped, pdMS_TO_TICKS(STREAM_STOP_MS)) != pdTRUE) {
        ESP_LOGW(TAG, "stream slow to stop, still waiting");
        xSemaphoreTake(s_stopped, portMAX_DELAY);
    }
}

static const int RES_W[] = { 240, 416, 480, 640 };
static const int RES_H[] = { 240, 416, 480, 480 };
static camera_driver_t s_driver;

static int clamp_resolution(int r)
{
    return r >= 0 && r <= 3 ? r : 3;
}

const camera_driver_t *camera_sscma(const camera_sscma_config_t *config)
{
    if (s_configured || !config || !config->power || !config->has_data) return NULL;
    s_cfg = *config;
    s_cfg.resolution = clamp_resolution(s_cfg.resolution);
    s_cfg.stream_resolution = clamp_resolution(s_cfg.stream_resolution);
    s_driver = (camera_driver_t){
        .name = s_cfg.name,
        .max_width = RES_W[s_cfg.resolution],
        .max_height = RES_H[s_cfg.resolution],
        .init = sscma_init,
        .capture = sscma_capture,
        .release = sscma_release,
        .stream_start = sscma_stream_start,
        .stream_stop = sscma_stream_stop,
    };
    s_configured = true;
    return &s_driver;
}
