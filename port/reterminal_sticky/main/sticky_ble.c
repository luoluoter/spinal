#include "sticky_board.h"
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "host/ble_hs.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"

static SemaphoreHandle_t synced, finished;
static unsigned reports;

static void on_sync(void) { xSemaphoreGive(synced); }

static void host(void *ctx)
{
    (void)ctx;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

static int scan_event(struct ble_gap_event *event, void *ctx)
{
    (void)ctx;
    if (event->type == BLE_GAP_EVENT_DISC)
        ++reports;
    else if (event->type == BLE_GAP_EVENT_DISC_COMPLETE)
        xSemaphoreGive(finished);
    return 0;
}

unsigned sticky_ble_count(void)
{
    if (!synced) {
        synced = xSemaphoreCreateBinary();
        finished = xSemaphoreCreateBinary();
        if (!synced || !finished || nimble_port_init() != ESP_OK) {
            if (synced)
                vSemaphoreDelete(synced);
            if (finished)
                vSemaphoreDelete(finished);
            synced = NULL;
            return UINT32_MAX;
        }
        ble_hs_cfg.sync_cb = on_sync;
        nimble_port_freertos_init(host);
    }
    if (!ble_hs_synced() && xSemaphoreTake(synced, pdMS_TO_TICKS(3000)) != pdTRUE)
        return UINT32_MAX;
    uint8_t addr_type;
    if (ble_hs_id_infer_auto(0, &addr_type) != 0 || ble_gap_disc_active())
        return UINT32_MAX;
    struct ble_gap_disc_params params = {.passive = 1, .filter_duplicates = 1};
    xSemaphoreTake(finished, 0);
    reports = 0;
    if (ble_gap_disc(addr_type, 1000, &params, scan_event, NULL) != 0)
        return UINT32_MAX;
    if (xSemaphoreTake(finished, pdMS_TO_TICKS(2000)) != pdTRUE) {
        ble_gap_disc_cancel();
        return UINT32_MAX;
    }
    return reports;
}
