#include "peripherals.h"
#include "network.h"
#include "vision.h"

#include <fcntl.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "bsp_audio.h"
#include "bsp_battery.h"
#include "bsp_display.h"
#include "bsp_io_expander.h"
#include "bsp_pins.h"
#include "bsp_sdcard.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_sleep.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "led_strip.h"
#include "freertos/semphr.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs.h"
#include "nvs_flash.h"

enum { BATTERY = 1, BACKLIGHT, RGB, RTC, SD, GROVE, GPIO, WIFI, BLE, RTC_SET, GROVE_SCAN, WIFI_CONFIGURE, WIFI_RECONNECT, RTC_WAKE, RTC_WAKE_STATUS, VISION_WATCH, BLE_ADVERTISE, WIFI_LINK_STATUS, VOLUME, SETTINGS };
enum { IDLE, RUNNING, READY };
#define RTC_I2C_ADDR 0x51

static TaskHandle_t worker;
static atomic_int state;
static uint8_t command_data[144];
static size_t command_size;
static uint8_t response[192];
static size_t result_size;
static esp_err_t result;
static led_strip_handle_t rgb;
static i2c_master_dev_handle_t rtc;
static uint16_t sleep_seconds;
static RTC_DATA_ATTR uint32_t wake_ticket;

static _Atomic uint8_t volume = 50;
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
static atomic_int visible_volume = 50;
static atomic_int volume_steps;
static atomic_int brightness_steps;
static atomic_bool recording_light;
#endif
static _Atomic uint8_t brightness = 100;

int watcher_display_brightness(void) { return brightness; }

static esp_err_t set_setting(_Atomic uint8_t *current, uint8_t value, const char *key,
                             esp_err_t (*apply)(int))
{
    esp_err_t error = apply(value);
    if (error != ESP_OK || *current == value)
        return error;
    *current = value;
    nvs_handle_t store;
    error = nvs_open("watcher-ui", NVS_READWRITE, &store);
    if (error != ESP_OK)
        return error;
    error = nvs_set_u8(store, key, value);
    if (error == ESP_OK)
        error = nvs_commit(store);
    nvs_close(store);
    return error;
}

static esp_err_t set_volume(uint8_t value)
{
    esp_err_t error = set_setting(&volume, value, "volume", bsp_audio_set_volume);
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    atomic_store(&visible_volume, volume);
#endif
    return error;
}

#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
void watcher_volume_turn(int delta)
{
    if (worker) {
        atomic_fetch_add(&volume_steps, delta);
        xTaskNotifyGive(worker);
    }
}

void watcher_brightness_turn(int delta)
{
    if (worker) {
        atomic_fetch_add(&brightness_steps, delta);
        xTaskNotifyGive(worker);
    }
}

int watcher_volume_level(void)
{
    return atomic_load(&visible_volume);
}
#endif

static uint8_t requested_rgb[3];

static esp_err_t write_rgb(uint8_t red, uint8_t green, uint8_t blue)
{
    if (!rgb) {
        const led_strip_config_t config = {.strip_gpio_num = BSP_PIN_RGB_LED, .max_leds = 1,
                                           .led_model = LED_MODEL_WS2812};
        const led_strip_rmt_config_t rmt = {.resolution_hz = 10 * 1000 * 1000};
        esp_err_t error = led_strip_new_rmt_device(&config, &rmt, &rgb);
        if (error != ESP_OK)
            return error;
    }
    esp_err_t error = led_strip_set_pixel(rgb, 0, red, green, blue);
    return error == ESP_OK ? led_strip_refresh(rgb) : error;
}

#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
void watcher_recording_light(bool active)
{
    if (worker) {
        atomic_store(&recording_light, active);
        xTaskNotifyGive(worker);
    }
}
#endif

