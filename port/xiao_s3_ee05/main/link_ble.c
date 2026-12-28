#include <stdatomic.h>
#include <string.h>

#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"
#include "freertos/task.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#include "link.h"
#include "phone_setup.h"
#include "host/ble_sm.h"

// 467a40a0-bda9-4dda-95b2-f4a1bbcd1010, RX=...1011, TX=...1012.
#define BODY_UUID(op) BLE_UUID128_INIT(op, 0x10, 0xcd, 0xbb, 0xa1, 0xf4, 0xb2, 0x95, \
                                      0xda, 0x4d, 0xa9, 0xbd, 0xa0, 0x40, 0x7a, 0x46)
#define RX_CAPACITY 8192
#define ATT_PAYLOAD_MAX 244

static const char *TAG = "body_ble";
static const char *NAME = "Body EE05";
static const ble_uuid128_t service_uuid = BODY_UUID(0x10);
static const ble_uuid128_t setup_uuid = BODY_UUID(0x20);
static const ble_uuid128_t rx_uuid = BODY_UUID(0x11);
static const ble_uuid128_t tx_uuid = BODY_UUID(0x12);
static uint16_t rx_handle;
static uint16_t tx_handle;
static uint8_t address_type;
static StreamBufferHandle_t incoming;
static atomic_uint connected = BLE_HS_CONN_HANDLE_NONE;
static atomic_uint subscribed = BLE_HS_CONN_HANDLE_NONE;
static atomic_uint session_ready = BLE_HS_CONN_HANDLE_NONE;
static bool first_write;
static bool text_mode;

extern int device_pump(void *ctx, const body_session_cfg_t *cfg);
void ble_store_config_init(void);

static int setup_store_status(struct ble_store_status_event *event, void *arg)
{
    (void)arg;
    // NimBLE checks available bond slots even for a non-bonding pairing.
    // During temporary setup permit the preflight, but never evict a saved peer.
    if (event->event_code == BLE_STORE_EVENT_FULL) {
        ESP_LOGI(TAG, "setup pairing continued without allocating a persistent bond");
        return 0;
    }
    return BLE_HS_ENOTSUP;
}

static const char *advertised_name(void)
{
    return phone_setup_active() ? phone_setup_hotspot_name() : NAME;
}


static int characteristic_access(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt *request,
                                 void *arg) {
    (void)arg;
    if (attr == rx_handle && request->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        uint16_t mtu = ble_att_mtu(conn);
        uint8_t size = mtu - 3 > ATT_PAYLOAD_MAX ? ATT_PAYLOAD_MAX : mtu - 3;
        return os_mbuf_append(request->om, &size, 1) ? BLE_ATT_ERR_INSUFFICIENT_RES : 0;
    }
    if (request->op != BLE_GATT_ACCESS_OP_WRITE_CHR)
        return BLE_ATT_ERR_REQ_NOT_SUPPORTED;
    if (conn != atomic_load(&subscribed))
        return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    uint8_t bytes[ATT_PAYLOAD_MAX];
    uint16_t length = OS_MBUF_PKTLEN(request->om);
    if (length > sizeof bytes || os_mbuf_copydata(request->om, 0, length, bytes))
        return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    if (atomic_load(&session_ready) != conn) {
        if (length != 1 || bytes[0] != 0)
            return BLE_ATT_ERR_UNLIKELY;
        xStreamBufferReset(incoming);
        atomic_store(&session_ready, conn);
        return 0;
    }
    if (xStreamBufferSpacesAvailable(incoming) < length)
        return BLE_ATT_ERR_INSUFFICIENT_RES;
    return xStreamBufferSend(incoming, bytes, length, 0) == length ? 0 : BLE_ATT_ERR_UNLIKELY;
}

static struct ble_gatt_chr_def characteristics[] = {
    {.uuid = &rx_uuid.u, .access_cb = characteristic_access, .val_handle = &rx_handle,
     .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_READ_ENC | BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_ENC},
    {.uuid = &tx_uuid.u, .access_cb = characteristic_access, .val_handle = &tx_handle,
     .flags = BLE_GATT_CHR_F_NOTIFY},
    {0},
};
static struct ble_gatt_svc_def services[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = &service_uuid.u,
     .characteristics = characteristics},
    {0},
};

static void advertise(void);

