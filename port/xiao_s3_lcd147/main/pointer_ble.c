#include "pointer_ble.h"
#include "sensors.h"

#include <stdatomic.h>
#include "host/ble_hs.h"
#include "esp_timer.h"
#include "nvs.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#define DEVICE_NAME "LCD147 Mouse"

enum {
    BATTERY_LEVEL = 0x2a19, PNP_ID = 0x2a50,
    HID_INFO = 0x2a4a, REPORT_MAP, CONTROL_POINT, INPUT_REPORT,
};
static const uint8_t report_map[] = {
    0x05, 0x01, 0x09, 0x02, 0xa1, 0x01, 0x85, 0x01,
    0x09, 0x01, 0xa1, 0x00,
    0x05, 0x09, 0x19, 0x01, 0x29, 0x02, 0x15, 0x00, 0x25, 0x01,
    0x75, 0x01, 0x95, 0x02, 0x81, 0x02,
    0x75, 0x06, 0x95, 0x01, 0x81, 0x03,
    0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x15, 0x81, 0x25, 0x7f,
    0x75, 0x08, 0x95, 0x02, 0x81, 0x06, 0xc0, 0xc0,
    /* Digitizer touch screen, one finger, report ID 2. */
    0x05,0x0d, 0x09,0x04, 0xa1,0x01, 0x85,0x02,
    0x09,0x22, 0xa1,0x02,
    0x09,0x42, 0x15,0x00, 0x25,0x01, 0x75,0x01, 0x95,0x01, 0x81,0x02,
    0x75,0x07, 0x95,0x01, 0x81,0x03,
    0x09,0x51, 0x75,0x08, 0x95,0x01, 0x81,0x02,
    0x05,0x01, 0x09,0x30, 0x09,0x31, 0x16,0x00,0x00, 0x26,0xff,0x7f,
    0x75,0x10, 0x95,0x02, 0x81,0x02, 0xc0,
    0x05,0x0d, 0x09,0x54, 0x15,0x00, 0x25,0x01, 0x75,0x08, 0x95,0x01, 0x81,0x02,
    0xc0,
};

static const uint8_t touch_report_id = 2;
static uint16_t report_handle, touch_handle;
static atomic_uint connection = BLE_HS_CONN_HANDLE_NONE;
static atomic_uchar report_buttons;
static atomic_bool synced, subscribed, touch_subscribed, suspended;
static bool initialized, enabled;
static atomic_uint re_pair_started;
static bool allowed = true;

static int read_value(struct os_mbuf *out, const void *value, size_t size) {
    return os_mbuf_append(out, value, size) ? BLE_ATT_ERR_INSUFFICIENT_RES : 0;
}

static int hid_access(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt *ctx, void *arg) {
    (void)conn;
    (void)attr;
    bool touch = arg == &touch_report_id;
    if (ctx->op == BLE_GATT_ACCESS_OP_READ_DSC) {
        const uint8_t reference[] = {touch ? 2 : 1, 1}; /* input report */
        return read_value(ctx->om, reference, sizeof reference);
    }
    switch (ble_uuid_u16(ctx->chr->uuid)) {
    case BATTERY_LEVEL: {
        uint8_t level = sensors_batt_pct();
        return read_value(ctx->om, &level, sizeof level);
    }
    case PNP_ID: {
        /* USB-IF vendor and runtime product IDs for the XIAO ESP32-S3. */
        const uint8_t id[] = {2, 0x86, 0x28, 0x56, 0x80, 0x00, 0x01};
        return read_value(ctx->om, id, sizeof id);
    }
    case HID_INFO: {
        const uint8_t info[] = {0x11, 0x01, 0x00, 0x02};
        return read_value(ctx->om, info, sizeof info);
    }
    case REPORT_MAP:
        return read_value(ctx->om, report_map, sizeof report_map);
    case INPUT_REPORT: {
        if (touch) {
            const uint8_t idle[7] = {0};
            return read_value(ctx->om, idle, sizeof idle);
        }
        const uint8_t idle[] = {atomic_load(&report_buttons), 0, 0};
        return read_value(ctx->om, idle, sizeof idle);
    }
    case CONTROL_POINT: {
        uint8_t value;
        if (OS_MBUF_PKTLEN(ctx->om) != 1 || os_mbuf_copydata(ctx->om, 0, 1, &value) || value > 1)
            return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        atomic_store(&suspended, value == 0);
        return 0;
    }
    default:
        return BLE_ATT_ERR_UNLIKELY;
    }
}

