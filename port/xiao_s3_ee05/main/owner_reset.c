#include "ee05_apps.h"
#include "esp_partition.h"
#include "nvs.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

/* Reset is resumed before any network, ELF or content service starts. */
bool ee05_reset_schedule(void) {
    nvs_handle_t nvs;
    if (nvs_open("ee05_reset", NVS_READWRITE, &nvs) != ESP_OK)
        return false;
    bool ok = nvs_set_u8(nvs, "pending", 1) == ESP_OK && nvs_commit(nvs) == ESP_OK;
    nvs_close(nvs);
    return ok;
}

static bool completed;
bool ee05_reset_completed(void) { return completed; }

static esp_err_t clear_namespace(const char *name) {
    nvs_handle_t nvs;
    esp_err_t e = nvs_open(name, NVS_READWRITE, &nvs);
    if (e != ESP_OK)
        return e;
    e = nvs_erase_all(nvs);
    if (e == ESP_OK)
        e = nvs_commit(nvs);
    nvs_close(nvs);
    return e;
}

esp_err_t ee05_reset_resume(void) {
    nvs_handle_t marker;
    esp_err_t e = nvs_open("ee05_reset", NVS_READONLY, &marker);
    if (e == ESP_ERR_NVS_NOT_FOUND)
        return ESP_OK;
    if (e != ESP_OK)
        return e;
    uint8_t pending = 0;
    e = nvs_get_u8(marker, "pending", &pending);
    nvs_close(marker);
    if (e == ESP_ERR_NVS_NOT_FOUND)
        return ESP_OK;
    if (e != ESP_OK || pending != 1)
        return ESP_FAIL;
    const esp_partition_t *p = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
        ESP_PARTITION_SUBTYPE_DATA_SPIFFS, "storage");
    if (!p || p->address != 0x940000 || p->size != 0x690000)
        return ESP_FAIL;
    for (size_t off = 0; off < p->size; off += 65536) {
        e = esp_partition_erase_range(p, off, 65536);
        if (e != ESP_OK)
            return e;
        vTaskDelay(1);
    }
    if ((e = clear_namespace("body_apps")) != ESP_OK ||
        (e = clear_namespace("body")) != ESP_OK ||
        (e = clear_namespace("nimble_bond")) != ESP_OK)
        return e;
    e = clear_namespace("ee05_reset");
    completed = e == ESP_OK;
    return e;
}
