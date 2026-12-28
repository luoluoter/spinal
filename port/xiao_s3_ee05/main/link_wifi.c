/* link_wifi.c — WiFi STA 入网 + :7788 accept(纯传输细节,装配见 link.c)。
 * 连接生命周期交 TCP 自身语义:断开=会话结束,重连由 agent 侧发起。
 * recv 必须 select+timeout(F1 教训:阻塞 recv 会饿死 pump/WDT)。*/

#include "wifi.h"

#include <errno.h>
#include <fcntl.h>
#include <lwip/inet.h>
#include <string.h>
#include <stdatomic.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>

#include "esp_event.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lwip/ip4_addr.h"
#include "nvs.h"

#include <stdio.h>

#include "board.h"
#include "link.h"
#include "phone_setup.h"
#include "session.h"

#define BODY_PORT 7788

static int srv = -1;
static bool s_ap_mode, s_clock_only;
static atomic_bool s_sta_ready;
static atomic_uchar s_phone_state;
static atomic_uint s_phone_started;
static bool s_phone_hotspot;
typedef struct { char ssid[33], pass[65]; } phone_wifi_t;
static phone_wifi_t s_phone_candidate;

static char s_ip_str[16] = ""; /* NERVE=ap:设备自持热点,零凭据零外部依赖(配网层第三范式) */

/* ---- 传输 ops ---- */
static bool s_textmode; /* 本会话是否文本配网模式(accept 时重置) */
static bool s_seen_rx;

static void *wifi_accept(void) {
    int c = accept(srv, NULL, NULL); /* 阻塞(实测可靠:lwIP select 对监听口不灵) */
    if (c >= 0) {
        s_seen_rx = false;
        s_textmode = true; /* 新会话:文本窗口开放,首块字节裁决 */
    }
    return (c < 0) ? NULL : (void *)(intptr_t)c;
}

static int wifi_recv(void *io, uint8_t *buf, size_t n, int timeout_ms) {
    int fd = (int)(intptr_t)io;
    fd_set rf;
    FD_ZERO(&rf);
    FD_SET(fd, &rf);
    struct timeval tv = {.tv_sec = timeout_ms / 1000, .tv_usec = (timeout_ms % 1000) * 1000};
    int r = select(fd + 1, &rf, NULL, NULL, &tv);
    if (r < 0)
        return (errno == EINTR) ? 0 : -2;
    if (r == 0 || !FD_ISSET(fd, &rf))
        return 0;
    ssize_t got = recv(fd, buf, n, 0);
    if (got == 0)
        return -1; /* 对端干净断开 */
    if (got > 0) { /* 文本配网窗口:首字节非帧魔数('b','o')即收 WIFI:/NERVE:/SLOT: */
        if (!s_seen_rx) {
            s_seen_rx = true;
            s_textmode = !(got >= 2 && buf[0] == 'b' && buf[1] == 'o');
        }
        if (s_textmode)
            link_text_feed(buf, (int)got);
    }
    return (got < 0) ? -2 : (int)got;
}

static int wifi_send(void *io, const uint8_t *buf, size_t n) {
    int fd = (int)(intptr_t)io;
    size_t left = n;
    while (left > 0) {
        ssize_t w = send(fd, buf + (n - left), left, 0);
        if (w <= 0)
            return -1;
        left -= (size_t)w;
    }
    return 0;
}

static void wifi_close(void *io) {
    close((int)(intptr_t)io);
}

extern int device_pump(void *ctx, const body_session_cfg_t *cfg);

static const link_ops_t s_wifi_ops = {
    .accept = wifi_accept,
    .recv = wifi_recv,
    .send = wifi_send,
    .close = wifi_close,
    .pump = device_pump,
};

