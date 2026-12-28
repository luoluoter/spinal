#include "network.h"

#include <stdatomic.h>
#include <netinet/tcp.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#include "esp_event.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "lwip/inet.h"
#include "nvs.h"
#include "nvs_flash.h"

#define PORT 7788
#define AUTH_SIZE 32

typedef struct {
    uint8_t ip[4];
    char token[AUTH_SIZE];
    uint8_t ssid[33];
    uint8_t password[65];
} network_config_t;

static QueueHandle_t connections;
static QueueHandle_t configs;
static atomic_bool online;
static atomic_bool associated;
static atomic_bool join_requested;
static atomic_bool configured;
static atomic_bool owned;
static atomic_bool reconnect;
static atomic_int phase;
static atomic_int status_error;

static void network_event(void *arg, esp_event_base_t base, int32_t event, void *data)
{
    if (base == IP_EVENT && event == IP_EVENT_STA_GOT_IP) {
        atomic_store(&phase, 4);
        atomic_store(&online, true);
    }
    if (base == WIFI_EVENT && event == WIFI_EVENT_STA_START)
        atomic_store(&join_requested, true);
    if (base == WIFI_EVENT && event == WIFI_EVENT_STA_CONNECTED) {
        atomic_store(&phase, 6);
        atomic_store(&associated, true);
    }
    if (base == WIFI_EVENT && event == WIFI_EVENT_STA_DISCONNECTED) {
        const wifi_event_sta_disconnected_t *details = data;
        atomic_store(&status_error, 0x8000 | details->reason);
        atomic_store(&online, false);
        atomic_store(&associated, false);
        atomic_store(&join_requested, true);
    }
}

static esp_err_t wifi_init(void)
{
    esp_err_t error = esp_netif_init();
    if (error != ESP_OK && error != ESP_ERR_INVALID_STATE)
        return error;
    error = esp_event_loop_create_default();
    if (error != ESP_OK && error != ESP_ERR_INVALID_STATE)
        return error;
    if (!esp_netif_create_default_wifi_sta())
        return ESP_FAIL;
    wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    config.nvs_enable = false;
    error = esp_wifi_init(&config);
    if (error != ESP_OK)
        return error;
    error = esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, network_event, NULL);
    if (error == ESP_OK)
        error = esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, network_event, NULL);
    if (error == ESP_OK)
        error = esp_wifi_set_mode(WIFI_MODE_STA);
    return error;
}

static int open_peer(const network_config_t *config)
{
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return -1;
    int no_delay = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &no_delay, sizeof no_delay);
    struct timeval timeout = {.tv_sec = 2};
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
    struct sockaddr_in target = {.sin_family = AF_INET, .sin_port = htons(PORT)};
    memcpy(&target.sin_addr, config->ip, 4);
    if (connect(fd, (struct sockaddr *)&target, sizeof target) == 0 &&
        send(fd, config->token, sizeof config->token, 0) == sizeof config->token)
        return fd;
    close(fd);
    return -1;
}

