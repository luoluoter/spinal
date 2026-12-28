#include "sticky_board.h"

#include <cstdio>
#include <cstring>
#include <ctime>
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/i2s_pdm.h"
#include "driver/ledc.h"
#include "driver/spi_master.h"
#include "esp_event.h"
#include "esp_heap_caps.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_vfs_fat.h"
#include "esp_wifi.h"
#include "sdmmc_cmd.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "bq27220.h"
#include "gt911.h"
#include "pcf8563.h"
#include "epaper_panel.h"
#include "pin_config.h"
#include "sticky_cards_abi.h"

static i2c_master_bus_handle_t sensors, touch_bus;
static i2c_master_dev_handle_t gauge, rtc, sht, imu;
static GT911 touch;
static bool touch_ready, spi_ready;
static seeed_epaper_panel_handle_t panel;
static i2s_chan_handle_t mic;
static uint8_t *panel_mono;
static int64_t tone_end;
static bool buzzer_ready;

static void pin_output(int pin, int value)
{
    gpio_set_level((gpio_num_t)pin, value);
    gpio_set_direction((gpio_num_t)pin, GPIO_MODE_OUTPUT);
}

static void bus_setup(i2c_master_bus_handle_t *bus, i2c_port_num_t port, int sda, int scl)
{
    i2c_master_bus_config_t cfg = {};
    cfg.i2c_port = port;
    cfg.sda_io_num = (gpio_num_t)sda;
    cfg.scl_io_num = (gpio_num_t)scl;
    cfg.clk_source = I2C_CLK_SRC_DEFAULT;
    cfg.glitch_ignore_cnt = 7;
    cfg.flags.enable_internal_pullup = true;
    i2c_new_master_bus(&cfg, bus);
}

static void sensor(i2c_master_dev_handle_t *dev, unsigned address)
{
    if (!sensors || i2c_master_probe(sensors, address, 40) != ESP_OK)
        return;
    i2c_device_config_t cfg = {};
    cfg.dev_addr_length = I2C_ADDR_BIT_LEN_7;
    cfg.device_address = address;
    cfg.scl_speed_hz = 100000;
    i2c_master_bus_add_device(sensors, &cfg, dev);
}

static bool reg_read(i2c_master_dev_handle_t dev, uint8_t reg, uint8_t *data, size_t size)
{
    return dev && i2c_master_transmit_receive(dev, &reg, 1, data, size, 40) == ESP_OK;
}

static uint8_t crc8(const uint8_t *bytes)
{
    uint8_t crc = 0xff;
    for (unsigned i = 0; i < 2; ++i) {
        crc ^= bytes[i];
        for (unsigned b = 0; b < 8; ++b)
            crc = (uint8_t)((crc << 1) ^ (crc & 0x80 ? 0x31 : 0));
    }
    return crc;
}

static bool environment(int *centi_c, int *centi_rh)
{
    uint8_t cmd = 0xfd, data[6];
    if (!sht || i2c_master_transmit(sht, &cmd, 1, 30) != ESP_OK)
        return false;
    vTaskDelay(pdMS_TO_TICKS(15));
    if (i2c_master_receive(sht, data, sizeof data, 40) != ESP_OK ||
        crc8(data) != data[2] || crc8(data + 3) != data[5])
        return false;
    *centi_c = -4500 + 17500 * ((data[0] << 8) | data[1]) / 65535;
    int rh = -600 + 12500 * ((data[3] << 8) | data[4]) / 65535;
    *centi_rh = rh < 0 ? 0 : rh > 10000 ? 10000 : rh;
    return true;
}