/* ---- 服务器任务:socket 就绪后交给通用装配循环 ---- */
static void server_task(void *arg) {
    (void)arg;
    srv = socket(AF_INET, SOCK_STREAM, 0);
    int one = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in addr = {0};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = phone_setup_active() ? inet_addr("192.168.4.1") : htonl(INADDR_ANY);
    addr.sin_port = htons(BODY_PORT);
    if (bind(srv, (struct sockaddr *)&addr, sizeof addr) < 0 || listen(srv, 1) < 0) {
        ESP_LOGE("wifi", "listen :%d failed", BODY_PORT);
        vTaskDelete(NULL);
        return;
    }
    ESP_LOGI("wifi", "listening on :%d", BODY_PORT);
    link_serve(&s_wifi_ops, "wifi");
}

/* ---- UDP 发现广播:让同一网段的脑知道我在哪 ---- */
static void discovery_task(void *arg) {
    (void)arg;
    int sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock < 0)
        vTaskDelete(NULL);
    int broadcast = 1;
    setsockopt(sock, SOL_SOCKET, SO_BROADCAST, &broadcast, sizeof broadcast);

    esp_netif_t *netif = esp_netif_get_handle_from_ifkey(
        s_ap_mode ? "WIFI_AP_DEF" : "WIFI_STA_DEF");
    esp_netif_ip_info_t ip;
    esp_netif_get_ip_info(netif, &ip);
    char msg[80];
    snprintf(msg, sizeof msg, "BODY:HELLO:xiaoee05:" IPSTR ":7788", IP2STR(&ip.ip));

    struct sockaddr_in dst = {
        .sin_family = AF_INET,
        .sin_port = htons(7789),
        .sin_addr.s_addr = htonl(INADDR_BROADCAST),
    };
    for (;;) {
        sendto(sock, msg, strlen(msg), 0, (struct sockaddr *)&dst, sizeof dst);
        vTaskDelay(pdMS_TO_TICKS(5000));
    }
}

/* ---- STA 入网(凭据 NVS → Kconfig 默认)---- */
static void wifi_get_creds(char *ssid, size_t ssid_len, char *pass, size_t pass_len) {
    nvs_handle_t h;
    ssid[0] = pass[0] = '\0';
    if (nvs_open("body", NVS_READONLY, &h) == ESP_OK) {
        phone_wifi_t saved;
        size_t blob_len = sizeof saved;
        if (nvs_get_blob(h, "phone_wifi", &saved, &blob_len) == ESP_OK &&
            blob_len == sizeof saved && saved.ssid[32] == 0 && saved.pass[64] == 0) {
            strlcpy(ssid, saved.ssid, ssid_len);
            strlcpy(pass, saved.pass, pass_len);
            nvs_close(h);
            return;
        }
        size_t len = ssid_len;
        nvs_get_str(h, "ssid", ssid, &len);
        len = pass_len;
        nvs_get_str(h, "pass", pass, &len);
        nvs_close(h);
    }
    if (!ssid[0] && CONFIG_BODY_WIFI_SSID[0])
        strlcpy(ssid, CONFIG_BODY_WIFI_SSID, ssid_len);
    if (!pass[0] && CONFIG_BODY_WIFI_PASS[0])
        strlcpy(pass, CONFIG_BODY_WIFI_PASS, pass_len);
}

/* 服务面(server+发现广播):STA 等 got_ip、AP 起来即有 —— 两种配网殊途同归 */
static void services_up(void) {
    static bool up;
    if (up)
        return;
    up = true;
    xTaskCreatePinnedToCore(server_task, "body_srv", 12288, NULL, 4, NULL, 1);
    xTaskCreatePinnedToCore(discovery_task, "body_disc", 3072, NULL, 3, NULL, 1);
}

static void on_got_ip(void *arg, esp_event_base_t base, int32_t id, void *data) {
    (void)arg;
    (void)base;
    (void)id;
    const ip_event_got_ip_t *ev = data;
    ESP_LOGI("wifi", "got ip " IPSTR, IP2STR(&ev->ip_info.ip));
    snprintf(s_ip_str, sizeof s_ip_str, IPSTR, IP2STR(&ev->ip_info.ip));
    atomic_store(&s_sta_ready, true);
    if (!s_clock_only)
        services_up();
}

