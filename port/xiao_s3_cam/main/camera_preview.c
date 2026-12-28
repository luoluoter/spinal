#include "camera_preview.h"
#ifdef BODY_LENS_WATCHER
#include "watcher_lens.h"
#endif

#include <stdatomic.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "camera_preview_wire.h"
#include "camera_pair_marker.h"
#include "camera_pair_radio.h"
#include "esp_event.h"
#include "esp_heap_caps.h"
#include "esp_netif.h"
#include "esp_netif_net_stack.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "lwip/etharp.h"
#include "lwip/tcpip.h"
#include "jpeg_decoder.h"
#include "nvs.h"

static SemaphoreHandle_t frame_lock;
static uint8_t *latest;
static uint8_t *sending;
static size_t latest_size;
static uint32_t sequence;
static atomic_bool ready;
static atomic_uint link_epoch;
static atomic_bool connected;
static atomic_bool standby;
static atomic_uint reconnect_at, link_down_at;
static atomic_bool reconnect_in_flight;
static atomic_bool forget_binding;
static unsigned auth_failures;
static uint8_t *still;
static size_t still_size;
enum { SHUTTER_IDLE, SHUTTER_PENDING, SHUTTER_CAPTURING, SHUTTER_READY };
static atomic_int shutter;
static atomic_int still_quality;
static atomic_bool preview_vga, still_vga;
static atomic_uint preview_fps;
static char access_token[BODY_PREVIEW_TOKEN_SIZE + 1];
static esp_netif_t *station;

typedef camera_radio_binding_t lens_binding_t;
static bool pair_radio;

#ifdef BODY_LENS_WATCHER
static atomic_uint pair_decoded, pair_marker_hits;
static atomic_int pair_candidates, pair_wifi_error;
static atomic_uchar pair_stage;
#define PAIR_STAGE(stage) atomic_store(&pair_stage, (stage))
#else
#define PAIR_STAGE(stage) ((void)0)
#endif
static TickType_t pair_until, pair_sent;
static lens_binding_t new_binding;
static void remember_binding(void) {
    if (!new_binding.ssid[0])
        return;
    nvs_handle_t handle;
    if (nvs_open("body_camera", NVS_READWRITE, &handle) != ESP_OK)
        return;
    if (nvs_set_blob(handle, "binding", &new_binding, sizeof new_binding) == ESP_OK &&
        nvs_commit(handle) == ESP_OK)
        new_binding.ssid[0] = 0;
    nvs_close(handle);
}

bool camera_preview_resolution(bool *vga) {
    *vga = atomic_load(&preview_vga);
    return atomic_load(&connected);
}

int camera_preview_take_shutter(bool *vga) {
    int pending = SHUTTER_PENDING;
    if (!atomic_compare_exchange_strong(&shutter, &pending, SHUTTER_CAPTURING))
        return 0;
    *vga = atomic_load(&still_vga);
    return atomic_load(&still_quality);
}

void camera_preview_publish_still(const uint8_t *jpeg, size_t size) {
    still_size = jpeg && size >= 4 && size <= BODY_PREVIEW_MAX_STILL ? size : 0;
    if (still_size)
        memcpy(still, jpeg, still_size);
    atomic_store(&shutter, SHUTTER_READY);
}

static bool transfer(int fd, void *buffer, size_t length, bool output) {
    uint8_t *bytes = buffer;
    while (length) {
        int size = output ? send(fd, bytes, length, 0) : recv(fd, bytes, length, 0);
        if (size <= 0)
            return false;
        bytes += size;
        length -= size;
    }
    return true;
}