static int gap_event(struct ble_gap_event *event, void *arg) {
    (void)arg;
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status) {
            advertise();
            break;
        }
        atomic_store(&connected, event->connect.conn_handle);
        // Provisioning starts security from the authenticated GATT read.
        // An additional peripheral Security Request races Android's pairing.
        if (!phone_setup_active())
            ble_gap_security_initiate(event->connect.conn_handle);
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        ESP_LOGI(TAG, "disconnect: %d", event->disconnect.reason);
        atomic_store(&session_ready, BLE_HS_CONN_HANDLE_NONE);
        atomic_store(&subscribed, BLE_HS_CONN_HANDLE_NONE);
        atomic_store(&connected, BLE_HS_CONN_HANDLE_NONE);
        advertise();
        break;
    case BLE_GAP_EVENT_SUBSCRIBE: {
        uint16_t conn = event->subscribe.conn_handle;
        struct ble_gap_conn_desc desc;
        if (event->subscribe.attr_handle != tx_handle)
            break;
        if (!event->subscribe.cur_notify) {
            ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
            break;
        }
        if (ble_gap_conn_find(conn, &desc) || !desc.sec_state.encrypted ||
            (phone_setup_active() ? !desc.sec_state.authenticated : !desc.sec_state.bonded)) {
            ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
            break;
        }
        atomic_store(&subscribed, conn);
        break;
    }
    case BLE_GAP_EVENT_ENC_CHANGE:
        if (phone_setup_active()) {
            struct ble_gap_conn_desc desc;
            int rc = ble_gap_conn_find(event->enc_change.conn_handle, &desc);
            ESP_LOGI(TAG, "setup encryption status=%d authenticated=%d",
                     event->enc_change.status, rc == 0 && desc.sec_state.authenticated);
        }
        break;
    case BLE_GAP_EVENT_PASSKEY_ACTION:
        if (phone_setup_active())
            ESP_LOGI(TAG, "setup passkey requested: action=%u", event->passkey.params.action);
        if (phone_setup_active() && event->passkey.params.action == BLE_SM_IOACT_DISP) {
            struct ble_sm_io io = {.action = BLE_SM_IOACT_DISP, .passkey = phone_setup_passkey()};
            int rc = ble_sm_inject_io(event->passkey.conn_handle, &io);
            if (rc)
                ESP_LOGW(TAG, "setup passkey action rejected: %d", rc);
        }
        break;
    default:
        break;
    }
    return 0;
}

static void advertise(void) {
    struct ble_hs_adv_fields fields = {
        .flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP,
        .uuids128 = phone_setup_active() ? &setup_uuid : &service_uuid, .num_uuids128 = 1, .uuids128_is_complete = 1,
    };
    const char *name = advertised_name();
    struct ble_hs_adv_fields scan = {
        .name = (const uint8_t *)name, .name_len = strlen(name), .name_is_complete = 1,
    };
    struct ble_gap_adv_params params = {
        .conn_mode = BLE_GAP_CONN_MODE_UND, .disc_mode = BLE_GAP_DISC_MODE_GEN,
    };
    ble_addr_t peer;
    int peer_count = 0;
    if (!phone_setup_active() && ble_store_util_bonded_peers(&peer, &peer_count, 1) == 0 && peer_count == 1) {
        if (ble_gap_wl_set(&peer, 1) != 0) {
            ESP_LOGE(TAG, "could not restore the bonded peer");
            return;
        }
        params.filter_policy = BLE_HCI_ADV_FILT_CONN;
    }
    int rc = ble_gap_adv_set_fields(&fields);
    if (!rc)
        rc = ble_gap_adv_rsp_set_fields(&scan);
    if (!rc)
        rc = ble_gap_adv_start(address_type, NULL, BLE_HS_FOREVER, &params, gap_event, NULL);
    if (rc)
        ESP_LOGE(TAG, "advertise failed: %d", rc);
}

static void on_sync(void) {
    if (phone_setup_active()) {
        ble_addr_t setup_address;
        if (ble_hs_id_gen_rnd(0, &setup_address) != 0 || ble_hs_id_set_rnd(setup_address.val) != 0)
            return;
        address_type = BLE_OWN_ADDR_RANDOM;
        advertise();
    } else if (ble_hs_id_infer_auto(0, &address_type) == 0) {
        advertise();
    }
}

static void *wire_accept(void) {
    while (atomic_load(&session_ready) == BLE_HS_CONN_HANDLE_NONE)
        vTaskDelay(pdMS_TO_TICKS(10));
    uint16_t conn = atomic_load(&session_ready);
    if (conn == BLE_HS_CONN_HANDLE_NONE)
        return NULL;
    first_write = true;
    return (void *)(uintptr_t)(conn + 1);
}

