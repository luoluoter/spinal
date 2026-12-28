#include "vision.h"

#include <stdatomic.h>
#include <string.h>

#include "bsp_camera.h"
#include "camera.h"
#include "camera_sscma.h"
#include "freertos/FreeRTOS.h"
#include "cJSON.h"
#include "freertos/task.h"

enum { IDLE, CAPTURING, READY };
static atomic_int state;
static TaskHandle_t worker;
static camera_frame_t frame;
static esp_err_t result;
static uint16_t sequence;
static size_t offset;
static bool header_sent;
static uint8_t operation;
static uint8_t model_action;
static uint8_t model_slot;
static atomic_bool maintenance;
static TickType_t maintenance_deadline;
static bool silent;
static char inference_json[768];
static bool proactive;
static bool last_detection;
static uint16_t interval_seconds;
static uint8_t watch_mode;
static TickType_t next_sample;
static TickType_t next_follow, gaze_at;
static bool follow_enabled, follow_sample;
static int follow_gaze;

void watcher_vision_follow(bool enabled)
{
    follow_enabled = enabled && worker;
    follow_gaze = 0;
    next_follow = xTaskGetTickCount();
}

bool watcher_vision_following(void)
{
    return follow_enabled;
}

int watcher_vision_gaze(void)
{
    return follow_enabled && xTaskGetTickCount() - gaze_at < pdMS_TO_TICKS(9000) ? follow_gaze : 0;
}

static int person_gaze(void)
{
    cJSON *data = cJSON_Parse(inference_json);
    const cJSON *box;
    int score = 0, gaze = 0;
    cJSON_ArrayForEach(box, cJSON_GetObjectItem(data, "boxes")) {
        // SSCMA detection tuples are center x/y, width/height, score, class.
        const cJSON *x = cJSON_GetArrayItem(box, 0);
        const cJSON *confidence = cJSON_GetArrayItem(box, 4);
        const cJSON *category = cJSON_GetArrayItem(box, 5);
        if (!cJSON_IsNumber(x) || !cJSON_IsNumber(confidence) || !cJSON_IsNumber(category) ||
            category->valueint != 0 || confidence->valueint < 55 || confidence->valueint <= score)
            continue;
        score = confidence->valueint;
        gaze = x->valueint < 155 ? -5 : x->valueint > 260 ? 5 : 0;
    }
    cJSON_Delete(data);
    return gaze;
}

static void capture(void *arg)
{
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        if (operation == 0x3c) {
            if (model_action == 2) {
                result = camera_sscma_begin_update();
                if (result == ESP_OK) {
                    maintenance_deadline = xTaskGetTickCount() + pdMS_TO_TICKS(240000);
                } else {
                    atomic_store(&maintenance, false);
                }
                strcpy(inference_json, "{\"maintenance\":true}");
            } else if (model_action == 3) {
                result = atomic_load(&maintenance) ? camera_sscma_end_update() : ESP_OK;
                atomic_store(&maintenance, false);
                strcpy(inference_json, "{\"maintenance\":false}");
            } else {
                result = camera_sscma_models(model_action ? model_slot : -1,
                                             inference_json, sizeof inference_json);
            }
        } else {
            result = operation == 0x3a ? camera_sscma_infer(inference_json, sizeof inference_json)
                                       : camera_capture(&frame);
        }
        atomic_store(&state, READY);
    }
}

bool watcher_vision_init(void)
{
    return bsp_camera_init() == ESP_OK &&
           xTaskCreate(capture, "watcher_camera", 6144, NULL, 4, &worker) == pdPASS;
}

bool watcher_vision_request(uint16_t request_sequence, uint8_t command, uint8_t action, uint8_t model)
{
    if (!worker || atomic_load(&state) != IDLE ||
        (atomic_load(&maintenance) && !(command == 0x3c && action == 3)))
        return false;
    if (command == 0x3c && action == 2)
        atomic_store(&maintenance, true);
    proactive = false;
    sequence = request_sequence;
    operation = command;
    model_action = action;
    model_slot = model;
    atomic_store(&state, CAPTURING);
    xTaskNotifyGive(worker);
    return true;
}