static void serve(int fd) {
    const unsigned epoch = atomic_load(&link_epoch);
    struct timeval timeout = {.tv_sec = 1};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
    char token[BODY_PREVIEW_TOKEN_SIZE];
    if (!transfer(fd, token, sizeof token, false) ||
        memcmp(token, access_token, sizeof token) != 0)
        return;
    remember_binding();
#ifdef BODY_LENS_WATCHER
    uint32_t profile = htonl(BODY_PREVIEW_FIXED_LENS | BODY_PREVIEW_WATCHER_SIZE);
    if (!transfer(fd, &profile, sizeof profile, true))
        return;
    bool light_negotiated = false;
    TickType_t keepalive_at = xTaskGetTickCount();
    int light_reported = -1;
#endif
    uint32_t seen;
    xSemaphoreTake(frame_lock, portMAX_DELAY);
    seen = sequence;
    xSemaphoreGive(frame_lock);
    atomic_store(&preview_fps, BODY_PREVIEW_FPS_NORMAL);
    atomic_store(&preview_vga, false);
    atomic_store(&connected, true);
    TickType_t last_frame = xTaskGetTickCount();
    TickType_t capture_started = last_frame;
    while (atomic_load(&ready) && epoch == atomic_load(&link_epoch)) {
        uint8_t command;
        int got = recv(fd, &command, 1, MSG_DONTWAIT);
        if (got == 0 || (got < 0 && errno != EAGAIN && errno != EWOULDBLOCK))
            break;
        if (got == 1 && command == BODY_PREVIEW_STANDBY && camera_preview_direct()) {
            atomic_store(&standby, true);
            esp_wifi_set_ps(WIFI_PS_MIN_MODEM);
            break;
        }
#ifdef BODY_LENS_WATCHER
        if (got == 1 && command == BODY_PREVIEW_QUERY_LIGHT) {
            light_negotiated = true;
            got = -1;
        }
        if (got == 1 && command == BODY_PREVIEW_SET_LIGHT) {
            uint8_t level;
            if (!transfer(fd, &level, sizeof level, false) || level > 100)
                break;
            watcher_lens_request_light(level);
            light_negotiated = true;
            got = -1;
        }
        int actual_light = watcher_lens_light_state();
        if (light_negotiated && light_reported != actual_light) {
            uint32_t light = htonl(BODY_PREVIEW_LIGHT_STATE | (uint32_t)actual_light);
            if (!transfer(fd, &light, sizeof light, true))
                break;
            light_reported = actual_light;
        }
#endif
        if (got == 1 && (command == BODY_PREVIEW_RATE_NORMAL || command == BODY_PREVIEW_RATE_LOW)) {
            atomic_store(&preview_fps, command == BODY_PREVIEW_RATE_LOW
                                       ? BODY_PREVIEW_FPS_LOW : BODY_PREVIEW_FPS_NORMAL);
            got = -1; /* Rate changes do not submit a shutter request. */
        }
        if (got == 1 && (command == BODY_PREVIEW_RES_QVGA || command == BODY_PREVIEW_RES_VGA)) {
            atomic_store(&preview_vga, command == BODY_PREVIEW_RES_VGA);
            got = -1;
        }
        if (got == 1) {
            const bool vga = command == BODY_PREVIEW_SHUTTER_VGA ||
                             command == BODY_PREVIEW_SHUTTER_VGA_FINE;
            if (!vga && command != BODY_PREVIEW_SHUTTER && command != BODY_PREVIEW_SHUTTER_FINE)
                break;
            if (atomic_load(&shutter) != SHUTTER_IDLE)
                continue;
            atomic_store(&still_vga, vga);
            atomic_store(&still_quality,
                         (command == BODY_PREVIEW_SHUTTER_FINE || command == BODY_PREVIEW_SHUTTER_VGA_FINE)
                         ? 8 : 12);
            capture_started = xTaskGetTickCount();
            atomic_store(&shutter, SHUTTER_PENDING);
        }
        if (atomic_load(&shutter) == SHUTTER_READY) {
            uint32_t header = htonl(BODY_PREVIEW_STILL_FLAG | (uint32_t)still_size);
            bool sent = transfer(fd, &header, sizeof header, true) &&
                        transfer(fd, still, still_size, true);
            atomic_store(&shutter, SHUTTER_IDLE);
            if (!sent)
                break;
            last_frame = xTaskGetTickCount();
        }
        size_t length = 0;
        xSemaphoreTake(frame_lock, portMAX_DELAY);
        if (sequence != seen) {
            seen = sequence;
            length = latest_size;
            memcpy(sending, latest, length);
        }
        xSemaphoreGive(frame_lock);
        if (!length) {
            const bool capturing = atomic_load(&shutter) != SHUTTER_IDLE;
            const TickType_t since = capturing ? capture_started : last_frame;
#ifdef BODY_LENS_WATCHER
            TickType_t now = xTaskGetTickCount();
            if (now - keepalive_at >= pdMS_TO_TICKS(1000)) {
                uint32_t keepalive = htonl(BODY_PREVIEW_KEEPALIVE);
                if (!transfer(fd, &keepalive, sizeof keepalive, true))
                    break;
                keepalive_at = now;
            }
            const unsigned timeout_ms = capturing ? BODY_PREVIEW_CAPTURE_MS : 25000;
#else
            const unsigned timeout_ms = capturing ? BODY_PREVIEW_CAPTURE_MS : BODY_PREVIEW_IDLE_MS;
#endif
            if (xTaskGetTickCount() - since >= pdMS_TO_TICKS(timeout_ms)) {
                printf("CAM LINK: %s idle timeout after %u ms\n",
                       capturing ? "capture" : "preview", timeout_ms);
                break;
            }
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }
        last_frame = xTaskGetTickCount();
#ifdef BODY_LENS_WATCHER
        if (!light_negotiated && length <= BODY_PREVIEW_MAX_JPEG - BODY_PREVIEW_LIGHT_MARKER_SIZE) {
            memmove(sending + 2 + BODY_PREVIEW_LIGHT_MARKER_SIZE, sending + 2, length - 2);
            memcpy(sending + 2, BODY_PREVIEW_LIGHT_MARKER, BODY_PREVIEW_LIGHT_MARKER_SIZE);
            length += BODY_PREVIEW_LIGHT_MARKER_SIZE;
        }
#endif
        uint32_t header = htonl(length);
        if (!transfer(fd, &header, sizeof header, true) ||
            !transfer(fd, sending, length, true))
            break;
    }
#ifdef BODY_LENS_WATCHER
    watcher_lens_request_light(0);
#endif
    atomic_store(&connected, false);
    int pending = SHUTTER_PENDING;
    atomic_compare_exchange_strong(&shutter, &pending, SHUTTER_IDLE);
    while (atomic_load(&shutter) == SHUTTER_CAPTURING)
        vTaskDelay(1);
    atomic_store(&shutter, SHUTTER_IDLE);
}