static bool wire_connected(void *io) {
    return (uintptr_t)io == atomic_load(&session_ready) + 1u;
}

static int wire_recv(void *io, uint8_t *buf, size_t n, int timeout_ms) {
    if (!wire_connected(io))
        return -1;
    size_t count = xStreamBufferReceive(incoming, buf, n, pdMS_TO_TICKS(timeout_ms));
    if (count && first_write) {
        text_mode = buf[0] != 'b';
        first_write = false;
    }
    if (count && text_mode)
        link_text_feed(buf, count);
    return (int)count;
}

static int wire_send(void *io, const uint8_t *buf, size_t n) {
    uint16_t conn = (uintptr_t)io - 1;
    TickType_t start = xTaskGetTickCount();
    while (n) {
        if (!wire_connected(io) || xTaskGetTickCount() - start > pdMS_TO_TICKS(1500))
            return -1;
        uint16_t mtu = ble_att_mtu(conn);
        if (mtu < 23)
            return -1;
        size_t count = mtu - 3;
        if (count > n)
            count = n;
        struct os_mbuf *packet = ble_hs_mbuf_from_flat(buf, count);
        int rc = packet ? ble_gatts_notify_custom(conn, tx_handle, packet) : BLE_HS_ENOMEM;
        if (rc == BLE_HS_ENOMEM || rc == BLE_HS_EBUSY) {
            vTaskDelay(pdMS_TO_TICKS(5));
            continue;
        }
        if (rc)
            return -1;
        buf += count;
        n -= count;
    }
    return 0;
}

static void wire_close(void *io) {
    uint16_t conn = (uintptr_t)io - 1;
    if (conn == atomic_load(&connected)) {
        atomic_store(&session_ready, BLE_HS_CONN_HANDLE_NONE);
        atomic_store(&subscribed, BLE_HS_CONN_HANDLE_NONE);
        ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
    }
}

static void ble_task(void *arg) {
    (void)arg;
    static const link_ops_t ops = {
        .accept = wire_accept, .recv = wire_recv, .send = wire_send,
        .close = wire_close, .pump = device_pump,
    };
    link_serve(&ops, TAG);
}

static void host_task(void *arg) {
    (void)arg;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

bool ble_link_start(void) {
    incoming = xStreamBufferCreate(RX_CAPACITY, 1);
    if (!incoming)
        return false;
    if (nimble_port_init() != ESP_OK) {
        vStreamBufferDelete(incoming);
        return false;
    }
    ble_hs_cfg.sync_cb = on_sync;
    ble_hs_cfg.sm_io_cap = phone_setup_active() ? BLE_HS_IO_DISPLAY_ONLY : BLE_HS_IO_NO_INPUT_OUTPUT;
    ble_hs_cfg.sm_bonding = !phone_setup_active();
    ble_hs_cfg.sm_mitm = phone_setup_active();
    ble_hs_cfg.sm_sc = 1;
    ble_hs_cfg.sm_our_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_hs_cfg.sm_their_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_store_config_init();
    ble_svc_gap_init();
    ble_svc_gatt_init();
    if (phone_setup_active()) {
        ble_hs_cfg.store_status_cb = setup_store_status;
        ble_addr_t peer;
        int peer_count = 0;
        if (ble_store_util_bonded_peers(&peer, &peer_count, 1) == 0)
            ESP_LOGI(TAG, "setup saved BLE peers: %d", peer_count);
    }
    ble_svc_gap_device_name_set(advertised_name());
    services[0].uuid = phone_setup_active() ? &setup_uuid.u : &service_uuid.u;
    if (phone_setup_active())
        characteristics[0].flags |= BLE_GATT_CHR_F_READ_AUTHEN | BLE_GATT_CHR_F_WRITE_AUTHEN;
    int rc = ble_gatts_count_cfg(services);
    if (!rc)
        rc = ble_gatts_add_svcs(services);
    if (rc || xTaskCreate(ble_task, "body_ble", 12288, NULL, 4, NULL) != pdPASS) {
        ESP_LOGE(TAG, "BLE service failed to start: %d", rc);
        nimble_port_deinit();
        vStreamBufferDelete(incoming);
        return false;
    }
    nimble_port_freertos_init(host_task);
    return true;
}