void sticky_board_init(void)
{
    pin_output(PIN_POWER_HOLD, 1);
    pin_output(PIN_POWER_LOCK, 1);
    pin_output(PIN_SD_CS, 1);
    pin_output(PIN_SD_EN, 1);
    pin_output(PIN_EPD_CS, 1);
    pin_output(PIN_EPD_EN, 1);
    pin_output(PIN_BAT_CHG_EN, 0);
    pin_output(PIN_TOUCH_EN, 1);
    pin_output(PIN_MIC_EN, 0);
    const int inputs[] = {PIN_BTN_UP, PIN_BTN_DOWN, PIN_BTN_OK, PIN_CHARGE_STATE,
                          PIN_EXTERNAL_POWER, PIN_SD_DETECT};
    for (int pin : inputs) {
        gpio_set_direction((gpio_num_t)pin, GPIO_MODE_INPUT);
        gpio_set_pull_mode((gpio_num_t)pin, GPIO_PULLUP_ONLY);
    }
    vTaskDelay(pdMS_TO_TICKS(100));
    gpio_install_isr_service(0);
    bus_setup(&sensors, I2C_NUM_1, PIN_SENSOR_SDA, PIN_SENSOR_SCL);
    bus_setup(&touch_bus, I2C_NUM_0, PIN_TOUCH_SDA, PIN_TOUCH_SCL);
    sensor(&gauge, BQ27220_I2C_ADDR);
    sensor(&rtc, PCF8563_I2C_ADDR);
    sensor(&sht, SHT40_I2C_ADDR);
    sensor(&imu, LSM6DS3_I2C_ADDR);
    uint8_t id;
    if (reg_read(imu, 0x0f, &id, 1) && (id == 0x69 || id == 0x6a)) {
        uint8_t accel[] = {0x10, 0x40}, gyro[] = {0x11, 0x40};
        i2c_master_transmit(imu, accel, sizeof accel, 40);
        i2c_master_transmit(imu, gyro, sizeof gyro, 40);
    }
    touch_ready = touch_bus && touch.begin(PIN_TOUCH_INT, PIN_TOUCH_RST, 800, 480, touch_bus);

    spi_bus_config_t bus = {};
    bus.mosi_io_num = PIN_EPD_MOSI;
    bus.miso_io_num = PIN_EPD_MISO;
    bus.sclk_io_num = PIN_EPD_CLK;
    bus.quadwp_io_num = bus.quadhd_io_num = -1;
    bus.data4_io_num = bus.data5_io_num = bus.data6_io_num = bus.data7_io_num = -1;
    bus.max_transfer_sz = 48000;
    spi_ready = spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO) == ESP_OK;
    if (!spi_ready)
        return;
    spi_device_interface_config_t spi = {};
    spi.clock_speed_hz = 10000000;
    spi.spics_io_num = PIN_EPD_CS;
    spi.flags = SPI_DEVICE_HALFDUPLEX | SPI_DEVICE_3WIRE;
    spi.queue_size = 4;
    seeed_epaper_panel_config_t cfg = {};
    if (spi_bus_add_device(SPI2_HOST, &spi, &cfg.spi_handle) != ESP_OK)
        return;
    cfg.pin_cs = (gpio_num_t)PIN_EPD_CS;
    cfg.pin_dc = (gpio_num_t)PIN_EPD_DC;
    cfg.pin_rst = (gpio_num_t)PIN_EPD_RST;
    cfg.pin_busy = (gpio_num_t)PIN_EPD_BUSY;
    cfg.pin_enable = GPIO_NUM_NC;
    cfg.busy_timeout_ms = 12000;
    cfg.reset_low_ms = 20;
    cfg.reset_high_ms = 10;
    cfg.busy_level_valid = true;
    cfg.enable_level_valid = true;
    cfg.enable_level = 1;
    cfg.mirror_x = true;
    if (seeed_epaper_new_panel(SEEED_EPAPER_PANEL_SSD1677, &cfg, &panel) == ESP_OK)
        panel_mono = (uint8_t *)heap_caps_malloc(48000, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}

bool sticky_present(const uint8_t *mono, bool full)
{
    if (!panel || !panel_mono)
        return false;
    // The vendor display profile uses a 180-degree logical-to-panel mapping.
    for (unsigned i = 0; i < 48000; ++i) {
        uint8_t v = mono[47999 - i];
        v = (uint8_t)((v >> 4) | (v << 4));
        v = (uint8_t)(((v & 0xcc) >> 2) | ((v & 0x33) << 2));
        panel_mono[i] = (uint8_t)(((v & 0xaa) >> 1) | ((v & 0x55) << 1));
    }
    int t, h;
    if (environment(&t, &h))
        seeed_epaper_panel_set_external_temperature(panel, t / 100.0f);
    const seeed_epaper_area_t screen = {0, 0, STICKY_WIDTH, STICKY_HEIGHT};
    return seeed_epaper_panel_refresh_area(panel, &screen, panel_mono, STICKY_WIDTH / 8,
        SEEED_EPAPER_PIXEL_FORMAT_MONO1_MSB, full ? SEEED_EPAPER_REFRESH_FULL : SEEED_EPAPER_REFRESH_PARTIAL) == ESP_OK;
}