static void server(void *unused) {
    (void)unused;
    for (;;) {
        if (atomic_load(&ready)) {
            int fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
            if (fd >= 0) {
                struct sockaddr_in address = {
                    .sin_family = AF_INET, .sin_port = htons(BODY_PREVIEW_PORT),
                    .sin_addr.s_addr = htonl(INADDR_ANY),
                };
                const int reuse = 1;
                setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof reuse);
                const unsigned epoch = atomic_load(&link_epoch);
                if (!bind(fd, (struct sockaddr *)&address, sizeof address) && !listen(fd, 1) &&
                    fcntl(fd, F_SETFL, O_NONBLOCK) == 0) {
                    puts("CAM LINK: TCP listening");
                    fflush(stdout);
                    while (atomic_load(&ready) && epoch == atomic_load(&link_epoch)) {
                        int client = accept(fd, NULL, NULL);
                        if (client >= 0) {
                            if (fcntl(client, F_SETFL, 0) == 0)
                                serve(client);
                            close(client);
                        } else {
                            vTaskDelay(pdMS_TO_TICKS(50));
                        }
                    }
                }
                close(fd);
            }
        }
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

static void announce_station(void *unused) {
    (void)unused;
    struct netif *iface = esp_netif_get_netif_impl(station);
    if (iface && netif_is_up(iface) && netif_is_link_up(iface))
        etharp_gratuitous(iface);
}

static void network_event(void *ctx, esp_event_base_t event, int32_t id, void *data) {
    (void)ctx;
    /* Direct pairing uses an already configured static address. Reassociation can
     * keep the same IP without producing another address-change event. */
    if (event == IP_EVENT || (id == WIFI_EVENT_STA_CONNECTED && camera_preview_direct())) {
        atomic_store(&standby, false);
        atomic_store(&reconnect_at, 0);
        atomic_store(&reconnect_in_flight, false);
        esp_wifi_set_ps(WIFI_PS_NONE);
        auth_failures = 0;
        atomic_store(&ready, true);
        if (camera_preview_direct())
            tcpip_try_callback(announce_station, NULL);
        puts("CAM LINK: Wi-Fi ready");
        fflush(stdout);
    } else {
        if (atomic_exchange(&ready, false)) {
            atomic_fetch_add(&link_epoch, 1);
            atomic_store(&link_down_at, xTaskGetTickCount());
        }
        if (id == WIFI_EVENT_STA_DISCONNECTED) {
            const wifi_event_sta_disconnected_t *disconnected = data;
            printf("CAM LINK: Wi-Fi disconnected reason=%u\n", (unsigned)disconnected->reason);
        }
        if (id == WIFI_EVENT_STA_DISCONNECTED && camera_preview_direct()) {
            const wifi_event_sta_disconnected_t *disconnected = data;
            unsigned reason = disconnected->reason;
            if (reason == WIFI_REASON_AUTH_FAIL || reason == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT ||
                reason == WIFI_REASON_HANDSHAKE_TIMEOUT)
                ++auth_failures;
            else
                auth_failures = 0;
            if (auth_failures >= 5) {
                atomic_store(&forget_binding, true);
                return;
            }
        }
        if (camera_preview_direct()) {
            atomic_store(&reconnect_in_flight, false);
            unsigned backoff = camera_preview_is_standby() ? 1200 : 400;
            atomic_store(&reconnect_at, xTaskGetTickCount() + pdMS_TO_TICKS(backoff));
        } else {
            esp_wifi_connect();
        }
    }
}

void camera_preview_recover_binding(void) {
    TickType_t retry = atomic_load(&reconnect_at);
    TickType_t now = xTaskGetTickCount();
    if (retry && !atomic_load(&ready) && (int32_t)(now - retry) >= 0) {
        if (atomic_exchange(&reconnect_in_flight, true))
            esp_wifi_disconnect();
        atomic_store(&reconnect_at, now + pdMS_TO_TICKS(3200));
        esp_err_t result = esp_wifi_connect();
        if (result != ESP_OK) {
            atomic_store(&reconnect_in_flight, false);
            atomic_store(&reconnect_at, now + pdMS_TO_TICKS(700));
        }
    }
    if (!atomic_exchange(&forget_binding, false))
        return;
    nvs_handle_t handle;
    if (nvs_open("body_camera", NVS_READWRITE, &handle) == ESP_OK) {
        esp_err_t result = nvs_erase_key(handle, "binding");
        bool erased = (result == ESP_OK || result == ESP_ERR_NVS_NOT_FOUND) &&
                      nvs_commit(handle) == ESP_OK;
        nvs_close(handle);
        if (erased)
            esp_restart();
    }
    esp_wifi_connect();
}

bool camera_preview_is_standby(void) {
    return atomic_load(&standby) ||
           (camera_preview_direct() && camera_preview_configured() && !atomic_load(&ready) &&
            xTaskGetTickCount() - atomic_load(&link_down_at) >= pdMS_TO_TICKS(5000));
}

bool camera_preview_configured(void) {
    return frame_lock != NULL;
}

static bool start_preview(const char *ssid, const char *password, const char *token, bool direct) {
    if (!ssid[0] || strlen(token) != BODY_PREVIEW_TOKEN_SIZE || station)
        return false;
    atomic_store(&link_down_at, xTaskGetTickCount());
    if (esp_netif_init() != ESP_OK)
        return false;
    esp_err_t loop = esp_event_loop_create_default();
    if (loop != ESP_OK && loop != ESP_ERR_INVALID_STATE)
        return false;
    station = esp_netif_create_default_wifi_sta();
    if (!station)
        return false;
    if (direct) {
        esp_netif_ip_info_t ip;
        ip.ip.addr = inet_addr(BODY_CAMERA_LENS_IP);
        ip.netmask.addr = inet_addr("255.255.255.0");
        ip.gw.addr = inet_addr("192.168.4.1");
        if (esp_netif_dhcpc_stop(station) != ESP_OK || esp_netif_set_ip_info(station, &ip) != ESP_OK)
            return false;
    }
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    wifi_config_t cfg = {0};
    strlcpy((char *)cfg.sta.ssid, ssid, sizeof cfg.sta.ssid);
    strlcpy((char *)cfg.sta.password, password, sizeof cfg.sta.password);
    memcpy(access_token, token, sizeof access_token);
    if (esp_wifi_init(&init) != ESP_OK || esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK ||
        esp_wifi_set_mode(WIFI_MODE_STA) != ESP_OK || esp_wifi_set_config(WIFI_IF_STA, &cfg) != ESP_OK ||
        esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_START, network_event, NULL) != ESP_OK ||
        (direct && esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_CONNECTED,
                                              network_event, NULL) != ESP_OK) ||
        esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, network_event, NULL) != ESP_OK ||
        esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, network_event, NULL) != ESP_OK ||
        esp_wifi_start() != ESP_OK)
        return false;
    esp_wifi_set_ps(WIFI_PS_NONE);
    if (direct)
        esp_wifi_set_max_tx_power(BODY_CAMERA_DIRECT_TX_POWER);
    latest = heap_caps_malloc(BODY_PREVIEW_MAX_JPEG, MALLOC_CAP_SPIRAM);
    sending = heap_caps_malloc(BODY_PREVIEW_MAX_JPEG, MALLOC_CAP_SPIRAM);
    still = heap_caps_malloc(BODY_PREVIEW_MAX_STILL, MALLOC_CAP_SPIRAM);
    frame_lock = xSemaphoreCreateMutex();
    if (latest && sending && still && frame_lock && xTaskCreate(server, "preview_tcp", 4096, NULL, 4, NULL) == pdPASS)
        return true;
    if (frame_lock)
        vSemaphoreDelete(frame_lock);
    frame_lock = NULL;
    free(latest);
    free(sending);
    free(still);
    return false;
}