#define HID_READ (BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_READ_ENC)

// 14700001-5ee0-4014-8910-a14700000001 and characteristic ...0002.
#define LEADER_UUID(id) BLE_UUID128_DECLARE(id,0,0,0,0x47,0xa1,0x10,0x89,0x14,0x40,0xe0,0x5e,1,0,0x70,0x14)
static uint16_t leader_handle;
static atomic_bool leader_subscribed;

static int leader_access(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt *ctx, void *arg) {
    const uint8_t version = 1;
    return read_value(ctx->om, &version, sizeof version);
}

static const struct ble_gatt_svc_def services[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = BLE_UUID16_DECLARE(0x1812),
        .characteristics = (struct ble_gatt_chr_def[]) {
            {.uuid = BLE_UUID16_DECLARE(HID_INFO), .access_cb = hid_access, .flags = HID_READ},
            {.uuid = BLE_UUID16_DECLARE(REPORT_MAP), .access_cb = hid_access, .flags = HID_READ},
            {.uuid = BLE_UUID16_DECLARE(CONTROL_POINT), .access_cb = hid_access,
             .flags = BLE_GATT_CHR_F_WRITE_NO_RSP | BLE_GATT_CHR_F_WRITE_ENC},
            {.uuid = BLE_UUID16_DECLARE(INPUT_REPORT), .access_cb = hid_access,
             .flags = HID_READ | BLE_GATT_CHR_F_NOTIFY, .val_handle = &report_handle,
             .descriptors = (struct ble_gatt_dsc_def[]) {
                 {.uuid = BLE_UUID16_DECLARE(0x2908), .att_flags = BLE_ATT_F_READ | BLE_ATT_F_READ_ENC,
                  .access_cb = hid_access},
                 {0},
             }},
            {.uuid = BLE_UUID16_DECLARE(INPUT_REPORT), .access_cb = hid_access,
             .arg = (void *)&touch_report_id, .flags = HID_READ | BLE_GATT_CHR_F_NOTIFY,
             .val_handle = &touch_handle, .descriptors = (struct ble_gatt_dsc_def[]) {
                 {.uuid = BLE_UUID16_DECLARE(0x2908), .att_flags = BLE_ATT_F_READ | BLE_ATT_F_READ_ENC,
                  .access_cb = hid_access, .arg = (void *)&touch_report_id},
                 {0},
             }},
            {0},
        },
    },
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = BLE_UUID16_DECLARE(0x180f),
        .characteristics = (struct ble_gatt_chr_def[]) {
            {.uuid = BLE_UUID16_DECLARE(BATTERY_LEVEL), .access_cb = hid_access, .flags = HID_READ},
            {0},
        },
    },
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = BLE_UUID16_DECLARE(0x180a),
        .characteristics = (struct ble_gatt_chr_def[]) {
            {.uuid = BLE_UUID16_DECLARE(PNP_ID), .access_cb = hid_access, .flags = HID_READ},
            {0},
        },
    },
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = LEADER_UUID(1),
        .characteristics = (struct ble_gatt_chr_def[]) {
            {.uuid = LEADER_UUID(2), .access_cb = leader_access,
             .flags = HID_READ | BLE_GATT_CHR_F_NOTIFY, .val_handle = &leader_handle},
            {0},
        },
    },
    {0},
};

static void reset_connection(void) {
    atomic_store(&leader_subscribed, false);
    atomic_store(&report_buttons, 0);
    atomic_store(&subscribed, false);
    atomic_store(&touch_subscribed, false);
    atomic_store(&suspended, false);
    atomic_store(&connection, BLE_HS_CONN_HANDLE_NONE);
}

