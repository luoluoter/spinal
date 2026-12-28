#include "phone_setup.h"

#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

#include "ee05_menu.h"
#include "esp_mac.h"
#include "esp_random.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "lwip/inet.h"
#include "wifi.h"

#define SETUP_REPLY 0x2D
#define SETUP_SECONDS 180

extern void ee05_app_render_menu(const ee05_menu_view_t *view, bool whole_menu);

static uint8_t setup_mode;
static uint32_t passkey;
static char hotspot_name[24], hotspot_key[16];
static TickType_t deadline;
static atomic_bool completed;

bool phone_setup_schedule(bool hotspot)
{
    nvs_handle_t store;
    if (nvs_open("body", NVS_READWRITE, &store) != ESP_OK)
        return false;
    bool saved = nvs_set_u8(store, "phone_setup", hotspot ? 2 : 1) == ESP_OK &&
                 nvs_commit(store) == ESP_OK;
    nvs_close(store);
    return saved;
}

uint8_t phone_setup_boot(bool maintenance)
{
    nvs_handle_t store;
    uint8_t mode = 0;
    if (nvs_open("body", NVS_READWRITE, &store) == ESP_OK) {
        if (nvs_get_u8(store, "phone_setup", &mode) == ESP_OK &&
            (nvs_erase_key(store, "phone_setup") != ESP_OK || nvs_commit(store) != ESP_OK))
            mode = 0;
        nvs_close(store);
    }
    return maintenance || mode > 2 ? 0 : mode;
}

bool phone_setup_active(void) { return setup_mode != 0; }
uint32_t phone_setup_passkey(void) { return passkey; }
const char *phone_setup_hotspot_name(void) { return hotspot_name; }
const char *phone_setup_hotspot_key(void) { return hotspot_key; }

static void setup_expiry(void *arg)
{
    (void)arg;
    for (;;) {
        if (atomic_load(&completed)) {
            vTaskDelay(pdMS_TO_TICKS(1800));
            esp_restart();
        }
        if (xTaskGetTickCount() - deadline >= pdMS_TO_TICKS(SETUP_SECONDS * 1000))
            esp_restart();
        vTaskDelay(pdMS_TO_TICKS(200));
    }
}

void phone_setup_start(uint8_t mode)
{
    uint8_t mac[6];
    esp_efuse_mac_get_default(mac);
    setup_mode = mode;
    passkey = esp_random() % 1000000;
    snprintf(hotspot_name, sizeof hotspot_name, "EE05-%02X%02X", mac[4], mac[5]);
    snprintf(hotspot_key, sizeof hotspot_key, "%010lu", (unsigned long)esp_random());
    char code[32];
    snprintf(code, sizeof code, "PAIR CODE %06lu", (unsigned long)passkey);
    ee05_menu_view_t view = {
        .title = "PHONE WI-FI SETUP",
        .subtitle = mode == 2 ? "DEVICE HOTSPOT" : "BLUETOOTH",
        .items = {hotspot_name, mode == 2 ? hotspot_key : code},
        .notice = "OPEN BODY APP TO CONTINUE",
        .hint = "SETUP CLOSES IN 3 MINUTES",
        .count = 2,
        .startup = -1,
    };
    ee05_app_render_menu(&view, true);
    deadline = xTaskGetTickCount();
    xTaskCreate(setup_expiry, "phone_setup", 3072, NULL, 3, NULL);
}

size_t phone_setup_command(const uint8_t *request, size_t length, uint8_t *reply)
{
    if (!phone_setup_active() || length < 2)
        return 0;
    uint8_t op = request[1];
    reply[0] = SETUP_REPLY;
    reply[1] = op;
    reply[2] = 0;
    if (op == 1 && length >= 4) {
        size_t ssid_len = request[2], pass_len = request[3];
        if (ssid_len && ssid_len <= 32 && pass_len <= 63 &&
            (!pass_len || pass_len >= 8) && length == 4 + ssid_len + pass_len &&
            !memchr(request + 4, 0, ssid_len + pass_len)) {
            char ssid[33] = {0}, pass[64] = {0};
            memcpy(ssid, request + 4, ssid_len);
            memcpy(pass, request + 4 + ssid_len, pass_len);
            reply[2] = wifi_phone_trial(ssid, pass) ? 1 : 0;
        }
    } else if (op == 2 && length == 2) {
        reply[2] = wifi_phone_status();
    } else if (op == 3 && length == 2 && wifi_phone_status() == 2) {
        reply[2] = 2;
        uint32_t ip = inet_addr(wifi_ip_str());
        memcpy(reply + 3, &ip, sizeof ip);
        esp_efuse_mac_get_default(reply + 7);
        atomic_store(&completed, true);
        return 13;
    }
    return 3;
}