void camera_preview_cancel_pairing(void) {
    if (pair_radio) {
        camera_radio_stop();
        esp_wifi_stop();
        esp_wifi_deinit();
        pair_radio = false;
    }
}

static uint8_t pair_peer[6];

static bool find_pair_peer(void) {
    wifi_scan_config_t config = {.channel = 6};
    esp_err_t result = esp_wifi_scan_start(&config, true);
    if (result != ESP_OK) {
        printf("PAIR discover %s\n", esp_err_to_name(result));
        return false;
    }
    unsigned candidates = 0;
    wifi_ap_record_t ap;
    while (esp_wifi_scan_get_ap_record(&ap) == ESP_OK) {
        if (memcmp(ap.ssid, "BODYCAM-", 8) == 0 &&
            ap.ssid[BODY_CAMERA_PAIR_SSID_LEN] == '\0') {
            memcpy(pair_peer, ap.bssid, sizeof pair_peer);
            ++candidates;
        }
    }
    esp_wifi_clear_ap_list();
#ifdef BODY_LENS_WATCHER
    atomic_store(&pair_candidates, candidates);
#endif
    printf("PAIR discover candidates=%u\n", candidates);
    return candidates == 1;
}

static void request_pairing(void) {
    if (pair_radio)
        return;
    esp_err_t result = esp_netif_init();
    if (result != ESP_OK && result != ESP_ERR_INVALID_STATE) {
        printf("PAIR netif %s\n", esp_err_to_name(result));
        return;
    }
    result = esp_event_loop_create_default();
    if (result != ESP_OK && result != ESP_ERR_INVALID_STATE) {
        printf("PAIR event-loop %s\n", esp_err_to_name(result));
        return;
    }
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    result = esp_wifi_init(&init);
    if (result != ESP_OK) {
        printf("PAIR wifi-init %s\n", esp_err_to_name(result));
        return;
    }
    PAIR_STAGE(2);
    bool peer_found = false;
    if ((result = esp_wifi_set_storage(WIFI_STORAGE_RAM)) == ESP_OK &&
        (result = esp_wifi_set_mode(WIFI_MODE_STA)) == ESP_OK &&
        (result = esp_wifi_start()) == ESP_OK &&
        (peer_found = find_pair_peer()) &&
        (result = esp_wifi_set_channel(6, WIFI_SECOND_CHAN_NONE)) == ESP_OK &&
        camera_radio_start(WIFI_IF_STA)) {
        esp_wifi_set_ps(WIFI_PS_NONE);
        pair_radio = true;
        PAIR_STAGE(3);
        pair_until = xTaskGetTickCount() + pdMS_TO_TICKS(25000);
        pair_sent = xTaskGetTickCount();
        camera_radio_request(pair_peer);
    } else {
#ifdef BODY_LENS_WATCHER
        atomic_store(&pair_wifi_error, result);
#endif
        if (result != ESP_OK)
            printf("PAIR radio-start %s\n", esp_err_to_name(result));
        else if (peer_found)
            puts("PAIR radio-start ESP-NOW failed");
        esp_wifi_stop();
        esp_wifi_deinit();
    }
    fflush(stdout);
}