static int gap_event(struct ble_gap_event *event, void *arg) {
    (void)arg;
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (!event->connect.status) {
            atomic_store(&connection, event->connect.conn_handle);
            ble_gap_security_initiate(event->connect.conn_handle);
        }
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        reset_connection();
        break;
    case BLE_GAP_EVENT_REPEAT_PAIRING: {
        const unsigned started = atomic_load(&re_pair_started);
        const unsigned now = (unsigned)(esp_timer_get_time() / 1000);
        struct ble_gap_conn_desc peer;
        /* An explicit app launch allows a brief, single re-pair of the requesting peer. */
        if (!started || now - started > 90000 ||
            ble_gap_conn_find(event->repeat_pairing.conn_handle, &peer) != 0 ||
            ble_store_util_delete_peer(&peer.peer_id_addr) != 0)
            return BLE_GAP_REPEAT_PAIRING_IGNORE;
        atomic_store(&re_pair_started, 0);
        return BLE_GAP_REPEAT_PAIRING_RETRY;
    }
    case BLE_GAP_EVENT_ENC_CHANGE:
        // Bonded hosts may still cache the HID-only service table.
        if (!event->enc_change.status)
            ble_svc_gatt_changed(1, 0xffff);
        break;
    case BLE_GAP_EVENT_SUBSCRIBE:
        if (event->subscribe.attr_handle == leader_handle)
            atomic_store(&leader_subscribed, event->subscribe.cur_notify);
        if (event->subscribe.attr_handle == report_handle)
            atomic_store(&subscribed, event->subscribe.cur_notify);
        if (event->subscribe.attr_handle == touch_handle)
            atomic_store(&touch_subscribed, event->subscribe.cur_notify);
        break;
    }
    return 0;
}