int sticky_input(uint16_t *x, uint16_t *y, uint8_t *pressed)
{
    if (tone_end && esp_timer_get_time() >= tone_end) {
        ledc_stop(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, 0);
        tone_end = 0;
    }
    const int pins[] = {PIN_BTN_UP, PIN_BTN_DOWN, PIN_BTN_OK};
    *pressed = 0;
    for (unsigned i = 0; i < 3; ++i)
        if (!gpio_get_level((gpio_num_t)pins[i]))
            *pressed |= 1u << i;
    if (!touch_ready)
        return -1;
    GTPoint points[GT911::kMaxTouchPoints] = {};
    int count = touch.read_points(points, GT911::kMaxTouchPoints);
    if (count <= 0)
        return count;
    unsigned raw_x = points[0].x > 800 ? 800 : points[0].x;
    unsigned raw_y = points[0].y > 480 ? 480 : points[0].y;
    *x = 799 - ((raw_y * 799 + 240) / 480);
    *y = 479 - ((raw_x * 479 + 400) / 800);
    return count;
}

bool sticky_tone(unsigned hz, unsigned ms)
{
    if (hz < 200 || hz > 5000 || !ms || ms > 1200)
        return false;
    if (!buzzer_ready) {
        ledc_timer_config_t timer = {};
        timer.speed_mode = LEDC_LOW_SPEED_MODE;
        timer.duty_resolution = LEDC_TIMER_8_BIT;
        timer.timer_num = LEDC_TIMER_0;
        timer.freq_hz = hz;
        timer.clk_cfg = LEDC_AUTO_CLK;
        ledc_channel_config_t channel = {};
        channel.gpio_num = PIN_BUZZER;
        channel.speed_mode = LEDC_LOW_SPEED_MODE;
        channel.channel = LEDC_CHANNEL_0;
        channel.timer_sel = LEDC_TIMER_0;
        buzzer_ready = ledc_timer_config(&timer) == ESP_OK && ledc_channel_config(&channel) == ESP_OK;
    }
    if (!buzzer_ready || ledc_set_freq(LEDC_LOW_SPEED_MODE, LEDC_TIMER_0, hz) != ESP_OK)
        return false;
    if (ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, 128) != ESP_OK ||
        ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0) != ESP_OK)
        return false;
    tone_end = esp_timer_get_time() + ms * 1000;
    return true;
}

bool sticky_mic_enable(bool enable)
{
    if (!enable) {
        if (mic) {
            i2s_channel_disable(mic);
            i2s_del_channel(mic);
            mic = nullptr;
        }
        gpio_set_level((gpio_num_t)PIN_MIC_EN, 0);
        return true;
    }
    if (mic)
        return true;
    gpio_set_level((gpio_num_t)PIN_MIC_EN, 1);
    i2s_chan_config_t channel = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    i2s_pdm_rx_config_t pdm = {};
    pdm.clk_cfg = I2S_PDM_RX_CLK_DEFAULT_CONFIG(16000);
    pdm.slot_cfg = I2S_PDM_RX_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO);
    pdm.gpio_cfg.clk = (gpio_num_t)PIN_MIC_CLK;
    pdm.gpio_cfg.din = (gpio_num_t)PIN_MIC_DATA;
    if (i2s_new_channel(&channel, nullptr, &mic) != ESP_OK ||
        i2s_channel_init_pdm_rx_mode(mic, &pdm) != ESP_OK || i2s_channel_enable(mic) != ESP_OK) {
        sticky_mic_enable(false);
        return false;
    }
    return true;
}

size_t sticky_mic_read(int16_t *samples, size_t count)
{
    size_t bytes = 0;
    if (mic)
        i2s_channel_read(mic, samples, count * sizeof *samples, &bytes, 2);
    return bytes;
}

uint32_t sticky_sd_capacity(void)
{
    if (!spi_ready || gpio_get_level((gpio_num_t)PIN_SD_DETECT))
        return 0;
    sdmmc_host_t host = SDSPI_HOST_DEFAULT();
    host.slot = SPI2_HOST;
    sdspi_device_config_t slot = SDSPI_DEVICE_CONFIG_DEFAULT();
    slot.gpio_cs = (gpio_num_t)PIN_SD_CS;
    slot.host_id = SPI2_HOST;
    esp_vfs_fat_sdmmc_mount_config_t config = {};
    config.max_files = 1;
    sdmmc_card_t *card = nullptr;
    if (esp_vfs_fat_sdspi_mount("/sdcard", &host, &slot, &config, &card) != ESP_OK)
        return 0;
    uint32_t sectors = card->csd.capacity;
    esp_vfs_fat_sdcard_unmount("/sdcard", card);
    return sectors;
}

