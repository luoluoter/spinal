#include "fixtures.h"
#include <assert.h>
#include <openssl/evp.h>
#include <openssl/sha.h>
#include <openssl/x509.h>
typedef int esp_err_t;
typedef int nvs_handle_t;
#define ESP_OK 0
#define ESP_ERR_NVS_NOT_FOUND 2
#define NVS_READWRITE 1
#define NVS_READONLY 0
#define nvs_open(s, m, n) (*(n) = 1, 0)
#define nvs_close(n)
#define nvs_commit(n) 0
#define nvs_set_u8(...) 1
#define nvs_get_u8(...) 1
#define esp_efuse_mac_get_default(b) (memset(b, 0, 6), 0)
#define mbedtls_md(a, b, c, d) (SHA256((b), (c), (d)) ? 0 : 1)
#define body_ota_verify_signature(...) verify_public_key(admin_key, __VA_ARGS__)
#define release_key_configured 0
static uint8_t release_key[91], records[2][8192];
static size_t sizes[2];
static int nvs_get_blob(int n, const char *k, void *v, size_t *len) {
    int i = !strcmp(k, "app_trust");
    if (!sizes[i])
        return 2;
    if (v) {
        if (*len < sizes[i])
            return 1;
        memcpy(v, records[i], sizes[i]);
    }
    *len = sizes[i];
    return 0;
}
static int nvs_set_blob(int n, const char *k, const void *v, size_t len) {
    int i = !strcmp(k, "app_trust");
    memcpy(records[i], v, len);
    sizes[i] = len;
    return 0;
}
