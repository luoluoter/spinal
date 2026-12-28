#include "nerve.h"

#include <stdatomic.h>
#include <string.h>

#include "esp_log.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "nvs.h"
#include "wifi.h"

#define TRIAL_SECONDS 50
#define LOCAL_TRIAL (1ULL << 40)

static atomic_uint trial_token;
static atomic_bool trial_staged;
static bool local_trial;
static uint8_t trial_mode;

static const char *mode_name(uint8_t mode) {
    if (mode == 0)
        return "serial";
    if (mode == 1)
        return "wifi";
    if (mode == 3)
        return "ble";
    return NULL;
}

static void trial_expired(void *arg) {
    (void)arg;
    if (atomic_exchange(&trial_token, 0)) {
        ESP_LOGW("body", "link trial expired; reverting");
        esp_restart();
    }
}

const char *nerve_trial_boot(const char *previous, bool maintenance) {
    nvs_handle_t nvs;
    if (nvs_open("body", NVS_READWRITE, &nvs) != ESP_OK)
        return previous;
    uint64_t proposal = 0;
    esp_err_t result = nvs_get_u64(nvs, "trial_nerve", &proposal);
    if (result == ESP_OK) {
        result = nvs_erase_key(nvs, "trial_nerve");
        if (result == ESP_OK)
            result = nvs_commit(nvs);
    }
    nvs_close(nvs);
    const char *candidate = mode_name((uint8_t)proposal);
    uint32_t token = (uint32_t)(proposal >> 8);
    if (maintenance || result != ESP_OK || !candidate || !token)
        return previous;

    esp_timer_handle_t timer;
    const esp_timer_create_args_t args = {.callback = trial_expired, .name = "nerve_trial"};
    if (esp_timer_create(&args, &timer) != ESP_OK)
        return previous;
    local_trial = (proposal & LOCAL_TRIAL) != 0;
    trial_mode = (uint8_t)proposal;
    atomic_store(&trial_token, token);
    if (esp_timer_start_once(timer, TRIAL_SECONDS * 1000000ULL) != ESP_OK) {
        atomic_store(&trial_token, 0);
        esp_timer_delete(timer);
        return previous;
    }
    return candidate;
}

static bool action(uint8_t operation, uint8_t mode, uint32_t token, const char *current, bool local) {
    const char *target = mode_name(mode);
    if (!target || !token)
        return false;
    bool selected = strcmp(current, target) == 0;
    if (operation == 3)
        return selected && !atomic_load(&trial_token);
    if (operation == 1 && (selected || atomic_load(&trial_token) ||
                        (mode == 1 && !wifi_has_creds())))
        return false;
    if (operation == 2 && (!selected || atomic_load(&trial_token) != token || local != local_trial))
        return false;
    if (operation != 1 && operation != 2)
        return false;

    bool empty = false;
    if (operation == 1 && !atomic_compare_exchange_strong(&trial_staged, &empty, true))
        return false;
    nvs_handle_t nvs;
    if (nvs_open("body", NVS_READWRITE, &nvs) != ESP_OK) {
        if (operation == 1)
            atomic_store(&trial_staged, false);
        return false;
    }
    esp_err_t result;
    if (operation == 1) {
        result = nvs_set_u64(nvs, "trial_nerve", ((uint64_t)token << 8) | mode |
                             (local ? LOCAL_TRIAL : 0));
    } else {
        // Claim the token before touching flash so the timer cannot interrupt a commit.
        if (!atomic_compare_exchange_strong(&trial_token, &token, 0)) {
            nvs_close(nvs);
            return false;
        }
        result = nvs_set_str(nvs, "active_nerve", target);
    }
    if (result == ESP_OK)
        result = nvs_commit(nvs);
    nvs_close(nvs);
    if (operation == 2 && result != ESP_OK)
        esp_restart();
    if (operation == 1 && result != ESP_OK)
        atomic_store(&trial_staged, false);
    return result == ESP_OK;
}

bool nerve_action(uint8_t operation, uint8_t mode, uint32_t token, const char *current) {
    return action(operation, mode, token, current, false);
}

bool nerve_local_stage(uint8_t mode, const char *current) {
    uint32_t token = esp_random();
    return action(1, mode, token ? token : 1, current, true);
}

bool nerve_local_pending(void) {
    return local_trial && atomic_load(&trial_token);
}

bool nerve_local_confirm(const char *current) {
    return nerve_local_pending() && action(2, trial_mode, atomic_load(&trial_token), current, true);
}