static void host_task(void *arg) {
    (void)arg;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

static void host_sync(void) { atomic_store(&synced, true); }

static void host_reset(int reason) {
    (void)reason;
    atomic_store(&synced, false);
    reset_connection();
}

void ble_store_config_init(void);

static enum pointer_ble_start_failure start_failure;
static int start_code;

enum pointer_ble_start_failure pointer_ble_start_diagnostic(int *code) {
    *code = start_code;
    return start_failure;
}

bool pointer_ble_start(void) {
    start_failure = POINTER_BLE_START_OK;
    start_code = 0;
    if (!allowed) {
        start_failure = POINTER_BLE_START_DISABLED;
        return false;
    }
    if (!initialized) {
        start_code = nimble_port_init();
        if (start_code != ESP_OK) {
            start_failure = POINTER_BLE_START_INIT;
            return false;
        }
        ble_hs_cfg.sync_cb = host_sync;
        ble_hs_cfg.reset_cb = host_reset;
        ble_hs_cfg.sm_io_cap = BLE_HS_IO_NO_INPUT_OUTPUT;
        ble_hs_cfg.sm_bonding = 1;
        ble_hs_cfg.sm_sc = 1;
        ble_hs_cfg.sm_our_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
        ble_hs_cfg.sm_their_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
        ble_hs_cfg.store_status_cb = ble_store_util_status_rr;
        ble_svc_gap_init();
        ble_svc_gatt_init();
        ble_store_config_init();
        start_code = ble_svc_gap_device_name_set(DEVICE_NAME);
        if (start_code)
            start_failure = POINTER_BLE_START_NAME;
        else if ((start_code = ble_gatts_count_cfg(services)) != 0)
            start_failure = POINTER_BLE_START_GATT_COUNT;
        else if ((start_code = ble_gatts_add_svcs(services)) != 0)
            start_failure = POINTER_BLE_START_GATT_ADD;
        if (start_code) {
            nimble_port_deinit();
            return false;
        }
        nimble_port_freertos_init(host_task);
        initialized = true;
    }
    atomic_store(&re_pair_started, (unsigned)(esp_timer_get_time() / 1000));
    enabled = true;
    return true;
}

void pointer_ble_poll(void) {
    if (!enabled || !atomic_load(&synced) || ble_gap_adv_active() ||
        atomic_load(&connection) != BLE_HS_CONN_HANDLE_NONE)
        return;
    uint8_t addr;
    const ble_uuid16_t hid = BLE_UUID16_INIT(0x1812);
    const struct ble_hs_adv_fields fields = {
        .flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP,
        .name = (const uint8_t *)DEVICE_NAME, .name_len = sizeof DEVICE_NAME - 1,
        .name_is_complete = 1, .uuids16 = &hid, .num_uuids16 = 1,
        .uuids16_is_complete = 1, .appearance = 0x03c2, .appearance_is_present = 1,
    };
    const struct ble_gap_adv_params params = {
        .conn_mode = BLE_GAP_CONN_MODE_UND, .disc_mode = BLE_GAP_DISC_MODE_GEN,
    };
    if (!ble_hs_id_infer_auto(0, &addr) && !ble_gap_adv_set_fields(&fields))
        ble_gap_adv_start(addr, NULL, BLE_HS_FOREVER, &params, gap_event, NULL);
}

static bool link_ready(void) {
    struct ble_gap_conn_desc desc;
    return enabled && !atomic_load(&suspended) &&
           !ble_gap_conn_find(atomic_load(&connection), &desc) && desc.sec_state.encrypted;
}

bool pointer_ble_leader_active(void) {
    return atomic_load(&leader_subscribed) && link_ready();
}

void pointer_ble_leader_sample(uint8_t keys, uint8_t zone) {
    static int64_t last;
    static uint8_t sequence, previous_keys, previous_zone;
    int64_t now = esp_timer_get_time();
    if (now - last < 20000 && previous_keys == keys && previous_zone == zone)
        return;
    int gyro[3], accel[3];
    if (!sensors_read_motion(gyro, accel))
        return;
    // Fits the default ATT payload: version, sequence, buttons, touch zone, raw axes.
    uint8_t frame[16] = {1, sequence++, keys, zone};
    for (int i = 0; i < 3; i++) {
        frame[4 + 2*i] = accel[i] & 255;
        frame[5 + 2*i] = (uint16_t)accel[i] >> 8;
        frame[10 + 2*i] = gyro[i] & 255;
        frame[11 + 2*i] = (uint16_t)gyro[i] >> 8;
    }
    struct os_mbuf *buf = ble_hs_mbuf_from_flat(frame, sizeof frame);
    if (buf && !ble_gatts_notify_custom(atomic_load(&connection), leader_handle, buf)) {
        last = now;
        previous_keys = keys;
        previous_zone = zone;
    }
}

bool pointer_ble_ready(void) { return atomic_load(&subscribed) && link_ready(); }
bool pointer_ble_touch_ready(void) { return atomic_load(&touch_subscribed) && link_ready(); }

bool pointer_ble_send_touch(bool down, uint16_t x, uint16_t y) {
    if (!pointer_ble_touch_ready())
        return false;
    const uint8_t report[] = {down, 0, x & 255, x >> 8, y & 255, y >> 8, down};
    struct os_mbuf *buf = ble_hs_mbuf_from_flat(report, sizeof report);
    return buf && ble_gatts_notify_custom(atomic_load(&connection), touch_handle, buf) == 0;
}

bool pointer_ble_send(uint8_t buttons, int8_t dx, int8_t dy) {
    if (!pointer_ble_ready())
        return false;
    const uint8_t report[] = {buttons, (uint8_t)dx, (uint8_t)dy};
    struct os_mbuf *buf = ble_hs_mbuf_from_flat(report, sizeof report);
    if (!buf || ble_gatts_notify_custom(atomic_load(&connection), report_handle, buf))
        return false;
    atomic_store(&report_buttons, buttons);
    return true;
}

void pointer_ble_stop(void) {
    pointer_ble_send(0, 0, 0);
    enabled = false;
    atomic_store(&re_pair_started, 0);
    if (!atomic_load(&synced))
        return;
    ble_gap_adv_stop();
    unsigned conn = atomic_load(&connection);
    if (conn != BLE_HS_CONN_HANDLE_NONE)
        ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
}

void pointer_ble_settings_init(void) {
    nvs_handle_t handle;
    uint8_t value = 1;
    if (nvs_open("body", NVS_READONLY, &handle) == ESP_OK) {
        nvs_get_u8(handle, "ble_enabled", &value);
        nvs_close(handle);
    }
    allowed = value != 0;
}

bool pointer_ble_allowed(void) { return allowed; }

bool pointer_ble_set_allowed(bool next) {
    if (next == allowed)
        return true;
    nvs_handle_t handle;
    if (nvs_open("body", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    esp_err_t result = nvs_set_u8(handle, "ble_enabled", next);
    if (result == ESP_OK)
        result = nvs_commit(handle);
    nvs_close(handle);
    if (result != ESP_OK)
        return false;
    allowed = next;
    if (!allowed && initialized) {
        pointer_ble_stop();
        if (nimble_port_stop() != 0 || nimble_port_deinit() != ESP_OK)
            return false;
        initialized = false;
        atomic_store(&synced, false);
        reset_connection();
    }
    return true;
}

const char *pointer_ble_status(void) {
    if (!allowed)
        return initialized ? "OFF / CHECK RADIO" : "OFF";
    if (!enabled)
        return "ON / IDLE";
    if (atomic_load(&connection) != BLE_HS_CONN_HANDLE_NONE)
        return "CONNECTED";
    return atomic_load(&synced) && ble_gap_adv_active() ? "ADVERTISING" : "STARTING";
}
