#include "watcher_lens.h"
#include "peripherals.h"
#include "watcher_display.h"

#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include "bsp_camera.h"
#include "camera.h"
#include "camera_sscma.h"
#include "camera_jpeg.h"
#include "camera_preview.h"
#include "camera_preview_wire.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"

static atomic_bool take_next;
static atomic_uint scan_started, frames, camera_frames, dimensions;
static atomic_bool initialized, stream_on, scanning, configured;
static SemaphoreHandle_t scan_lock;
static uint8_t *scan_jpeg;
static size_t scan_size;
static atomic_uchar requested_light, actual_light;

void watcher_lens_request_light(uint8_t level) {
    atomic_store(&requested_light, level);
}

uint8_t watcher_lens_light_state(void) {
    return atomic_load(&actual_light);
}

void watcher_lens_wheel(int delta) {
    bool ignored;
    uint8_t current = atomic_load(&requested_light);
    if (!current && !camera_preview_resolution(&ignored))
        return;
    int steps = delta < -20 ? -20 : delta > 20 ? 20 : delta;
    int next = current + 5 * steps;
    watcher_lens_request_light(next < 0 ? 0 : next > 100 ? 100 : next);
    watcher_lens_pump();
}

void watcher_lens_pump(void) {
    uint8_t level = atomic_load(&requested_light);
    static uint8_t attempted;
    if (level == attempted)
        return;
    attempted = level;
    bool ok = watcher_display_lamp(level != 0);
    if (ok || !level)
        ok = bsp_display_set_brightness(level ? level : watcher_display_brightness()) == ESP_OK && ok;
    atomic_store(&actual_light, ok ? level : BODY_PREVIEW_LIGHT_UNAVAILABLE);
}

static bool scan_active(void) {
    return camera_preview_scan_enabled() &&
           xTaskGetTickCount() - atomic_load(&scan_started) < pdMS_TO_TICKS(120000);
}

void watcher_lens_status(uint8_t out[21]) {
    bool ignored;
    out[0] = atomic_load(&initialized);
    out[1] = atomic_load(&stream_on);
    out[2] = atomic_load(&scanning);
    out[3] = camera_preview_resolution(&ignored);
    uint32_t count = atomic_load(&frames);
    for (unsigned i = 0; i < 4; ++i)
        out[4 + i] = count >> (8 * i);
    out[8] = atomic_load(&configured);
    const uint32_t extra[] = {atomic_load(&camera_frames), atomic_load(&dimensions),
                              camera_sscma_lens_sample_result()};
    for (unsigned value = 0; value < 3; ++value)
        for (unsigned byte = 0; byte < 4; ++byte)
            out[9 + value * 4 + byte] = extra[value] >> (byte * 8);
}

void watcher_lens_activity(void) {
    atomic_store(&scan_started, xTaskGetTickCount());
}

static void lens_frame(const camera_frame_t *frame, void *unused) {
    (void)unused;
    atomic_fetch_add(&camera_frames, 1);
    size_t size = frame->len;
    while (size > 4 && (frame->jpeg[size - 1] == 0 || frame->jpeg[size - 1] == 0xff))
        --size;
    unsigned width = 0, height = 0;
    bool valid = body_camera_jpeg_size(frame->jpeg, size, &width, &height);
    atomic_store(&dimensions, (width << 16) | height);
    if (!valid ||
        width != BODY_PREVIEW_WATCHER_SIZE || height != BODY_PREVIEW_WATCHER_SIZE)
        return;
    atomic_fetch_add(&frames, 1);
    if (atomic_load(&scanning)) {
        if (size <= BODY_PREVIEW_MAX_JPEG && xSemaphoreTake(scan_lock, 0) == pdTRUE) {
            memcpy(scan_jpeg, frame->jpeg, size);
            scan_size = size;
            xSemaphoreGive(scan_lock);
        }
        return;
    }
    if (atomic_exchange(&take_next, false))
        camera_preview_publish_still(frame->jpeg, size);
    camera_preview_publish(frame->jpeg, size);
}

static void lens_task(void *unused) {
    (void)unused;
    bool streaming = false;
    TickType_t pairing_at = 0;
    camera_preview_init();
    watcher_lens_activity();
    for (;;) {
        camera_preview_recover_binding();
        bool ignored;
        bool connected = camera_preview_resolution(&ignored);
        bool scan = scan_active();
        atomic_store(&scanning, scan);
        atomic_store(&configured, camera_preview_configured());
        if (xSemaphoreTake(scan_lock, 0) == pdTRUE) {
            // Wi-Fi setup runs on the lens task's internal stack, outside
            // the Himax callback and its PSRAM-backed stack.
            if (scan && scan_size)
                camera_preview_scan(scan_jpeg, scan_size, BODY_PREVIEW_WATCHER_SIZE,
                                    BODY_PREVIEW_WATCHER_SIZE);
            scan_size = 0;
            xSemaphoreGive(scan_lock);
        }
        if (scan && camera_preview_configured())
            pairing_at = xTaskGetTickCount();
        bool pairing = pairing_at && xTaskGetTickCount() - pairing_at < pdMS_TO_TICKS(15000);
        if (connected)
            pairing_at = 0;
        // Keep the sensor warm while moving from the optical scan to TCP.
        bool wanted = !camera_preview_is_standby() && (connected || scan || pairing);
        if (wanted && !streaming) {
            esp_err_t result = camera_stream_start(lens_frame, NULL);
            streaming = result == ESP_OK;
            atomic_store(&stream_on, streaming);
            if (!streaming) {
                ESP_LOGW("watcher_lens", "Stream startup: %s", esp_err_to_name(result));
                vTaskDelay(pdMS_TO_TICKS(1000));
            }
        } else if (!wanted && streaming) {
            camera_stream_stop();
            streaming = false;
            atomic_store(&stream_on, false);
            if (atomic_exchange(&take_next, false))
                camera_preview_publish_still(NULL, 0);
            if (camera_preview_scan_enabled())
                camera_preview_cancel_pairing();
        }
        if (connected && camera_preview_take_shutter(&ignored)) {
            if (streaming)
                atomic_store(&take_next, true);
            else
                camera_preview_publish_still(NULL, 0);
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    }
}

bool watcher_lens_start(void) {
    scan_lock = xSemaphoreCreateMutex();
    scan_jpeg = heap_caps_malloc(BODY_PREVIEW_MAX_JPEG, MALLOC_CAP_SPIRAM);
    bool ok = scan_lock && scan_jpeg && bsp_camera_init() == ESP_OK &&
              xTaskCreate(lens_task, "watcher_lens", 6144, NULL, 4, NULL) == pdPASS;
    if (!ok) {
        free(scan_jpeg);
        if (scan_lock)
            vSemaphoreDelete(scan_lock);
    }
    atomic_store(&initialized, ok);
    return ok;
}
