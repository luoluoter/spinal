#include "calendar_clock.h"

#include <inttypes.h>
#include <stdatomic.h>
#include <sys/time.h>
#include <time.h>

#include "esp_log.h"
#include "esp_netif_sntp.h"
#include "esp_timer.h"
#include "nvs.h"
#include "wifi.h"

extern const char *g_nerve;
static int64_t checkpoint;
static bool saved_network_sync;
static atomic_bool clock_synced;

static bool save_checkpoint(time_t now) {
    nvs_handle_t nvs;
    if (nvs_open("body", NVS_READWRITE, &nvs) != ESP_OK)
        return false;
    bool ok = nvs_set_i64(nvs, "calendar_epoch", now) == ESP_OK && nvs_commit(nvs) == ESP_OK;
    if (ok)
        checkpoint = now;
    nvs_close(nvs);
    return ok;
}

void calendar_clock_init(void) {
    nvs_handle_t nvs;
    if (nvs_open("body", NVS_READONLY, &nvs) == ESP_OK) {
        nvs_get_i64(nvs, "calendar_epoch", &checkpoint);
        nvs_close(nvs);
    }
    time_t lower = checkpoint > EE05_BUILD_EPOCH ? checkpoint : EE05_BUILD_EPOCH;
    if (time(NULL) < lower) {
        struct timeval seed = {.tv_sec = lower};
        settimeofday(&seed, NULL);
    }
}

void calendar_clock_sync(void) {
    bool temporary;
    bool synced = false;
    time_t estimate = time(NULL);
    int64_t started = esp_timer_get_time();
    if (wifi_clock_open(g_nerve, &temporary)) {
        esp_sntp_config_t config = ESP_NETIF_SNTP_DEFAULT_CONFIG("pool.ntp.org");
        if (esp_netif_sntp_init(&config) == ESP_OK) {
            synced = esp_netif_sntp_sync_wait(pdMS_TO_TICKS(12000)) == ESP_OK;
            esp_netif_sntp_deinit();
        }
    }
    wifi_clock_close(temporary);
    time_t now = time(NULL);
    if (now < 1577836800LL || now >= 4102444800LL) {
        struct timeval fallback = {.tv_sec = estimate + (esp_timer_get_time() - started) / 1000000};
        settimeofday(&fallback, NULL);
        now = fallback.tv_sec;
        synced = false;
    }
    if (synced)
        atomic_store(&clock_synced, true);
    // Checkpoint on the first check and across day boundaries. Network corrections may go backward.
    const int offset = EE05_CALENDAR_TZ_MINUTES * 60;
    if (!checkpoint || (synced && !saved_network_sync) ||
        (checkpoint + offset) / 86400 != (now + offset) / 86400) {
        if (save_checkpoint(now) && synced)
            saved_network_sync = true;
    }
    ESP_LOGI("calendar_clock", "%s; epoch=%" PRId64, synced ? "SNTP synchronized" : "local estimate",
             (int64_t)now);
}

bool calendar_clock_synced(void) { return atomic_load(&clock_synced); }

uint32_t calendar_clock_seconds_until_midnight(void) {
    time_t local = time(NULL) + EE05_CALENDAR_TZ_MINUTES * 60;
    return 86400 - local % 86400;
}

void calendar_clock_date(uint16_t *year, uint8_t *month, uint8_t *day) {
    time_t local = time(NULL) + EE05_CALENDAR_TZ_MINUTES * 60;
    struct tm date;
    gmtime_r(&local, &date);
    *year = date.tm_year + 1900;
    *month = date.tm_mon + 1;
    *day = date.tm_mday;
}
