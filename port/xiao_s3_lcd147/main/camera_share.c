#include "camera_share.h"

#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "camera_preview_wire.h"
#include "esp_heap_caps.h"
#include "esp_http_server.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "lwip/sockets.h"

static httpd_handle_t server;
static const camera_store_t *photos;
static void (*touch_activity)(void);

static atomic_bool dns_running;
static SemaphoreHandle_t dns_stopped;

static void dns_portal(void *unused) {
    (void)unused;
    int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(53)};
    local.sin_addr.s_addr = inet_addr("192.168.4.1");
    struct timeval timeout = {.tv_usec = 250000};
    if (fd >= 0 && bind(fd, (struct sockaddr *)&local, sizeof local) == 0 &&
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout) == 0) {
        while (atomic_load(&dns_running)) {
            uint8_t packet[512];
            struct sockaddr_in peer;
            socklen_t peer_size = sizeof peer;
            int size = recvfrom(fd, packet, sizeof packet, 0,
                                (struct sockaddr *)&peer, &peer_size);
            if (size < 17 || (packet[2] & 0xf8) || packet[4] != 0 || packet[5] != 1)
                continue;
            size_t end = 12;
            while (end < (size_t)size && packet[end] && packet[end] < 64)
                end += packet[end] + 1;
            if (end + 5 > (size_t)size || packet[end] || end + 21 > sizeof packet)
                continue;
            bool a_record = packet[end + 1] == 0 && packet[end + 2] == 1 &&
                            packet[end + 3] == 0 && packet[end + 4] == 1;
            size_t reply_size = end + 5;
            packet[2] = 0x84; /* Response, authoritative. */
            packet[3] = 0;
            memset(packet + 6, 0, 6);
            if (a_record) {
                static const uint8_t answer[] = {
                    0xc0, 0x0c, 0, 1, 0, 1, 0, 0, 0, 15, 0, 4, 192, 168, 4, 1,
                };
                packet[7] = 1;
                memcpy(packet + reply_size, answer, sizeof answer);
                reply_size += sizeof answer;
            }
            sendto(fd, packet, reply_size, 0, (struct sockaddr *)&peer, peer_size);
        }
    }
    if (fd >= 0)
        close(fd);
    xSemaphoreGive(dns_stopped);
    vTaskDelete(NULL);
}

static esp_err_t portal_redirect(httpd_req_t *req, httpd_err_code_t error) {
    (void)error;
    httpd_resp_set_status(req, "302 Found");
    httpd_resp_set_hdr(req, "Location", "http://192.168.4.1/");
    return httpd_resp_sendstr(req, "Open the camera album");
}

static esp_err_t album(httpd_req_t *req) {
    touch_activity();
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    esp_err_t result = httpd_resp_sendstr_chunk(req,
        "<!doctype html><html lang=zh><meta charset=utf-8><meta name=viewport "
        "content='width=device-width,initial-scale=1'><title>相册</title>"
        "<style>body{max-width:750px;margin:2rem auto;padding:0 1rem;font:18px system-ui;"
        "background:#101821;color:#edf5ff}article{background:#1c2936;padding:1rem;"
        "margin:1rem 0;border-radius:12px}a{color:#82d7ff;margin-right:1rem}"
        "img{display:block;width:100%;height:auto;margin-top:1rem}</style><h1>相册</h1>");
    uint32_t cursor = UINT32_MAX;
    char query[40];
    if (httpd_req_get_url_query_str(req, query, sizeof query) == ESP_OK) {
        char key[12];
        if (httpd_query_key_value(query, "before", key, sizeof key) == ESP_OK)
            cursor = (uint32_t)strtoul(key, NULL, 16);
    }
    const unsigned page_size = 8;
    unsigned count = 0;
    while (result == ESP_OK && count < page_size &&
           camera_store_adjacent(photos, cursor, false, &cursor) == ESP_OK) {
        char row[256];
        snprintf(row, sizeof row, "<article><a href='/photo?id=%08" PRIX32
                 "'>查看原图</a><a href='/download?id=%08" PRIX32
                 "'>下载 JPEG</a><img alt='照片' loading=lazy src='/photo?id=%08" PRIX32
                 "'></article>", cursor, cursor, cursor);
        result = httpd_resp_sendstr_chunk(req, row);
        ++count;
    }
    if (result == ESP_OK && count == page_size) {
        uint32_t next;
        if (camera_store_adjacent(photos, cursor, false, &next) == ESP_OK) {
            char link[80];
            snprintf(link, sizeof link, "<a href='/?before=%08" PRIX32 "'>更早的照片</a>", cursor);
            result = httpd_resp_sendstr_chunk(req, link);
        }
    } else if (result == ESP_OK && !count) {
        result = httpd_resp_sendstr_chunk(req, "<p>暂无照片</p>");
    }
    return result == ESP_OK ? httpd_resp_sendstr_chunk(req, NULL) : result;
}