static void load_settings(void)
{
    nvs_handle_t store;
    if (nvs_flash_init() != ESP_OK || nvs_open("watcher-ui", NVS_READONLY, &store) != ESP_OK)
        return;
    uint8_t value;
    if (nvs_get_u8(store, "volume", &value) == ESP_OK && value <= 100 &&
        bsp_audio_set_volume(value) == ESP_OK)
        volume = value;
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    atomic_store(&visible_volume, volume);
#endif
    if (nvs_get_u8(store, "brightness", &value) == ESP_OK && value <= 100 &&
        bsp_display_set_brightness(value) == ESP_OK)
        brightness = value;
    nvs_close(store);
}

static esp_err_t ensure_rtc(void)
{
    if (!rtc) {
        i2c_master_bus_handle_t bus;
        esp_err_t error = bsp_i2c0_get_bus(&bus);
        if (error != ESP_OK)
            return error;
        const i2c_device_config_t config = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = RTC_I2C_ADDR,
            .scl_speed_hz = BSP_I2C_FREQ_HZ,
        };
        error = i2c_master_bus_add_device(bus, &config, &rtc);
        if (error != ESP_OK)
            return error;
    }
    return ESP_OK;
}

static bool reserved_i2c(uint8_t address)
{
    return address == 0x13 || address == 0x14 || address == 0x18 ||
           address == 0x21 || address == RTC_I2C_ADDR;
}

static esp_err_t grove_bus(i2c_master_bus_handle_t *bus)
{
    esp_err_t error = bsp_io_expander_set_level(BSP_EXP_PIN_PWR_GROVE, 1);
    if (error == ESP_OK)
        error = bsp_io_expander_set_direction(BSP_EXP_PIN_PWR_GROVE, 1);
    if (error != ESP_OK)
        return error;
    vTaskDelay(pdMS_TO_TICKS(30));
    return bsp_i2c0_get_bus(bus);
}

static esp_err_t sd_selftest(void)
{
    char path[40];
    snprintf(path, sizeof path, "/watchsd/B%07lx.TMP", (unsigned long)(esp_random() & 0xfffffff));
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (fd < 0)
        return ESP_FAIL;
    const char marker[] = "body Watcher microSD";
    ssize_t written = write(fd, marker, sizeof marker);
    int closed = close(fd);
    char readback[sizeof marker];
    fd = open(path, O_RDONLY);
    ssize_t read_count = fd >= 0 ? read(fd, readback, sizeof readback) : -1;
    if (fd >= 0)
        close(fd);
    int removed = unlink(path);
    return written == sizeof marker && closed == 0 && read_count == sizeof marker &&
           memcmp(marker, readback, sizeof marker) == 0 && removed == 0 ? ESP_OK : ESP_FAIL;
}

static esp_err_t grove(uint8_t address, uint8_t reg, uint8_t count, uint8_t *out)
{
    if (address < 8 || address > 0x77 || !count || count > 32 || reserved_i2c(address))
        return ESP_ERR_INVALID_ARG;
    i2c_master_bus_handle_t bus;
    esp_err_t error = grove_bus(&bus);
    if (error != ESP_OK)
        return error;
    const i2c_device_config_t config = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = address,
        .scl_speed_hz = 100000,
    };
    i2c_master_dev_handle_t device;
    error = i2c_master_bus_add_device(bus, &config, &device);
    if (error != ESP_OK)
        return error;
    error = i2c_master_transmit_receive(device, &reg, 1, out, count, 100);
    esp_err_t close_error = i2c_master_bus_rm_device(device);
    return error == ESP_OK ? close_error : error;
}