static bool poll_pair_radio(TickType_t now, lens_binding_t *binding) {
    if (!pair_radio)
        return false;
    if (camera_radio_receive_binding(binding)) {
        camera_preview_cancel_pairing();
        PAIR_STAGE(4);
        puts("CAM: wireless pairing credentials received");
        return true;
    }
    if ((int32_t)(now - pair_until) >= 0) {
        camera_preview_cancel_pairing();
    } else if (now - pair_sent >= pdMS_TO_TICKS(500)) {
        camera_radio_request(pair_peer);
        pair_sent = now;
    }
    return false;
}

bool camera_preview_scan_enabled(void) {
    return camera_preview_direct() && !station;
}

bool camera_preview_infrastructure_online(void) {
    return !camera_preview_direct() && atomic_load(&ready);
}

bool camera_preview_direct(void) {
    return !CONFIG_BODY_CAM_PREVIEW_SSID[0];
}

bool camera_preview_init(void) {
    if (CONFIG_BODY_CAM_PREVIEW_SSID[0])
        return start_preview(CONFIG_BODY_CAM_PREVIEW_SSID, CONFIG_BODY_CAM_PREVIEW_PASSWORD,
                             CONFIG_BODY_PREVIEW_TOKEN, false);
    nvs_handle_t handle;
    if (nvs_open("body_camera", NVS_READONLY, &handle) != ESP_OK)
        return false;
    lens_binding_t binding;
    size_t size = sizeof binding;
    bool valid = nvs_get_blob(handle, "binding", &binding, &size) == ESP_OK &&
                 size == sizeof binding && !binding.ssid[BODY_CAMERA_PAIR_SSID_LEN] &&
                 !binding.token[BODY_PREVIEW_TOKEN_SIZE];
    nvs_close(handle);
    return valid && start_preview(binding.ssid, binding.token, binding.token, true);
}

