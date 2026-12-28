#include "camera_pair_radio.h"

#include <stddef.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include "esp_mac.h"
#include "esp_now.h"
#include "esp_random.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "esp_idf_version.h"
#include "mbedtls/platform_util.h"
#if ESP_IDF_VERSION_MAJOR >= 6
#include "psa/crypto.h"
#else
#include "mbedtls/ecdh.h"
#include "mbedtls/gcm.h"
#include "mbedtls/sha256.h"
#endif

enum { REQUEST = 1, OFFER };
typedef struct {
    uint8_t magic[4], type, recipient[6], nonce[12], key[65], iv[12];
    uint8_t sealed[sizeof(camera_radio_binding_t)], tag[16];
} packet_t;

typedef struct {
    packet_t packet;
    uint8_t sender[6];
} incoming_t;

static const uint8_t magic[] = {'B','C','P',1};
static QueueHandle_t mailbox;
static uint8_t own_mac[6];
static incoming_t pending;
static packet_t request;
static bool requested, initialized;
static atomic_uint tx_ok, tx_failed;
static wifi_interface_t radio_interface;

#ifdef BODY_LENS_WATCHER
static atomic_uchar lens_radio_stage;

void camera_radio_lens_status(uint8_t out[2]) {
    out[0] = atomic_load(&lens_radio_stage);
    out[1] = atomic_load(&tx_ok) > 0;
}

#define LENS_RADIO_STAGE(stage) atomic_store(&lens_radio_stage, (stage))
#else
#define LENS_RADIO_STAGE(stage) ((void)0)
#endif

static void sent(const esp_now_send_info_t *info, esp_now_send_status_t status) {
    (void)info;
    atomic_fetch_add(status == ESP_NOW_SEND_SUCCESS ? &tx_ok : &tx_failed, 1);
}

static void trace_send(const char *stage, esp_err_t result) {
    uint8_t channel = 0;
    wifi_second_chan_t secondary;
    esp_wifi_get_channel(&channel, &secondary);
    printf("PAIR %s if=%d channel=%u enqueue=%s tx_ok=%u tx_failed=%u\n",
           stage, radio_interface, channel, esp_err_to_name(result),
           atomic_load(&tx_ok), atomic_load(&tx_failed));
    fflush(stdout);
}
#if ESP_IDF_VERSION_MAJOR >= 6
static psa_key_id_t private_key;

static bool public_key(uint8_t out[65]) {
    psa_destroy_key(private_key);
    private_key = 0;
    psa_key_attributes_t attributes = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attributes, PSA_KEY_TYPE_ECC_KEY_PAIR(PSA_ECC_FAMILY_SECP_R1));
    psa_set_key_bits(&attributes, 256);
    psa_set_key_usage_flags(&attributes, PSA_KEY_USAGE_DERIVE);
    psa_set_key_algorithm(&attributes, PSA_ALG_ECDH);
    size_t size = 0;
    return psa_generate_key(&attributes, &private_key) == PSA_SUCCESS &&
           psa_export_public_key(private_key, out, 65, &size) == PSA_SUCCESS && size == 65;
}

static bool crypt(packet_t *offer, const uint8_t peer[65], camera_radio_binding_t *binding,
                  bool encrypt) {
    uint8_t secret[32], key[32], sealed[sizeof *binding + sizeof offer->tag];
    size_t size = 0;
    psa_key_attributes_t attributes = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attributes, PSA_KEY_TYPE_AES);
    psa_set_key_bits(&attributes, 256);
    psa_set_key_usage_flags(&attributes, encrypt ? PSA_KEY_USAGE_ENCRYPT : PSA_KEY_USAGE_DECRYPT);
    psa_set_key_algorithm(&attributes, PSA_ALG_GCM);
    psa_key_id_t aes = 0;
    bool ok = psa_raw_key_agreement(PSA_ALG_ECDH, private_key, peer, 65, secret,
                                    sizeof secret, &size) == PSA_SUCCESS &&
              size == sizeof secret &&
              psa_hash_compute(PSA_ALG_SHA_256, secret, sizeof secret, key,
                               sizeof key, &size) == PSA_SUCCESS &&
              psa_import_key(&attributes, key, sizeof key, &aes) == PSA_SUCCESS;
    const size_t aad_len = offsetof(packet_t, sealed);
    if (ok && encrypt) {
        ok = psa_aead_encrypt(aes, PSA_ALG_GCM, offer->iv, sizeof offer->iv,
                              (uint8_t *)offer, aad_len, (uint8_t *)binding, sizeof *binding,
                              sealed, sizeof sealed, &size) == PSA_SUCCESS && size == sizeof sealed;
        if (ok) {
            memcpy(offer->sealed, sealed, sizeof offer->sealed);
            memcpy(offer->tag, sealed + sizeof offer->sealed, sizeof offer->tag);
        }
    } else if (ok) {
        memcpy(sealed, offer->sealed, sizeof offer->sealed);
        memcpy(sealed + sizeof offer->sealed, offer->tag, sizeof offer->tag);
        ok = psa_aead_decrypt(aes, PSA_ALG_GCM, offer->iv, sizeof offer->iv,
                              (uint8_t *)offer, aad_len, sealed, sizeof sealed,
                              (uint8_t *)binding, sizeof *binding, &size) == PSA_SUCCESS &&
             size == sizeof *binding;
    }
    psa_destroy_key(aes);
    mbedtls_platform_zeroize(secret, sizeof secret);
    mbedtls_platform_zeroize(key, sizeof key);
    return ok;
}