static esp_err_t wifi_scan(uint8_t *out, size_t *length)
{
    bool connected = watcher_network_configured();
    static bool initialized;
    if (!initialized && !connected) {
        esp_err_t error = esp_netif_init();
        if (error != ESP_OK && error != ESP_ERR_INVALID_STATE)
            return error;
        error = esp_event_loop_create_default();
        if (error != ESP_OK && error != ESP_ERR_INVALID_STATE)
            return error;
        wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
        config.nvs_enable = false;
        error = esp_wifi_init(&config);
        if (error != ESP_OK)
            return error;
        initialized = true;
    }
    esp_err_t error = ESP_OK;
    if (!connected) {
        error = esp_wifi_set_mode(WIFI_MODE_STA);
        if (error == ESP_OK)
            error = esp_wifi_start();
    }
    if (error != ESP_OK)
        return error;
    const wifi_scan_config_t config = {
        .scan_type = WIFI_SCAN_TYPE_PASSIVE, .scan_time.passive = 90,
    };
    error = esp_wifi_scan_start(&config, true);
    if (error == ESP_OK) {
        wifi_ap_record_t records[4];
        uint16_t count = 4;
        error = esp_wifi_scan_get_ap_records(&count, records);
        if (error == ESP_OK) {
            out[0] = count;
            for (uint16_t i = 0; i < count; ++i) {
                out[1 + i * 35] = records[i].primary;
                out[2 + i * 35] = records[i].rssi;
                memcpy(out + 3 + i * 35, records[i].ssid, 33);
            }
            *length = 1 + count * 35;
        }
    }
    esp_wifi_clear_ap_list();
    if (!connected) {
        esp_wifi_stop();
        esp_wifi_deinit();
        initialized = false;
    }
    return error;
}

static SemaphoreHandle_t ble_sync;
static portMUX_TYPE ble_lock = portMUX_INITIALIZER_UNLOCKED;
static uint8_t ble_count;
static int8_t ble_rssi;
static ble_addr_t ble_peers[32];

static atomic_int ble_wheel;
static atomic_bool ble_button;
static atomic_bool ble_advertising;
static uint16_t ble_input_handle;
static uint8_t own_ble_addr;
static const ble_uuid128_t service_uuid = BLE_UUID128_INIT(
    0xa1,0x6e,0x9c,0x70,0x69,0x23,0x44,0x4d,0xbd,0x5b,0x51,0xe2,0x10,0x43,0xea,0x41);
static const ble_uuid128_t input_uuid = BLE_UUID128_INIT(
    0xa2,0x6e,0x9c,0x70,0x69,0x23,0x44,0x4d,0xbd,0x5b,0x51,0xe2,0x10,0x43,0xea,0x41);

static int ble_input_access(uint16_t connection, uint16_t attribute,
                            struct ble_gatt_access_ctxt *ctx, void *arg)
{
    uint32_t wheel = (uint32_t)atomic_load(&ble_wheel);
    uint8_t payload[] = {1, atomic_load(&ble_button), wheel, wheel >> 8,
                         wheel >> 16, wheel >> 24, watcher_network_online()};
    return os_mbuf_append(ctx->om, payload, sizeof payload) ? BLE_ATT_ERR_INSUFFICIENT_RES : 0;
}

static const struct ble_gatt_chr_def ble_characteristics[] = {
    {.uuid = &input_uuid.u, .access_cb = ble_input_access, .val_handle = &ble_input_handle,
     .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_NOTIFY},
    {0},
};

static const struct ble_gatt_svc_def ble_services[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = &service_uuid.u, .characteristics = ble_characteristics},
    {0},
};

void watcher_ble_input(int delta, bool pressed)
{
    atomic_fetch_add(&ble_wheel, delta);
    atomic_store(&ble_button, pressed);
    if (atomic_load(&ble_advertising) && ble_input_handle)
        ble_gatts_chr_updated(ble_input_handle);
}

static int advertise(void);

static int ble_connection_event(struct ble_gap_event *event, void *arg)
{
    if ((event->type == BLE_GAP_EVENT_DISCONNECT ||
         (event->type == BLE_GAP_EVENT_CONNECT && event->connect.status != 0)) &&
        atomic_load(&ble_advertising))
        advertise();
    return 0;
}

static int advertise(void)
{
    static const char name[] = "BODY-WATCHER";
    const struct ble_hs_adv_fields fields = {
        .flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP,
        .uuids128 = &service_uuid, .num_uuids128 = 1, .uuids128_is_complete = 1,
    };
    const struct ble_hs_adv_fields response = {
        .name = (const uint8_t *)name, .name_len = sizeof name - 1, .name_is_complete = 1,
    };
    int rc = ble_gap_adv_set_fields(&fields);
    if (rc == 0)
        rc = ble_gap_adv_rsp_set_fields(&response);
    const struct ble_gap_adv_params params = {
        .conn_mode = BLE_GAP_CONN_MODE_UND, .disc_mode = BLE_GAP_DISC_MODE_GEN,
    };
    if (rc == 0)
        rc = ble_gap_adv_start(own_ble_addr, NULL, BLE_HS_FOREVER, &params, ble_connection_event, NULL);
    return rc;
}

