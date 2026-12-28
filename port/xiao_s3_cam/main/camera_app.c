#include "camera_app.h"

#include <stdlib.h>

#include "body_elf_slot.h"
#include "app_runtime.h"
#include "camera_app_abi.h"
#include "camera_preview.h"
#include "esp_elf.h"
#include "esp_random.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static esp_elf_t module;
static bool initialized;
static uint8_t active, transfer, installed;
static uint32_t sequence, boot_id, generation;
static bool standard_transfer;
static framesize_t original_size;
static int original_quality;
enum { PREVIEW_JPEG_QUALITY = 25 };
static bool scan_exposure;
static camera_status_t original_exposure;
static size_t scan_exposure_index;
static TickType_t scan_exposure_at;

static void end_scan_exposure(sensor_t *sensor) {
    if (!scan_exposure || !sensor)
        return;
    sensor->set_ae_level(sensor, original_exposure.ae_level);
    sensor->set_aec_value(sensor, original_exposure.aec_value);
    sensor->set_agc_gain(sensor, original_exposure.agc_gain);
    sensor->set_aec2(sensor, original_exposure.aec2);
    sensor->set_exposure_ctrl(sensor, original_exposure.aec);
    sensor->set_gain_ctrl(sensor, original_exposure.agc);
    scan_exposure = false;
}

static void step_scan_exposure(sensor_t *sensor) {
    /* The bright LCD may fill little of the frame. Metering the whole
     * scene can hide its QR modules, so also try short manual exposures. */
    static const unsigned integration_lines[] = {0, 64, 160, 320};
    unsigned lines = integration_lines[scan_exposure_index];
    if (lines) {
        sensor->set_aec2(sensor, 0);
        sensor->set_exposure_ctrl(sensor, 0);
        sensor->set_gain_ctrl(sensor, 0);
        sensor->set_aec_value(sensor, lines);
        sensor->set_agc_gain(sensor, 1);
    } else {
        sensor->set_ae_level(sensor, -2);
        sensor->set_exposure_ctrl(sensor, 1);
        sensor->set_gain_ctrl(sensor, 1);
    }
    scan_exposure_index = (scan_exposure_index + 1) %
                          (sizeof integration_lines / sizeof integration_lines[0]);
    scan_exposure_at = xTaskGetTickCount();
}

static bool supports(uint8_t app) {
    return app == CAMERA_PREVIEW_APP_ID || app == CAMERA_ECONOMY_APP_ID;
}

static bool validate(uint8_t app, uint8_t *image, size_t size) {
    (void)app;
    esp_elf_t candidate;
    if (esp_elf_init(&candidate))
        return false;
    uint32_t descriptor = 0;
    char *args[] = {(char *)&descriptor, NULL};
    bool valid = esp_elf_relocate(&candidate, image, size) == 0 &&
                 esp_elf_request(&candidate, 0, CAMERA_APP_DESCRIBE, args) == 0 &&
                 descriptor == CAMERA_APP_ABI;
    esp_elf_deinit(&candidate);
    return valid;
}

void camera_app_init(void) {
    boot_id = esp_random();
    static const body_elf_policy_t policy = {
        .supports = supports, .validate = validate, .separate_apps = true, .legacy_app = CAMERA_PREVIEW_APP_ID,
    };
    /* Preserve camera and OTA operation if NVS is unavailable. */
    initialized = nvs_flash_init() == ESP_OK;
    if (initialized) {
        body_elf_slot_init(&policy);
        body_elf_signed_owner_enable(boot_id, &generation);
        installed = (body_elf_slot_present(CAMERA_PREVIEW_APP_ID) ? 1 : 0) |
                    (body_elf_slot_present(CAMERA_ECONOMY_APP_ID) ? 2 : 0);
    }
}

static void app_stop(void *ctx, uint8_t id) {
    (void)ctx;
    if (id == CAMERA_PREVIEW_APP_ID)
        camera_preview_cancel_pairing();
    if (active) {
        esp_elf_deinit(&module);
        sensor_t *sensor = esp_camera_sensor_get();
        end_scan_exposure(sensor);
        if ((camera_preview_configured() || camera_preview_scan_enabled()) && sensor) {
            sensor->set_framesize(sensor, original_size);
            sensor->set_quality(sensor, original_quality);
        }
    }
}