static bool crypto_start(void) {
    return psa_crypto_init() == PSA_SUCCESS;
}

static void crypto_stop(void) {
    psa_destroy_key(private_key);
    private_key = 0;
}
#else
static mbedtls_ecp_group group;
static mbedtls_mpi private_key;

static int random_bytes(void *unused, unsigned char *out, size_t size) {
    (void)unused;
    esp_fill_random(out, size);
    return 0;
}

static bool public_key(uint8_t out[65]) {
    mbedtls_ecp_point point;
    mbedtls_ecp_point_init(&point);
    size_t size = 0;
    bool ok = !mbedtls_ecp_gen_keypair(&group, &private_key, &point, random_bytes, NULL) &&
              !mbedtls_ecp_point_write_binary(&group, &point, MBEDTLS_ECP_PF_UNCOMPRESSED,
                                               &size, out, 65) && size == 65;
    mbedtls_ecp_point_free(&point);
    return ok;
}

static bool crypt(packet_t *offer, const uint8_t peer[65], camera_radio_binding_t *binding,
                  bool encrypt) {
    uint8_t secret[32], key[32];
    mbedtls_ecp_point point;
    mbedtls_mpi value;
    mbedtls_gcm_context gcm;
    mbedtls_ecp_point_init(&point);
    mbedtls_mpi_init(&value);
    mbedtls_gcm_init(&gcm);
    bool ok = !mbedtls_ecp_point_read_binary(&group, &point, peer, 65) &&
              !mbedtls_ecp_check_pubkey(&group, &point) &&
              !mbedtls_ecdh_compute_shared(&group, &value, &point, &private_key, random_bytes, NULL) &&
              !mbedtls_mpi_write_binary(&value, secret, sizeof secret) &&
              !mbedtls_sha256(secret, sizeof secret, key, 0) &&
              !mbedtls_gcm_setkey(&gcm, MBEDTLS_CIPHER_ID_AES, key, 256);
    const size_t aad_len = offsetof(packet_t, sealed);
    if (ok && encrypt)
        ok = !mbedtls_gcm_crypt_and_tag(&gcm, MBEDTLS_GCM_ENCRYPT, sizeof *binding,
                 offer->iv, sizeof offer->iv, (uint8_t *)offer, aad_len,
                 (uint8_t *)binding, offer->sealed, sizeof offer->tag, offer->tag);
    else if (ok)
        ok = !mbedtls_gcm_auth_decrypt(&gcm, sizeof *binding, offer->iv, sizeof offer->iv,
                 (uint8_t *)offer, aad_len, offer->tag, sizeof offer->tag,
                 offer->sealed, (uint8_t *)binding);
    mbedtls_platform_zeroize(secret, sizeof secret);
    mbedtls_platform_zeroize(key, sizeof key);
    mbedtls_ecp_point_free(&point);
    mbedtls_mpi_free(&value);
    mbedtls_gcm_free(&gcm);
    return ok;
}

static bool crypto_start(void) {
    mbedtls_ecp_group_init(&group);
    mbedtls_mpi_init(&private_key);
    return mbedtls_ecp_group_load(&group, MBEDTLS_ECP_DP_SECP256R1) == 0;
}

static void crypto_stop(void) {
    mbedtls_ecp_group_free(&group);
    mbedtls_mpi_free(&private_key);
}
#endif

static void receive(const esp_now_recv_info_t *info, const uint8_t *data, int size) {
    if (size != sizeof(packet_t) || memcmp(data, magic, sizeof magic))
        return;
    incoming_t item;
    memcpy(&item.packet, data, sizeof item.packet);
    memcpy(item.sender, info->src_addr, sizeof item.sender);
    xQueueSend(mailbox, &item, 0);
}

bool camera_radio_start(wifi_interface_t interface) {
    if (initialized)
        return true;
    if (!mailbox)
        mailbox = xQueueCreate(8, sizeof(incoming_t));
    if (!mailbox || esp_wifi_get_mac(interface, own_mac) != ESP_OK || esp_now_init() != ESP_OK)
        return false;
    xQueueReset(mailbox);
    radio_interface = interface;
    atomic_store(&tx_ok, 0);
    atomic_store(&tx_failed, 0);
    initialized = true;
    if (!crypto_start() || esp_now_register_recv_cb(receive) != ESP_OK ||
        esp_now_register_send_cb(sent) != ESP_OK) {
        camera_radio_stop();
        return false;
    }
    trace_send("ready", ESP_OK);
    return true;
}