static void ble_host(void *arg)
{
    nimble_port_run();
    nimble_port_freertos_deinit();
}

static void ble_synchronized(void)
{
    if (ble_hs_util_ensure_addr(0) == 0)
        xSemaphoreGive(ble_sync);
}

static int ble_event(struct ble_gap_event *event, void *arg)
{
    if (event->type != BLE_GAP_EVENT_DISC)
        return 0;
    const ble_addr_t *peer = &event->disc.addr;
    portENTER_CRITICAL(&ble_lock);
    if (event->disc.rssi > ble_rssi)
        ble_rssi = event->disc.rssi;
    uint8_t index = 0;
    while (index < ble_count && ble_addr_cmp(peer, &ble_peers[index]) != 0)
        ++index;
    if (index == ble_count && ble_count < sizeof ble_peers / sizeof ble_peers[0])
        ble_peers[ble_count++] = *peer;
    portEXIT_CRITICAL(&ble_lock);
    return 0;
}

static esp_err_t ble_initialize(void)
{
    static bool initialized;
    if (!initialized) {
        esp_err_t error = nvs_flash_init();
        if (error != ESP_OK)
            return error;
        if (!ble_sync)
            ble_sync = xSemaphoreCreateBinary();
        if (!ble_sync)
            return ESP_ERR_NO_MEM;
        error = nimble_port_init();
        if (error != ESP_OK)
            return error;
        ble_svc_gap_init();
        ble_svc_gatt_init();
        if (ble_gatts_count_cfg(ble_services) || ble_gatts_add_svcs(ble_services))
            return ESP_FAIL;
        ble_hs_cfg.sync_cb = ble_synchronized;
        nimble_port_freertos_init(ble_host);
        initialized = true;
    }
    if (!ble_hs_synced() && xSemaphoreTake(ble_sync, pdMS_TO_TICKS(4000)) != pdTRUE)
        return 0x7910;

    return ble_hs_id_infer_auto(0, &own_ble_addr) == 0 ? ESP_OK : ESP_FAIL;
}

static esp_err_t ble_scan(uint8_t *out)
{
    esp_err_t error = ble_initialize();
    if (error != ESP_OK)
        return error;
    const struct ble_gap_disc_params params = {
        .itvl = 96, .window = 48, .passive = 1, .filter_duplicates = 1,
    };
    ble_count = 0;
    ble_rssi = INT8_MIN;
    if (ble_gap_disc(own_ble_addr, BLE_HS_FOREVER, &params, ble_event, NULL) != 0)
        return 0x7911;
    vTaskDelay(pdMS_TO_TICKS(1350));
    if (ble_gap_disc_cancel() != 0)
        return 0x7912;
    portENTER_CRITICAL(&ble_lock);
    out[0] = ble_count;
    out[1] = ble_rssi;
    portEXIT_CRITICAL(&ble_lock);
    return ESP_OK;
}