static void on_ap_start(void *arg, esp_event_base_t base, int32_t id, void *data) {
    (void)arg;
    (void)base;
    (void)id;
    (void)data;
    ESP_LOGI("wifi", "ap up 192.168.4.1 (zero-config)");
    services_up(); /* AP 模式 IP 天生就有,不用等 got_ip */
}

static void on_sta_disconnected(void *arg, esp_event_base_t base, int32_t id, void *data) {
    (void)arg;
    (void)base;
    (void)id;
    const wifi_event_sta_disconnected_t *ev = data;
    atomic_store(&s_sta_ready, false);
    ESP_LOGW("wifi", "sta disconnected: reason=%d", ev->reason);
    if (!s_clock_only)
        esp_wifi_connect();
}

static esp_err_t wifi_init_driver(void) {
    static bool initialized;
    if (initialized)
        return ESP_OK;
    esp_err_t err = esp_netif_init();
    if (err != ESP_OK)
        return err;
    err = esp_event_loop_create_default();
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE)
        return err;
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    initialized = err == ESP_OK;
    return err;
}

static esp_err_t wifi_configure_sta(void) {
    if (!esp_netif_create_default_wifi_sta())
        return ESP_ERR_NO_MEM;
    ESP_RETURN_ON_ERROR(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_got_ip, NULL),
                        "wifi", "register station IP event");
    ESP_RETURN_ON_ERROR(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED,
                                                   on_sta_disconnected, NULL),
                        "wifi", "register station disconnect event");
    wifi_config_t wc = {0};
    char ssid[33], pass[65];
    wifi_get_creds(ssid, sizeof ssid, pass, sizeof pass);
    strlcpy((char *)wc.sta.ssid, ssid, sizeof wc.sta.ssid);
    strlcpy((char *)wc.sta.password, pass, sizeof wc.sta.password);
    wc.sta.scan_method = WIFI_ALL_CHANNEL_SCAN;
    wc.sta.sort_method = WIFI_CONNECT_AP_BY_SIGNAL;
    ESP_RETURN_ON_ERROR(esp_wifi_set_country_code("CN", true), "wifi", "set station country");
    ESP_RETURN_ON_ERROR(esp_wifi_set_mode(WIFI_MODE_STA), "wifi", "set station mode");
    return esp_wifi_set_config(WIFI_IF_STA, &wc);
}

static void wifi_boot_task(void *arg) {
    (void)arg;
    ESP_ERROR_CHECK(wifi_init_driver());

    if (s_ap_mode) { /* ---- ap:自持热点(SSID=BODY-<mac尾>,开放,零凭据)---- */
        esp_netif_create_default_wifi_ap(); /* 内置 DHCP:自任网关 192.168.4.1 */
        ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_AP_START,
                                                   on_ap_start, NULL));
        wifi_config_t wc = {
            .ap = {.channel = 6, .authmode = WIFI_AUTH_OPEN, .max_connection = 2},
        };
        uint8_t mac[6];
        esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP);
        snprintf((char *)wc.ap.ssid, sizeof wc.ap.ssid, "BODY-%02X%02X", mac[4], mac[5]);
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &wc));
        ESP_ERROR_CHECK(esp_wifi_start());
        ESP_LOGI("wifi", "ap \"%s\" starting", wc.ap.ssid);
        vTaskDelete(NULL);
        return;
    }

    if (wifi_has_creds()) {
        ESP_ERROR_CHECK(wifi_configure_sta());
        ESP_ERROR_CHECK(esp_wifi_start());
        ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
        ESP_ERROR_CHECK(esp_wifi_connect());
    }
    vTaskDelete(NULL);
}

