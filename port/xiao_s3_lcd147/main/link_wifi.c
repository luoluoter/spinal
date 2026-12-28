/* link_wifi.c — WiFi STA 入网 + :7788 accept(纯传输细节,装配见 link.c)。
 * 连接生命周期交 TCP 自身语义:断开=会话结束,重连由 agent 侧发起。
 * recv 必须 select+timeout(F1 教训:阻塞 recv 会饿死 pump/WDT)。*/

#include "wifi.h"
#include <stdatomic.h>
#include "network_onboarding.h"

#include <errno.h>
#include <fcntl.h>
#include <lwip/inet.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>

#include "esp_event.h"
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
#include "session.h"
#include "ui.h"

#define BODY_PORT 7788

static int srv = -1;
static bool s_ap_mode;
static atomic_bool sta_online;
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

static int wifi_send(void *io, const uint8_t *buf, size_t n);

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
            s_textmode = buf[0] != 'b';
        }
        if (s_textmode)
            link_text_feed(buf, (int)got, io, false, wifi_send);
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
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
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
    snprintf(msg, sizeof msg, "BODY:HELLO:xiao147:" IPSTR ":7788", IP2STR(&ip.ip));

    struct sockaddr_in dst = {
        .sin_family = AF_INET,
        .sin_port = htons(7789),
        .sin_addr.s_addr = htonl(INADDR_BROADCAST),
    };
    for (;;) {
        sendto(sock, msg, strlen(msg), 0, (struct sockaddr *)&dst, sizeof dst);
        char pending[112];
        if (network_onboarding_announce(s_ip_str, pending, sizeof pending)) {
            struct sockaddr_in setup = dst;
            setup.sin_port = htons(7792);
            sendto(sock, pending, strlen(pending), 0, (struct sockaddr *)&setup, sizeof setup);
        }
        vTaskDelay(pdMS_TO_TICKS(5000));
    }
}

/* ---- STA 入网(凭据 NVS → Kconfig 默认)---- */
static void wifi_get_creds(char *ssid, size_t ssid_len, char *pass, size_t pass_len) {
    nvs_handle_t h;
    ssid[0] = pass[0] = '\0';
    if (network_onboarding_creds(ssid, ssid_len, pass, pass_len))
        return;
    if (nvs_open("body", NVS_READONLY, &h) == ESP_OK) {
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
    atomic_store(&sta_online, true);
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
    atomic_store(&sta_online, false);
    ESP_LOGE("wifi", "sta disconnected: reason=%d, retrying", ev->reason);
    esp_wifi_connect();
}

static void wifi_boot_task(void *arg) {
    (void)arg;
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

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

    /* ---- sta:入外部网(凭据 NVS → Kconfig 默认)---- */
    char ssid[33], pass[65];
    wifi_get_creds(ssid, sizeof ssid, pass, sizeof pass);
    if (!ssid[0]) {
        ESP_LOGW("wifi", "no wifi creds (NVS+Kconfig both empty) - tcp off");
        vTaskDelete(NULL);
        return;
    }
    esp_netif_create_default_wifi_sta();
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_got_ip, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED,
                                               on_sta_disconnected, NULL));

    wifi_config_t wc = {0};
    strlcpy((char *)wc.sta.ssid, ssid, sizeof wc.sta.ssid);
    strlcpy((char *)wc.sta.password, pass, sizeof wc.sta.password);
    /* NM/hostapd 兼容:PMF 协商间歇失败(203/205)是 esp32 与现代 hostapd 的坑 */
    wc.sta.scan_method = WIFI_ALL_CHANNEL_SCAN;
    wc.sta.sort_method = WIFI_CONNECT_AP_BY_SIGNAL;
    wc.sta.pmf_cfg.capable = false;
    wc.sta.pmf_cfg.required = false;
    ESP_ERROR_CHECK(esp_wifi_set_country_code("CN", true)); /* FCC 默认只扫 ch1-11 */
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE)); /* 省电会被 AP 定期踢 */
    ESP_ERROR_CHECK(esp_wifi_connect());
    ESP_LOGI("wifi", "sta connecting to \"%s\"", ssid);
    vTaskDelete(NULL);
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

bool wifi_has_creds(void) {
    nvs_handle_t h;
    char ssid[33] = {0};
    size_t len = sizeof ssid;
    if (nvs_open("body", NVS_READONLY, &h) == ESP_OK) {
        nvs_get_str(h, "ssid", ssid, &len);
        nvs_close(h);
    }
    return ssid[0] != '\0' || CONFIG_BODY_WIFI_SSID[0] != '\0';
}

const char *wifi_ip_str(void) { return s_ip_str; }

bool wifi_sta_online(void) { return atomic_load(&sta_online); }