static esp_err_t run(void)
{
    uint8_t *out = response + 6;
    result_size = 0;
    uint8_t op = command_data[3];
    const uint8_t *params = command_data + 4;
    size_t count = command_size - 4;
    if (op == BATTERY && !count) {
        esp_err_t error = bsp_battery_init();
        if (error != ESP_OK)
            return error;
        bool present = bsp_battery_is_present();
        uint16_t voltage = 0;
        if (present)
            error = bsp_battery_get_voltage_mv(&voltage);
        out[0] = present;
        out[1] = voltage;
        out[2] = voltage >> 8;
        result_size = 3;
        return error;
    }
    if (op == BACKLIGHT && count == 1 && params[0] <= 100) {
        if (params[0] == 0) {
            esp_err_t error = bsp_display_set_brightness(0);
            if (error == ESP_OK)
                brightness = 0;
            return error;
        }
        return set_setting(&brightness, params[0], "brightness", bsp_display_set_brightness);
    }
    if (op == VOLUME && count == 1 && params[0] <= 100)
        return set_volume(params[0]);
    if (op == SETTINGS && !count) {
        out[0] = volume;
        out[1] = brightness;
        result_size = 2;
        return ESP_OK;
    }
    if (op == RGB && count == 3) {
        memcpy(requested_rgb, params, sizeof requested_rgb);
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
        if (atomic_load(&recording_light))
            return ESP_OK;
#endif
        return write_rgb(params[0], params[1], params[2]);
    }
    if (op == RTC && !count) {
        esp_err_t error = ensure_rtc();
        uint8_t reg = 2;
        result_size = 7;
        return error == ESP_OK ? i2c_master_transmit_receive(rtc, &reg, 1, out, 7, 100) : error;
    }
    if (op == RTC_SET && count == 7) {
        esp_err_t error = ensure_rtc();
        uint8_t data[8] = {2};
        memcpy(data + 1, params, 7);
        return error == ESP_OK ? i2c_master_transmit(rtc, data, sizeof data, 100) : error;
    }
    if (op == SD && count <= 1) {
        bool inserted = false;
        esp_err_t error = bsp_sdcard_is_inserted(&inserted);
        if (error != ESP_OK)
            return error;
        out[0] = inserted;
        result_size = 1;
        if (!inserted || !count || !params[0])
            return ESP_OK;
        sdmmc_card_t *card = NULL;
        error = bsp_sdcard_init("/watchsd", &card);
        if (error != ESP_OK)
            return error;
        uint32_t sectors = card->csd.capacity;
        for (int i = 0; i < 4; i++)
            out[i + 1] = sectors >> (i * 8);
        result_size = 5;
        if (params[0] == 2)
            error = sd_selftest();
        esp_err_t unmount = bsp_sdcard_deinit("/watchsd");
        return error == ESP_OK ? unmount : error;
    }
    if (op == GROVE_SCAN && !count) {
        i2c_master_bus_handle_t bus;
        esp_err_t error = grove_bus(&bus);
        if (error != ESP_OK)
            return error;
        for (uint8_t address = 8; address <= 0x77; ++address)
            if (!reserved_i2c(address) && i2c_master_probe(bus, address, 5) == ESP_OK)
                out[result_size++] = address;
        return ESP_OK;
    }
    if (op == GROVE && count == 3) {
        result_size = params[2];
        return grove(params[0], params[1], params[2], out);
    }
    if (op == GPIO && count == 1 && (params[0] == 19 || params[0] == 20)) {
        gpio_num_t pin = params[0];
        gpio_config_t config = {.pin_bit_mask = 1ULL << pin, .mode = GPIO_MODE_INPUT};
        esp_err_t error = gpio_config(&config);
        if (error == ESP_OK) {
            out[0] = gpio_get_level(pin);
            result_size = 1;
        }
        return error;
    }
    if (op == VISION_WATCH && count == 3) {
        uint16_t interval = params[0] | (params[1] << 8);
        if ((interval && (interval < 10 || interval > 3600)) || params[2] > 1)
            return ESP_ERR_INVALID_ARG;
        return ESP_OK;
    }
    if (op == RTC_WAKE && count == 2) {
        if (watcher_vision_maintenance())
            return ESP_ERR_INVALID_STATE;
        uint16_t seconds = params[0] | (params[1] << 8);
        if (seconds < 5 || seconds > 3600)
            return ESP_ERR_INVALID_ARG;
        esp_err_t error = esp_sleep_enable_timer_wakeup((uint64_t)seconds * 1000000);
        if (error == ESP_OK) {
            sleep_seconds = seconds;
            ++wake_ticket;
        }
        return error;
    }
    if (op == RTC_WAKE_STATUS && !count) {
        out[0] = esp_sleep_get_wakeup_cause();
        out[1] = esp_reset_reason();
        for (int i = 0; i < 4; ++i)
            out[2 + i] = wake_ticket >> (i * 8);
        result_size = 6;
        return ESP_OK;
    }
    if (op == WIFI_LINK_STATUS && !count) {
        watcher_network_status(out);
        result_size = 6;
        return ESP_OK;
    }
    if (op == WIFI_CONFIGURE)
        return watcher_network_configure(params, count);
    if (op == WIFI_RECONNECT && !count && watcher_network_configured())
        return ESP_OK;
    if (op == WIFI && !count)
        return wifi_scan(out, &result_size);
    if (op == BLE_ADVERTISE && count == 1) {
        esp_err_t error = ble_initialize();
        if (error != ESP_OK)
            return error;
        bool enabled = params[0] != 0;
        bool previous = atomic_exchange(&ble_advertising, enabled);
        if (previous == enabled)
            return ESP_OK;
        int rc = enabled ? advertise() : ble_gap_adv_stop();
        if (rc != 0 && rc != BLE_HS_EALREADY) {
            atomic_store(&ble_advertising, previous);
            return ESP_FAIL;
        }
        return ESP_OK;
    }
    if (op == BLE && !count) {
        result_size = 2;
        return ble_scan(out);
    }
    return ESP_ERR_INVALID_ARG;
}