bool wifi_clock_open(const char *nerve, bool *temporary) {
    *temporary = false;
    if (strcmp(nerve, "wifi") == 0) {
        for (unsigned attempt = 0; attempt < 60 && !atomic_load(&s_sta_ready); attempt++)
            vTaskDelay(pdMS_TO_TICKS(250));
        return atomic_load(&s_sta_ready);
    }
    if (strcmp(nerve, "ap") == 0 || !wifi_has_creds())
        return false;

    static bool configured;
    if (!configured) {
        s_clock_only = true;
        if (wifi_init_driver() != ESP_OK || wifi_configure_sta() != ESP_OK)
            return false;
        configured = true;
    }
    atomic_store(&s_sta_ready, false);
    if (esp_wifi_start() != ESP_OK)
        return false;
    *temporary = true;
    if (esp_wifi_connect() != ESP_OK)
        return false;
    for (unsigned attempt = 0; attempt < 60; attempt++) {
        if (atomic_load(&s_sta_ready))
            return true;
        vTaskDelay(pdMS_TO_TICKS(250));
    }
    return false;
}

void wifi_clock_close(bool temporary) {
    if (temporary) {
        esp_wifi_stop();
        atomic_store(&s_sta_ready, false);
    }
}

void wifi_scan_dump(void) {
    /* 设备视角扫周围 AP(printf 直出 console,不受日志级别压制) */
    wifi_scan_config_t sc = {
        .show_hidden = true,
        .scan_type = WIFI_SCAN_TYPE_PASSIVE,
        .scan_time = {.passive = 400},
    };
    esp_wifi_disconnect();
    esp_err_t err = esp_wifi_scan_start(&sc, true);
    if (err != ESP_OK) {
        printf("[scan] start fail: %s\n", esp_err_to_name(err));
        esp_wifi_connect();
        return;
    }
    uint16_t n = 0;
    esp_wifi_scan_get_ap_num(&n);
    if (n > 20)
        n = 20;
    wifi_ap_record_t *recs = calloc(n ? n : 1, sizeof(wifi_ap_record_t));
    if (!recs) {
        printf("[scan] oom\n");
        return;
    }
    esp_wifi_scan_get_ap_records(&n, recs);
    printf("[scan] %u APs: idx rssi ch ssid\n", n);
    for (uint16_t i = 0; i < n; i++)
        printf("[scan] %2u  %3d  ch%02u  %s\n", i + 1, recs[i].rssi, recs[i].primary,
               (const char *)recs[i].ssid);
    free(recs);
    esp_wifi_connect();
}

bool wifi_provision(const char *ssid, const char *pass) {
    nvs_handle_t h;
    if (nvs_open("body", NVS_READWRITE, &h) != ESP_OK)
        return false;
    nvs_erase_key(h, "phone_wifi");
    nvs_set_str(h, "ssid", ssid);
    nvs_set_str(h, "pass", pass);
    nvs_commit(h);
    nvs_close(h);
    ESP_LOGI("wifi", "provisioned: \"%s\" - restarting to apply", ssid);
    esp_restart(); /* 配网即生效 */
    return true;
}

void wifi_and_server_start(const char *mode) {
    /* mode: "wifi"=STA 入外部网;"ap"=自持热点。esp_wifi_init 栈需求 > app_main
     * 任务栈 → 独立 6KB 任务跑,卡死不再拖死 app_main */
    s_ap_mode = (mode != NULL && strcmp(mode, "ap") == 0);
    xTaskCreatePinnedToCore(wifi_boot_task, "wifiboot", 6144, NULL, 3, NULL, 0);
}

static void phone_got_ip(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg; (void)base; (void)id;
    uint8_t expected = 1;
    if (!atomic_compare_exchange_strong(&s_phone_state, &expected, 5))
        return;
    const ip_event_got_ip_t *event = data;
    snprintf(s_ip_str, sizeof s_ip_str, IPSTR, IP2STR(&event->ip_info.ip));
    nvs_handle_t store;
    bool saved = false;
    if (nvs_open("body", NVS_READWRITE, &store) == ESP_OK) {
        saved = nvs_set_blob(store, "phone_wifi", &s_phone_candidate, sizeof s_phone_candidate) == ESP_OK &&
                nvs_set_str(store, "active_nerve", "wifi") == ESP_OK && nvs_commit(store) == ESP_OK;
        nvs_close(store);
    }
    memset(&s_phone_candidate, 0, sizeof s_phone_candidate);
    atomic_store(&s_phone_state, saved ? 2 : 3);
}