static bool app_start(void *ctx, uint8_t id) {
    (void)ctx;
    uint8_t *image;
    size_t size;
    if (!body_elf_slot_read(id, &image, &size))
        return false;
    if (esp_elf_init(&module)) {
        free(image);
        return false;
    }
    int result = esp_elf_relocate(&module, image, size);
    free(image);
    uint32_t descriptor = 0;
    char *description[] = {(char *)&descriptor, NULL};
    char *args[] = {NULL};
    if (result || esp_elf_request(&module, 0, CAMERA_APP_DESCRIBE, description) ||
        descriptor != CAMERA_APP_ABI || esp_elf_request(&module, 0, CAMERA_APP_START, args)) {
        esp_elf_deinit(&module);
        return false;
    }
    sensor_t *sensor = esp_camera_sensor_get();
    if ((camera_preview_configured() || camera_preview_scan_enabled()) && sensor) {
        original_size = sensor->status.framesize;
        original_quality = sensor->status.quality;
        bool scanning = id == CAMERA_PREVIEW_APP_ID && camera_preview_scan_enabled();
        if (sensor->set_framesize(sensor, scanning ? FRAMESIZE_VGA : FRAMESIZE_QVGA) != 0) {
            esp_elf_deinit(&module);
            return false;
        }
        if (!scanning)
            sensor->set_quality(sensor, PREVIEW_JPEG_QUALITY);
        if (scanning) {
            original_exposure = sensor->status;
            scan_exposure = true;
            scan_exposure_index = 0;
            step_scan_exposure(sensor);
        }
    }
    sequence = 0;
    return true;
}

static bool app_available(void *ctx, uint8_t id) {
    (void)ctx;
    return supports(id) && (installed & (1 << (id - CAMERA_PREVIEW_APP_ID)));
}

static void app_publish(void *ctx, uint8_t id) {
    (void)ctx;
    if (active != id)
        generation++;
    active = id;
}

static bool switch_app(uint8_t id) {
    static const body_app_lifecycle_t lifecycle = {
        .available = app_available, .start = app_start, .stop = app_stop, .publish = app_publish,
    };
    return body_app_switch(&lifecycle, NULL, active, id) == BODY_APP_APPLIED;
}

void camera_app_boot(void) {
    if (camera_preview_direct())
        switch_app(CAMERA_PREVIEW_APP_ID);
}

void camera_app_abort_install(void) {
    if (transfer)
        body_elf_slot_install(BODY_APP_ABORT, transfer, NULL, 0);
    transfer = 0;
    standard_transfer = false;
}