void watcher_vision_watch(uint16_t interval, uint8_t mode)
{
    if (interval && (interval < 10 || interval > 3600 || mode > 1))
        return;
    interval_seconds = interval;
    watch_mode = mode;
    last_detection = false;
    next_sample = xTaskGetTickCount();
}

bool watcher_vision_maintenance(void)
{
    return atomic_load(&maintenance);
}

int watcher_vision_pump(const body_session_cfg_t *session)
{
    TickType_t now = xTaskGetTickCount();
    if (atomic_load(&maintenance) && atomic_load(&state) == IDLE &&
        (int32_t)(now - maintenance_deadline) >= 0) {
        silent = true;
        watcher_vision_request(0, 0x3c, 3, 0);
    }
    if (worker && !atomic_load(&maintenance) && interval_seconds && atomic_load(&state) == IDLE &&
        (int32_t)(now - next_sample) >= 0) {
        next_sample = now + pdMS_TO_TICKS(interval_seconds * 1000UL);
        proactive = true;
        operation = 0x3a;
        atomic_store(&state, CAPTURING);
        xTaskNotifyGive(worker);
    }
    if (follow_enabled && !atomic_load(&maintenance) && atomic_load(&state) == IDLE &&
        (int32_t)(now - next_follow) >= 0 && watcher_vision_request(0, 0x3a, 0, 0)) {
        follow_sample = true;
        next_follow = now + pdMS_TO_TICKS(4000);
    }
    if (atomic_load(&state) != READY)
        return 0;
    if (follow_sample) {
        follow_sample = false;
        follow_gaze = follow_enabled && result == ESP_OK ? person_gaze() : 0;
        gaze_at = now;
        atomic_store(&state, IDLE);
        return 0;
    }
    if (silent) {
        silent = false;
        atomic_store(&state, IDLE);
        return 0;
    }
    if (operation == 0x3a && proactive) {
        int status = 0;
        if (interval_seconds && result == ESP_OK) {
            cJSON *data = cJSON_Parse(inference_json);
            bool detected = cJSON_GetArraySize(cJSON_GetObjectItem(data, "boxes")) > 0 ||
                            cJSON_GetArraySize(cJSON_GetObjectItem(data, "classes")) > 0 ||
                            cJSON_GetArraySize(cJSON_GetObjectItem(data, "points")) > 0;
            cJSON_Delete(data);
            if (watch_mode == 1 || (detected && !last_detection)) {
                uint8_t packet[2 + sizeof inference_json] = {0x3b, watch_mode};
                size_t length = strlen(inference_json);
                memcpy(packet + 2, inference_json, length);
                status = body_session_send(session, BODY_FTYPE_EVENT, packet, length + 2);
            }
            last_detection = detected;
        }
        atomic_store(&state, IDLE);
        return status;
    }
    if (operation == 0x3a || operation == 0x3c) {
        uint8_t packet[5 + sizeof inference_json] = {
            operation, sequence, sequence >> 8, result, result >> 8,
        };
        size_t count = result == ESP_OK ? strlen(inference_json) : 0;
        memcpy(packet + 5, inference_json, count);
        int status = body_session_send(session, BODY_FTYPE_EVENT, packet, count + 5);
        atomic_store(&state, IDLE);
        return status;
    }
    uint32_t size = result == ESP_OK ? frame.len : 0;
    if (!header_sent) {
        uint8_t header[] = {0x37, sequence, sequence >> 8, size, size >> 8,
                            size >> 16, size >> 24, result, result >> 8};
        if (body_session_send(session, BODY_FTYPE_EVENT, header, sizeof header))
            return -1;
        header_sent = true;
    }
    if (offset < size) {
        uint8_t packet[897] = {0x38};
        size_t count = size - offset;
        if (count > sizeof packet - 1)
            count = sizeof packet - 1;
        memcpy(packet + 1, frame.jpeg + offset, count);
        if (body_session_send(session, BODY_FTYPE_EVENT, packet, count + 1))
            return -1;
        offset += count;
        return 0;
    }
    if (result == ESP_OK)
        camera_release(&frame);
    offset = 0;
    header_sent = false;
    atomic_store(&state, IDLE);
    return 0;
}