static esp_err_t photo(httpd_req_t *req) {
    char query[24], key[12], *end;
    if (httpd_req_get_url_query_str(req, query, sizeof query) != ESP_OK ||
        httpd_query_key_value(query, "id", key, sizeof key) != ESP_OK || strlen(key) != 8)
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid photo id");
    uint32_t id = (uint32_t)strtoul(key, &end, 16);
    if (*end)
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid photo id");
    touch_activity();
    uint8_t *image = heap_caps_malloc(BODY_PREVIEW_MAX_STILL, MALLOC_CAP_SPIRAM);
    if (!image)
        return httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Photo buffer unavailable");
    size_t total;
    if (camera_store_read(photos, id, image, BODY_PREVIEW_MAX_STILL, &total) != ESP_OK) {
        free(image);
        return httpd_resp_send_err(req, HTTPD_404_NOT_FOUND, "Photo unavailable");
    }
    httpd_resp_set_type(req, "image/jpeg");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char disposition[64];
    if (!strncmp(req->uri, "/download?", 10)) {
        snprintf(disposition, sizeof disposition, "attachment; filename=BODY_%08" PRIX32 ".JPG", id);
        httpd_resp_set_hdr(req, "Content-Disposition", disposition);
    }
    esp_err_t result = ESP_OK;
    for (size_t offset = 0; offset < total && result == ESP_OK;) {
        size_t chunk = total - offset < 4096 ? total - offset : 4096;
        result = httpd_resp_send_chunk(req, (const char *)image + offset, chunk);
        offset += chunk;
        if (result == ESP_OK)
            touch_activity();
    }
    free(image);
    return result == ESP_OK ? httpd_resp_send_chunk(req, NULL, 0) : result;
}

bool camera_share_start(const camera_store_t *store, void (*activity)(void)) {
    photos = store;
    touch_activity = activity;
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.lru_purge_enable = true;
    config.recv_wait_timeout = config.send_wait_timeout = 2;
    if (httpd_start(&server, &config) != ESP_OK)
        return false;
    const httpd_uri_t routes[] = {
        {.uri = "/", .method = HTTP_GET, .handler = album},
        {.uri = "/photo", .method = HTTP_GET, .handler = photo},
        {.uri = "/download", .method = HTTP_GET, .handler = photo},
    };
    for (unsigned i = 0; i < sizeof routes / sizeof routes[0]; ++i) {
        if (httpd_register_uri_handler(server, &routes[i]) != ESP_OK) {
            camera_share_stop();
            return false;
        }
    }
    httpd_register_err_handler(server, HTTPD_404_NOT_FOUND, portal_redirect);
    if (!dns_stopped)
        dns_stopped = xSemaphoreCreateBinary();
    if (dns_stopped) {
        atomic_store(&dns_running, true);
        if (xTaskCreate(dns_portal, "photo_dns", 3072, NULL, 3, NULL) != pdPASS)
            atomic_store(&dns_running, false);
    }
    return true;
}

void camera_share_stop(void) {
    if (atomic_exchange(&dns_running, false))
        xSemaphoreTake(dns_stopped, portMAX_DELAY);
    if (server) {
        httpd_stop(server);
        server = NULL;
    }
}