unsigned sticky_wifi_count(void)
{
    static bool started;
    if (!started) {
        wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
        if (esp_netif_init() != ESP_OK || esp_event_loop_create_default() != ESP_OK ||
            esp_wifi_init(&cfg) != ESP_OK || esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK ||
            esp_wifi_set_mode(WIFI_MODE_STA) != ESP_OK || esp_wifi_start() != ESP_OK)
            return UINT32_MAX;
        started = true;
    }
    uint16_t count;
    wifi_scan_config_t scan = {};
    scan.scan_type = WIFI_SCAN_TYPE_PASSIVE;
    if (esp_wifi_scan_start(&scan, true) != ESP_OK || esp_wifi_scan_get_ap_num(&count) != ESP_OK)
        return UINT32_MAX;
    esp_wifi_clear_ap_list();
    return count;
}

bool sticky_set_rtc(uint32_t epoch)
{
    time_t seconds = epoch;
    std::tm utc = {};
    return rtc && gmtime_r(&seconds, &utc) && utc.tm_year >= 100 &&
           pcf8563_set_time(rtc, utc);
}

uint32_t sticky_local_day(void)
{
    std::tm utc = {};
    if (!rtc || !pcf8563_get_time(rtc, utc) || utc.tm_year < 124)
        return 0;
    // The PCF8563 is written in UTC. Sticky groups reviews by UTC+8 dates.
    // ESP-IDF 5 lacks timegm. Count Gregorian days without changing process TZ.
    static constexpr unsigned before_month[] = {0,31,59,90,120,151,181,212,243,273,304,334};
    if (utc.tm_mon < 0 || utc.tm_mon > 11 || utc.tm_mday < 1 || utc.tm_mday > 31)
        return 0;
    const unsigned year = utc.tm_year + 1900;
    auto leaps = [](unsigned y) { return y / 4 - y / 100 + y / 400; };
    return (year - 1970) * 365 + leaps(year - 1 + (utc.tm_mon >= 2)) - leaps(1969)
           + before_month[utc.tm_mon] + utc.tm_mday - 1 + (utc.tm_hour >= 16);
}

int8_t sticky_battery_percent(void)
{
    uint16_t percent;
    return gauge && bq27220_read_state_of_charge(gauge, percent) && percent <= 100
        ? (int8_t)percent : -1;
}

size_t sticky_status(char *out, size_t capacity)
{
    uint16_t mv = 0, percent = 0;
    bool batt = gauge && bq27220_read_voltage_mv(gauge, mv) && bq27220_read_state_of_charge(gauge, percent);
    int temp = 0, humidity = 0;
    bool env = environment(&temp, &humidity);
    std::tm now = {};
    bool clock = rtc && pcf8563_get_time(rtc, now);
    uint8_t raw[12] = {};
    bool motion = reg_read(imu, 0x22, raw, sizeof raw);
    int16_t axis[6] = {};
    for (unsigned i = 0; i < 6; ++i)
        axis[i] = (int16_t)(raw[2*i] | (raw[2*i + 1] << 8));
    seeed_epaper_panel_model_t model = SEEED_EPAPER_PANEL_SSD1677;
    const char *panel_name = !panel || seeed_epaper_panel_get_model(panel, &model) != ESP_OK
                           ? "" : model == SEEED_EPAPER_PANEL_SSD2677 ? "SSD2677" : "SSD1677";
    int length = snprintf(out, capacity,
        "{\"battery_valid\":%d,\"mv\":%u,\"pct\":%u,\"external_pin\":%d,\"charge_pin\":%d,"
        "\"environment_valid\":%d,\"temp_centi_c\":%d,\"humidity_centi_pct\":%d,"
        "\"rtc_valid\":%d,\"rtc\":\"%04d-%02d-%02dT%02d:%02d:%02d\","
        "\"imu_valid\":%d,\"gyro_accel_raw\":[%d,%d,%d,%d,%d,%d],\"mic_on\":%d,"
        "\"touch_ready\":%d,\"sd_present\":%d,\"panel\":\"%s\"}",
        batt, mv, percent, gpio_get_level((gpio_num_t)PIN_EXTERNAL_POWER),
        gpio_get_level((gpio_num_t)PIN_CHARGE_STATE), env, temp, humidity, clock,
        now.tm_year + 1900, now.tm_mon + 1, now.tm_mday, now.tm_hour, now.tm_min, now.tm_sec,
        motion, axis[0], axis[1], axis[2], axis[3], axis[4], axis[5], mic != nullptr, touch_ready,
        !gpio_get_level((gpio_num_t)PIN_SD_DETECT), panel_name);
    return length < 0 || (size_t)length >= capacity ? 0 : (size_t)length;
}