void camera_radio_stop(void) {
    if (!initialized)
        return;
    esp_now_unregister_recv_cb();
    esp_now_unregister_send_cb();
    esp_now_deinit();
    crypto_stop();
    initialized = requested = false;
    memset(&pending, 0, sizeof pending);
}

static esp_err_t send_to(const uint8_t mac[6], const packet_t *packet) {
    if (!esp_now_is_peer_exist(mac)) {
        esp_now_peer_info_t peer = {.ifidx = radio_interface};
        memcpy(peer.peer_addr, mac, sizeof peer.peer_addr);
        esp_err_t result = esp_now_add_peer(&peer);
        if (result != ESP_OK)
            return result;
    }
    return esp_now_send(mac, (const uint8_t *)packet, sizeof *packet);
}

bool camera_radio_request(const uint8_t recipient[6]) {
    if (!initialized)
        return false;
    if (!requested) {
        request = (packet_t){.type = REQUEST};
        memcpy(request.magic, magic, sizeof magic);
        memcpy(request.recipient, recipient, sizeof request.recipient);
        esp_fill_random(request.nonce, sizeof request.nonce);
        if (!public_key(request.key)) {
            LENS_RADIO_STAGE(1);
            trace_send("request-key", ESP_FAIL);
            return false;
        }
        requested = true;
    }
    esp_err_t result = send_to(recipient, &request);
    LENS_RADIO_STAGE(result == ESP_OK ? 2 : 3);
    trace_send("request", result);
    return result == ESP_OK;
}

bool camera_radio_receive_request(void) {
    incoming_t item;
    while (initialized && xQueueReceive(mailbox, &item, 0) == pdTRUE) {
        if (item.packet.type != REQUEST || memcmp(item.packet.recipient, own_mac, sizeof own_mac))
            continue;
        if (!memcmp(item.packet.nonce, pending.packet.nonce, sizeof pending.packet.nonce))
            continue;
        pending = item;
        trace_send("request-rx", ESP_OK);
        return true;
    }
    return false;
}

void camera_radio_clear_request(void) {
    memset(&pending, 0, sizeof pending);
    if (initialized)
        xQueueReset(mailbox);
}

bool camera_radio_approve(const camera_radio_binding_t *binding) {
    if (!initialized || pending.packet.type != REQUEST)
        return false;
    camera_radio_binding_t plaintext = *binding;
    packet_t offer = {.type = OFFER};
    memcpy(offer.magic, magic, sizeof magic);
    memcpy(offer.recipient, pending.sender, sizeof offer.recipient);
    memcpy(offer.nonce, pending.packet.nonce, sizeof offer.nonce);
    esp_fill_random(offer.iv, sizeof offer.iv);
    bool ok = public_key(offer.key) && crypt(&offer, pending.packet.key, &plaintext, true);
    if (!ok)
        trace_send("offer-crypto", ESP_FAIL);
    if (ok) {
        ok = false;
        for (int attempt = 0; attempt < 3; ++attempt) {
            esp_err_t result = send_to(pending.sender, &offer);
            ok |= result == ESP_OK;
            vTaskDelay(pdMS_TO_TICKS(40));
            trace_send("offer", result);
        }
    }
    mbedtls_platform_zeroize(&plaintext, sizeof plaintext);
    return ok;
}

bool camera_radio_receive_binding(camera_radio_binding_t *binding) {
    incoming_t item;
    while (initialized && requested && xQueueReceive(mailbox, &item, 0) == pdTRUE) {
        packet_t *offer = &item.packet;
        if (offer->type != OFFER)
            continue;
        if (memcmp(offer->recipient, own_mac, sizeof own_mac) ||
            memcmp(offer->nonce, request.nonce, sizeof request.nonce) ||
            memcmp(item.sender, request.recipient, sizeof item.sender)) {
            LENS_RADIO_STAGE(4);
            trace_send("offer-unmatched", ESP_FAIL);
            continue;
        }
        trace_send("offer-rx", ESP_OK);
        if (!crypt(offer, offer->key, binding, false)) {
            LENS_RADIO_STAGE(5);
            trace_send("offer-decrypt", ESP_FAIL);
            continue;
        }
        if (!memcmp(binding->ssid, "BODYCAM-", 8) &&
            !binding->ssid[BODY_CAMERA_PAIR_SSID_LEN] && !binding->token[BODY_PREVIEW_TOKEN_SIZE]) {
            LENS_RADIO_STAGE(6);
            trace_send("offer-decrypt", ESP_OK);
            return true;
        }
        trace_send("offer-binding-invalid", ESP_FAIL);
    }
    return false;
}