static void phone_wifi_boot(void *arg)
{
    (void)arg;
    esp_err_t error = wifi_init_driver();
    if (error == ESP_OK && esp_netif_create_default_wifi_sta() == NULL)
        error = ESP_ERR_NO_MEM;
    if (error == ESP_OK)
        error = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (error == ESP_OK)
        error = esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, phone_got_ip, NULL);
    if (error == ESP_OK)
        error = esp_wifi_set_mode(s_phone_hotspot ? WIFI_MODE_APSTA : WIFI_MODE_STA);
    if (error == ESP_OK && s_phone_hotspot) {
        if (!esp_netif_create_default_wifi_ap())
            error = ESP_ERR_NO_MEM;
        wifi_config_t ap = {.ap = {.authmode = WIFI_AUTH_WPA2_PSK, .channel = 6, .max_connection = 1}};
        strlcpy((char *)ap.ap.ssid, phone_setup_hotspot_name(), sizeof ap.ap.ssid);
        strlcpy((char *)ap.ap.password, phone_setup_hotspot_key(), sizeof ap.ap.password);
        if (error == ESP_OK)
            error = esp_wifi_set_config(WIFI_IF_AP, &ap);
    }
    if (error == ESP_OK)
        error = esp_wifi_start();
    if (error == ESP_OK) {
        atomic_store(&s_phone_state, 4);
        if (s_phone_hotspot)
            services_up();
    } else {
        ESP_LOGW("wifi", "phone setup start failed: %s", esp_err_to_name(error));
    }
    vTaskDelete(NULL);
}

void wifi_phone_start(bool hotspot)
{
    s_phone_hotspot = hotspot;
    s_ap_mode = hotspot;
    xTaskCreatePinnedToCore(phone_wifi_boot, "phone_wifi", 6144, NULL, 3, NULL, 0);
}

bool wifi_phone_trial(const char *ssid, const char *password)
{
    uint8_t state = atomic_load(&s_phone_state);
    if ((state != 4 && state != 3) || !atomic_compare_exchange_strong(&s_phone_state, &state, 0))
        return false;
    esp_wifi_disconnect();
    wifi_config_t station = {0};
    memcpy(station.sta.ssid, ssid, strlen(ssid));
    memcpy(station.sta.password, password, strlen(password));
    strlcpy(s_phone_candidate.ssid, ssid, sizeof s_phone_candidate.ssid);
    strlcpy(s_phone_candidate.pass, password, sizeof s_phone_candidate.pass);
    atomic_store(&s_phone_started, xTaskGetTickCount());
    bool configured = esp_wifi_set_config(WIFI_IF_STA, &station) == ESP_OK;
    if (configured) {
        atomic_store(&s_phone_state, 1);
        configured = esp_wifi_connect() == ESP_OK;
    }
    if (!configured)
        atomic_store(&s_phone_state, 3);
    return configured;
}

uint8_t wifi_phone_status(void)
{
    uint8_t state = atomic_load(&s_phone_state);
    if (state == 1 && xTaskGetTickCount() - atomic_load(&s_phone_started) >= pdMS_TO_TICKS(28000)) {
        if (atomic_compare_exchange_strong(&s_phone_state, &state, 3))
            esp_wifi_disconnect();
        state = atomic_load(&s_phone_state);
    }
    return state == 5 ? 1 : state;
}

bool wifi_has_creds(void) {
    char ssid[33], pass[65];
    wifi_get_creds(ssid, sizeof ssid, pass, sizeof pass);
    return ssid[0] != 0;
}

const char *wifi_ip_str(void) { return s_ip_str; }

bool wifi_sta_online(void) { return atomic_load(&s_sta_ready); }