static void run_pending(void *arg)
{
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
    bool showing_recording = false;
#endif
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        if (atomic_load(&state) == RUNNING) {
            result = run();
            atomic_store(&state, READY);
        }
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
        bool light = atomic_load(&recording_light);
        if (light != showing_recording) {
            esp_err_t error = light ? write_rgb(28, 0, 0) :
                write_rgb(requested_rgb[0], requested_rgb[1], requested_rgb[2]);
            if (error == ESP_OK)
                showing_recording = light;
        }
        int steps = atomic_exchange(&volume_steps, 0);
        if (steps) {
            int64_t next = volume + (int64_t)steps * 5;
            set_volume(next < 0 ? 0 : next > 100 ? 100 : next);
        }
        steps = atomic_exchange(&brightness_steps, 0);
        if (steps) {
            int64_t next = brightness + (int64_t)steps * 5;
            set_setting(&brightness, next < 10 ? 10 : next > 100 ? 100 : next,
                        "brightness", bsp_display_set_brightness);
        }
#endif
    }
}

bool watcher_peripherals_start(void)
{
    load_settings();
    return xTaskCreate(run_pending, "watcher_periph", 5120, NULL, 4, &worker) == pdPASS;
}

int watcher_peripheral_command(const body_session_cfg_t *session, const body_frame_t *frame)
{
    if (!worker || atomic_load(&state) != IDLE || frame->length < 4 ||
        frame->length > sizeof command_data)
        return 0;
    memcpy(command_data, frame->payload, frame->length);
    command_size = frame->length;
    atomic_store(&state, RUNNING);
    xTaskNotifyGive(worker);
    return 0;
}

int watcher_peripheral_pump(const body_session_cfg_t *session)
{
    if (atomic_load(&state) != READY)
        return 0;
    memcpy(response, command_data, 4);
    response[4] = result;
    response[5] = result >> 8;
    int status = body_session_send(session, BODY_FTYPE_EVENT, response,
                                   6 + (result == ESP_OK ? result_size : 0));
    atomic_store(&state, IDLE);
    if (status == 0 && result == ESP_OK && response[3] == RTC_WAKE && sleep_seconds) {
        // Flush the acknowledgement before shutting down the radio and display.
        vTaskDelay(pdMS_TO_TICKS(220));
        bsp_display_set_brightness(0);
        if (watcher_network_configured())
            esp_wifi_stop();
        esp_sleep_enable_timer_wakeup((uint64_t)sleep_seconds * 1000000);
        esp_deep_sleep_start();
    }
    if (status == 0 && result == ESP_OK && response[3] == VISION_WATCH)
        watcher_vision_watch(command_data[4] | (command_data[5] << 8), command_data[6]);
    if (status == 0 && result == ESP_OK && response[3] == WIFI_RECONNECT)
        watcher_network_reconnect();
    return status;
}
