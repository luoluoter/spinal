#include "network_onboarding.h"

#include <stdio.h>
#include <string.h>
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mbedtls/md.h"
#include "lwip/inet.h"
#include "nvs.h"

typedef struct {
    char ssid[33], password[65];
    uint8_t secret[32];
    char lens_host[16], lens_token[33];
} network_profile_t;

static bool read_profile(const char *key, network_profile_t *profile)
{
    nvs_handle_t handle;
    if (nvs_open("body", NVS_READONLY, &handle) != ESP_OK)
        return false;
    size_t size = sizeof *profile;
    memset(profile, 0, sizeof *profile);
    bool ok = nvs_get_blob(handle, key, profile, &size) == ESP_OK &&
              (size == sizeof *profile || size == sizeof *profile - 49);
    nvs_close(handle);
    return ok;
}

bool network_onboarding_pending(void)
{
    network_profile_t profile;
    return read_profile("net_pending", &profile);
}

bool network_onboarding_creds(char *ssid, size_t ssid_size, char *password, size_t password_size)
{
    network_profile_t profile;
    if (!read_profile("net_pending", &profile) && !read_profile("net_active", &profile))
        return false;
    strlcpy(ssid, profile.ssid, ssid_size);
    strlcpy(password, profile.password, password_size);
    return true;
}

static bool unhex(char *out, size_t capacity, const char *in, size_t length)
{
    const char alphabet[] = "0123456789abcdef";
    if (length % 2 || length / 2 > capacity)
        return false;
    for (size_t i = 0; i < length / 2; ++i) {
        const char *hi = strchr(alphabet, in[2 * i]);
        const char *lo = strchr(alphabet, in[2 * i + 1]);
        if (!hi || !lo || *hi == 0 || *lo == 0)
            return false;
        out[i] = ((hi - alphabet) << 4) | (lo - alphabet);
    }
    return true;
}

bool network_onboarding_lens(char host[16], char token[33])
{
    network_profile_t profile;
    if (!read_profile("net_active", &profile) || !profile.lens_host[0])
        return false;
    memcpy(host, profile.lens_host, sizeof profile.lens_host);
    memcpy(token, profile.lens_token, sizeof profile.lens_token);
    return true;
}

bool network_onboarding_stage(const char *value)
{
    const char *split = strchr(value, ':');
    const char *secret = split ? strchr(split + 1, ':') : NULL;
    const char *lens = secret ? strchr(secret + 1, ':') : NULL;
    size_t secret_length = secret ? (lens ? (size_t)(lens - secret - 1) : strlen(secret + 1)) : 0;
    network_profile_t profile = {0};
    if (!split || !secret || split == value || secret_length != 64 ||
        !unhex(profile.ssid, sizeof profile.ssid - 1, value, split - value) ||
        !unhex(profile.password, sizeof profile.password - 1, split + 1, secret - split - 1) ||
        !unhex((char *)profile.secret, sizeof profile.secret, secret + 1, 64) ||
        strlen(profile.ssid) != (split - value) / 2 ||
        strlen(profile.password) != (secret - split - 1) / 2)
        return false;
    if (lens) {
        const char *token = strchr(lens + 1, ':');
        if (!token || token - lens - 1 >= sizeof profile.lens_host ||
            strlen(token + 1) != sizeof profile.lens_token - 1 ||
            strspn(token + 1, "0123456789abcdef") != sizeof profile.lens_token - 1)
            return false;
        memcpy(profile.lens_host, lens + 1, token - lens - 1);
        strcpy(profile.lens_token, token + 1);
        struct in_addr address;
        if (!inet_aton(profile.lens_host, &address) || address.s_addr == 0)
            return false;
    } else {
        network_onboarding_lens(profile.lens_host, profile.lens_token);
    }
    nvs_handle_t handle;
    if (nvs_open("body", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    bool ok = nvs_set_blob(handle, "net_pending", &profile, sizeof profile) == ESP_OK &&
              nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    return ok;
}

static bool auth(const network_profile_t *profile, const char *label, const char *ip, char proof[65])
{
    char input[64];
    int length = snprintf(input, sizeof input, "%s:%s", label, ip);
    unsigned char hash[32];
    if (length <= 0 || length >= sizeof input ||
        mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), profile->secret,
                        sizeof profile->secret, (uint8_t *)input, length, hash))
        return false;
    for (size_t i = 0; i < sizeof hash; ++i)
        snprintf(proof + 2 * i, 3, "%02x", hash[i]);
    return true;
}

bool network_onboarding_announce(const char *ip, char *message, size_t size)
{
    network_profile_t profile;
    char proof[65];
    if (!read_profile("net_pending", &profile) || !auth(&profile, "body-onboard-v1", ip, proof))
        return false;
    int length = snprintf(message, size, "BODY:ONBOARD:%s:%s", ip, proof);
    return length > 0 && length < size;
}

bool network_onboarding_commit(const char *ip, const char *proof)
{
    network_profile_t profile;
    char expected[65];
    if (!ip[0] || strlen(proof) != 64 || !read_profile("net_pending", &profile) ||
        !auth(&profile, "body-commit-v1", ip, expected))
        return false;
    unsigned difference = 0;
    for (size_t i = 0; i < 64; ++i)
        difference |= expected[i] ^ proof[i];
    if (difference)
        return false;
    nvs_handle_t handle;
    if (nvs_open("body", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    memset(profile.secret, 0, sizeof profile.secret);
    bool ok = nvs_set_blob(handle, "net_active", &profile, sizeof profile) == ESP_OK &&
              nvs_set_str(handle, "active_nerve", "wifi") == ESP_OK &&
              nvs_set_u8(handle, "nerve_trial", 0) == ESP_OK &&
              nvs_erase_key(handle, "net_pending") == ESP_OK && nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    return ok;
}

void network_onboarding_timeout(void *unused)
{
    vTaskDelay(pdMS_TO_TICKS(55000));
    if (network_onboarding_pending()) {
        nvs_handle_t handle;
        if (nvs_open("body", NVS_READWRITE, &handle) == ESP_OK) {
            nvs_erase_key(handle, "net_pending");
            nvs_commit(handle);
            nvs_close(handle);
        }
        esp_restart();
    }
    vTaskDelete(NULL);
}