static void network_task(void *arg)
{
    network_config_t config = {0};
    nvs_handle_t nvs;
    bool have_config = false;
    if (nvs_open("body-watcher", NVS_READONLY, &nvs) == ESP_OK) {
        size_t size = sizeof config;
        have_config = nvs_get_blob(nvs, "network", &config, &size) == ESP_OK && size == sizeof config;
        nvs_close(nvs);
    }
    atomic_store(&phase, 1);
    if (!have_config)
        xQueueReceive(configs, &config, portMAX_DELAY);
    atomic_store(&configured, true);
    esp_err_t error = wifi_init();
    atomic_store(&status_error, error);
    if (error != ESP_OK)
        vTaskDelete(NULL);
    atomic_store(&phase, 2);
    for (;;) {
        wifi_config_t wifi = {0};
        memcpy(wifi.sta.ssid, config.ssid, sizeof wifi.sta.ssid);
        memcpy(wifi.sta.password, config.password, sizeof wifi.sta.password);
        wifi.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
        error = esp_wifi_set_config(WIFI_IF_STA, &wifi);
        if (error == ESP_OK)
            error = esp_wifi_start();
        atomic_store(&status_error, error);
        if (error == ESP_OK) {
            esp_wifi_set_ps(WIFI_PS_NONE);
            atomic_store(&phase, 3);
            atomic_store(&join_requested, true);
        }
        TickType_t last_join = xTaskGetTickCount() - pdMS_TO_TICKS(5000);
        for (;;) {
            if (xQueueReceive(configs, &config, 0) == pdTRUE) {
                esp_wifi_stop();
                atomic_store(&online, false);
                atomic_store(&associated, false);
                break;
            }
            if (atomic_exchange(&reconnect, false)) {
                esp_wifi_disconnect();
                atomic_store(&online, false);
                atomic_store(&associated, false);
                vTaskDelay(pdMS_TO_TICKS(3000));
                atomic_store(&join_requested, true);
            }
            TickType_t now = xTaskGetTickCount();
            if (!atomic_load(&associated) && atomic_load(&join_requested) &&
                now - last_join >= pdMS_TO_TICKS(5000)) {
                atomic_store(&join_requested, false);
                last_join = now;
                error = esp_wifi_connect();
                if (error != ESP_OK) {
                    atomic_store(&status_error, error);
                    atomic_store(&join_requested, true);
                }
            }
            if (atomic_load(&online) && !atomic_load(&owned)) {
                int fd = open_peer(&config);
                if (fd >= 0) {
                    atomic_store(&phase, 5);
                    atomic_store(&owned, true);
                    if (xQueueSend(connections, &fd, 0) != pdTRUE) {
                        close(fd);
                        atomic_store(&owned, false);
                    }
                }
            }
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
    }
}

bool watcher_network_start(void)
{
    if (nvs_flash_init() != ESP_OK)
        return false;
    configs = xQueueCreate(1, sizeof(network_config_t));
    connections = xQueueCreate(1, sizeof(int));
    return configs && connections &&
           xTaskCreate(network_task, "watcher_wifi", 4096, NULL, 4, NULL) == pdPASS;
}

bool watcher_network_pending(void)
{
    return connections && uxQueueMessagesWaiting(connections) != 0;
}

int watcher_network_take(void)
{
    int fd = -1;
    if (connections)
        xQueueReceive(connections, &fd, 0);
    return fd;
}

void watcher_network_closed(void)
{
    atomic_store(&owned, false);
}

bool watcher_network_configured(void)
{
    return atomic_load(&configured);
}

bool watcher_network_online(void)
{
    return atomic_load(&online);
}

void watcher_network_status(uint8_t out[6])
{
    int error = atomic_load(&status_error);
    out[0] = atomic_load(&configured);
    out[1] = atomic_load(&online);
    out[2] = atomic_load(&owned);
    out[3] = atomic_load(&phase);
    out[4] = error;
    out[5] = error >> 8;
}

esp_err_t watcher_network_configure(const uint8_t *data, size_t size)
{
    if (!configs || size < 38)
        return ESP_ERR_INVALID_SIZE;
    size_t ssid = data[36], password = data[37];
    if (!ssid || ssid > 32 || password < 8 || password > 64 || size != 38 + ssid + password)
        return ESP_ERR_INVALID_ARG;
    network_config_t config = {0};
    memcpy(config.ip, data, 4);
    memcpy(config.token, data + 4, AUTH_SIZE);
    memcpy(config.ssid, data + 38, ssid);
    memcpy(config.password, data + 38 + ssid, password);
    nvs_handle_t nvs;
    esp_err_t error = nvs_open("body-watcher", NVS_READWRITE, &nvs);
    if (error != ESP_OK)
        return error;
    error = nvs_set_blob(nvs, "network", &config, sizeof config);
    if (error == ESP_OK)
        error = nvs_commit(nvs);
    nvs_close(nvs);
    if (error == ESP_OK)
        xQueueOverwrite(configs, &config);
    return error;
}

void watcher_network_reconnect(void)
{
    atomic_store(&reconnect, true);
}