void camera_preview_scan(const uint8_t *jpeg, size_t size, unsigned width, unsigned height) {
    if (!camera_preview_scan_enabled() || width < 240 || height < 240 ||
        width > CAMERA_PAIR_SCAN_WIDTH || height > CAMERA_PAIR_SCAN_HEIGHT ||
        (width & 1) || (height & 1))
        return;
    static TickType_t last_scan;
    TickType_t now = xTaskGetTickCount();
    lens_binding_t binding = {0};
    if (poll_pair_radio(now, &binding)) {
        new_binding = binding;
        if (!start_preview(binding.ssid, binding.token, binding.token, true)) {
            new_binding = (lens_binding_t){0};
            PAIR_STAGE(6);
        } else {
            PAIR_STAGE(5);
        }
        return;
    }
    if (pair_radio)
        return;
    if (now - last_scan < pdMS_TO_TICKS(350))
        return;
    last_scan = now;
    const unsigned scan_width = width / 2, scan_height = height / 2;
    const size_t pixels = scan_width * scan_height;
    uint16_t *color = heap_caps_malloc(pixels * sizeof *color, MALLOC_CAP_SPIRAM);
    if (!color)
        return;
    esp_jpeg_image_cfg_t config = {
        .indata = (uint8_t *)jpeg, .indata_size = size, .outbuf = (uint8_t *)color,
        .outbuf_size = pixels * sizeof *color, .out_format = JPEG_IMAGE_FORMAT_RGB565,
        .out_scale = JPEG_IMAGE_SCALE_1_2,
    };
    esp_jpeg_image_output_t image;
    if (esp_jpeg_decode(&config, &image) == ESP_OK &&
        image.width == scan_width && image.height == scan_height) {
#ifdef BODY_LENS_WATCHER
        atomic_fetch_add(&pair_decoded, 1);
#endif
        /* Pack luma over the RGB buffer from left to right after each read. */
        uint8_t *gray = (uint8_t *)color;
        for (size_t i = 0; i < pixels; ++i) {
            unsigned r = (color[i] >> 11) & 31, g = (color[i] >> 5) & 63, b = color[i] & 31;
            gray[i] = (r * 76 + g * 75 + b * 29) >> 5;
        }
        const bool match = body_camera_marker_find(gray, scan_width, scan_height);
#ifdef BODY_LENS_WATCHER
        // The Himax can pause for seconds between samples. One full marker
        // match is sufficient to start the authenticated radio exchange.
        if (match) {
            atomic_fetch_add(&pair_marker_hits, 1);
            PAIR_STAGE(1);
            request_pairing();
        }
#else
        static unsigned marker_hits;
        if (match) {
            if (++marker_hits == 2) {
                puts("CAM: nine-cell marker detected");
                request_pairing();
                marker_hits = 0;
            }
        } else {
            marker_hits = 0;
        }
#endif
    }
    free(color);
}

#ifdef BODY_LENS_WATCHER
void camera_preview_pair_status(uint8_t out[19]) {
    out[0] = atomic_load(&pair_stage);
    camera_radio_lens_status(out + 1);
    const uint32_t stats[] = {atomic_load(&pair_decoded), atomic_load(&pair_marker_hits),
                              atomic_load(&pair_candidates), atomic_load(&pair_wifi_error)};
    for (unsigned value = 0; value < 4; ++value)
        for (unsigned byte = 0; byte < 4; ++byte)
            out[3 + value * 4 + byte] = stats[value] >> (byte * 8);
}
#endif

void camera_preview_publish(const uint8_t *jpeg, size_t size) {
    static TickType_t published_at;
    if (!atomic_load(&connected) || size < 4 || size > BODY_PREVIEW_MAX_JPEG)
        return;
    const TickType_t now = xTaskGetTickCount();
    const unsigned fps = atomic_load(&preview_fps);
    if (!fps || now - published_at < pdMS_TO_TICKS(1000 / fps) ||
        xSemaphoreTake(frame_lock, 0) != pdTRUE)
        return;
    published_at = now;
    memcpy(latest, jpeg, size);
    latest_size = size;
    sequence++;
    xSemaphoreGive(frame_lock);
}