static uint32_t read32(const uint8_t *p) {
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void write32(uint8_t *p, uint32_t value) {
    for (unsigned i = 0; i < 4; i++)
        p[i] = value >> (8 * i);
}

static void standard_command(const uint8_t *data, size_t size, camera_app_reply_t reply) {
    if (size < 15)
        return;
    unsigned op = data[1] & 0x3f;
    uint8_t id = data[14];
    const uint8_t *payload = data + 15;
    size_t length = size - 15;
    if (initialized && op == BODY_APP_TRUST_STATUS && !length) {
        uint8_t response[47] = {BODY_APP_COMMAND, data[1]};
        write32(response + 2, read32(data + 2));
        body_elf_slot_trust_status(response + 6);
        response[46] = body_elf_owned();
        reply(NULL, response, data[14] == 0xfe ? 47 : 46);
        return;
    }

    enum body_app_result result = BODY_APP_UNSUPPORTED;
    if (!initialized) {
        result = BODY_APP_UNSUPPORTED;
    } else if ((op == BODY_APP_LIST || op == BODY_APP_STATUS) && !length) {
        result = BODY_APP_APPLIED;
    } else if (read32(data + 6) != boot_id || read32(data + 10) != generation) {
        result = BODY_APP_STALE;
    } else if (op == BODY_APP_TRUST_UPDATE) {
        if (transfer) {
            result = BODY_APP_BUSY;
        } else if (!body_elf_slot_trust_update(boot_id, generation, payload, length)) {
            result = BODY_APP_DENIED;
        } else {
            if (active && !body_elf_slot_present(active))
                switch_app(0);
            installed = (body_elf_slot_present(CAMERA_PREVIEW_APP_ID) ? 1 : 0) |
                        (body_elf_slot_present(CAMERA_ECONOMY_APP_ID) ? 2 : 0);
            generation++;
            result = BODY_APP_APPLIED;
        }
    } else if (supports(id) && !length && (op == BODY_APP_ACTIVATE || op == BODY_APP_RELEASE)) {
        if (transfer)
            result = BODY_APP_BUSY;
        else if (op == BODY_APP_RELEASE && id != active)
            result = BODY_APP_STALE;
        else
            result = switch_app(op == BODY_APP_RELEASE ? 0 : id) ? BODY_APP_APPLIED : BODY_APP_FAILED;
    } else if (supports(id) && op >= BODY_APP_BEGIN && op <= BODY_APP_ABORT &&
               (op <= BODY_APP_APPEND || !length)) {
        if (op == BODY_APP_BEGIN && transfer) {
            result = BODY_APP_BUSY;
        } else if (op != BODY_APP_BEGIN && (!standard_transfer || transfer != id)) {
            result = BODY_APP_STALE;
        } else {
            result = body_elf_slot_command(op, id, payload, length, active);
            bool ok = result == BODY_APP_APPLIED;
            if (ok && op == BODY_APP_BEGIN) {
                transfer = id;
                standard_transfer = true;
            } else if (!ok || op == BODY_APP_COMMIT || op == BODY_APP_ABORT) {
                camera_app_abort_install();
            }
            if (ok && op == BODY_APP_COMMIT) {
                installed |= 1 << (id - CAMERA_PREVIEW_APP_ID);
                generation++;
            }
        }
    }
    uint8_t response[19] = {BODY_APP_COMMAND, data[1]};
    write32(response + 2, read32(data + 2));
    response[6] = result;
    write32(response + 7, boot_id);
    write32(response + 11, generation);
    response[15] = active;
    response[16] = 1 | (installed << 3);
    response[17] = __builtin_popcount(installed);
    response[18] = 7;
    reply(NULL, response, sizeof response);
}

void camera_app_command(const uint8_t *data, size_t size, camera_app_reply_t reply) {
    if (size < 2 || data[0] != BODY_APP_COMMAND)
        return;
    if ((data[1] & 0xc0) == 0x40) {
        standard_command(data, size, reply);
        return;
    }
    bool extended = (data[1] & 0x80) != 0;
    size_t offset = extended ? 3 : 2;
    if (size < offset)
        return;
    uint8_t id = extended ? data[2] : CAMERA_PREVIEW_APP_ID;
    unsigned op = data[1] & 0x7f;
    bool ok = false;
    if (initialized && supports(id)) {
        if (op == BODY_APP_STATUS && size == offset)
            ok = true;
        else if (op == BODY_APP_ACTIVATE && size == offset && !transfer)
            ok = switch_app(id);
        else if (op == BODY_APP_RELEASE && size == offset && !transfer && (!extended || active == id))
            ok = switch_app(0);
        else if (op >= BODY_APP_BEGIN && op <= BODY_APP_ABORT &&
                 (op <= BODY_APP_APPEND || size == offset) &&
                 ((op == BODY_APP_BEGIN && !transfer && id != active) ||
                  (op != BODY_APP_BEGIN && !standard_transfer && transfer == id))) {
            ok = body_elf_slot_install(op, id, data + offset, size - offset);
            if (ok && op == BODY_APP_BEGIN)
                transfer = id;
            if (!ok || op == BODY_APP_COMMIT || op == BODY_APP_ABORT)
                camera_app_abort_install();
            if (ok && op == BODY_APP_COMMIT) {
                installed |= 1 << (id - CAMERA_PREVIEW_APP_ID);
                generation++;
            }
        }
    }
    uint32_t release = initialized && supports(id) ? body_elf_slot_app_release(id) : 0;
    uint8_t response[] = {BODY_APP_COMMAND, data[1], ok ? 0 : 1, release ? id : 0, active,
                          release, release >> 8, release >> 16, release >> 24, installed};
    reply(NULL, response, sizeof response - !extended);
}

bool camera_app_frame(const camera_fb_t *frame) {
    if (!active)
        return true;
    if (active == CAMERA_PREVIEW_APP_ID && scan_exposure) {
        sensor_t *sensor = esp_camera_sensor_get();
        TickType_t elapsed = xTaskGetTickCount() - scan_exposure_at;
        if (elapsed >= pdMS_TO_TICKS(140))
            camera_preview_scan(frame->buf, frame->len, frame->width, frame->height);
        if (camera_preview_configured()) {
            end_scan_exposure(sensor);
            sensor->set_framesize(sensor, FRAMESIZE_QVGA);
            sensor->set_quality(sensor, PREVIEW_JPEG_QUALITY);
        } else if (elapsed >= pdMS_TO_TICKS(850)) {
            step_scan_exposure(sensor);
        }
    }
    camera_app_frame_t view = {
        .jpeg = frame->buf, .length = frame->len, .sequence = sequence++,
        .width = frame->width, .height = frame->height, .deliver_usb = 1,
        .publish = camera_preview_configured() ? camera_preview_publish : NULL,
    };
    char *args[] = {(char *)&view, NULL};
    if (esp_elf_request(&module, 0, CAMERA_APP_FRAME, args)) {
        switch_app(0);
        return true;
    }
    return view.deliver_usb != 0;
}
