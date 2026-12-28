/* sensors.c — body 的神经末梢:IMU/按钮/电池/麦克风/背光。
 * 从 openring sensors.c 裁剪,去掉 orp/appsys/gestures,输出走 body 协议。
 *
 * 架构:sensors_poll 由会话 pump 每 20ms 调一次(IMU 50ms 分频,按钮边沿)。
 * PDM 麦克风有独立任务(I2S 阻塞读),RMS 存原子变量供 poll 上报。
 * 电池:ADC1 每两秒采样,与通信会话独立。*/

#include "sensors.h"
#include "board_app.h"
#include "button_route.h"

#include <stdatomic.h>
#include <string.h>

#include "driver/gpio.h"
#include "driver/i2s_pdm.h"
#include "driver/ledc.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"

#include "board.h"
#include "frame.h"
#include "msg.h"

static const char *TAG = "sens";

/* ---- IMU LSM6DS3 @ 0x6A(与触摸共 I²C 总线) ---- */
#define IMU_ADDR 0x6A
#define REG_WHOAMI 0x0F
#define REG_CTRL1_XL 0x10
#define REG_CTRL2_G 0x11
#define REG_CTRL3_C 0x12
#define REG_OUTX_L_G 0x22
#define REG_OUTX_L_XL 0x28

static i2c_master_dev_handle_t s_imu;
static bool s_imu_ok;
static int16_t s_acc[3];  /* milligravity */
static int16_t s_gyro[3]; /* millidegrees/sec */
static TickType_t s_last_shake;
static TickType_t s_last_imu_report;

/* ---- 按钮 ---- */
static int8_t s_btn_state[2]; /* -1 unknown, 0 up, 1 down */

/* ---- 电池 ---- */
static atomic_uint battery_reading;

/* ---- 麦克风 ---- */
static volatile uint16_t s_mic_rms;
static i2s_chan_handle_t s_mic_chan;
static volatile bool s_mic_ok;

/* ---- 耳朵模式:16k/16bit/单音 PCM 上行(脑侧本地 STT 用)----
 * mic_task 采到的样本进队列;会话 pump 取走打成 AUDIO 事件帧。
 * 队列满(脑侧卡了)= 丢最旧:音频是实时的,绝不阻塞会话。 */
#define EAR_CHUNK_BYTES 640 /* 320 样本 × 2B = 20ms */
#define EAR_QUEUE_LEN 50    /* 最多缓存 1 秒 */
static QueueHandle_t s_ear_q;
static SemaphoreHandle_t s_ear_lock;
static bool s_local_mic;
static bool s_ear_on; /* 由会话任务独占修改，采集任务持锁读取 */
static uint32_t s_ear_dropped;

/* ---- I2C 辅助 ---- */
static i2c_master_bus_handle_t s_i2c_bus;

static bool i2c_read_reg(i2c_master_dev_handle_t dev, uint8_t reg, uint8_t *out, size_t n) {
    return i2c_master_transmit_receive(dev, &reg, 1, out, n, 20) == ESP_OK;
}

static bool i2c_write_reg(i2c_master_dev_handle_t dev, uint8_t reg, uint8_t val) {
    uint8_t buf[2] = {reg, val};
    return i2c_master_transmit(dev, buf, 2, 20) == ESP_OK;
}

/* ST AN5130 §§6.5, 8.8. The USB task is the sole FIFO owner. Ordinary
 * motion reads use the independent output registers and never pop FIFO. */
static struct {
    int64_t expires, last_read;
    uint32_t seq, prev_tick;
    uint64_t us;
    bool primed;
    unsigned bad_status, bad_reads;
    uint32_t suspect_delta;
    uint8_t suspect_axes[12];
} imu104;

bool sensors_imu104_active(void) {
    return imu104.expires != 0;
}

void sensors_imu104_stop(void) {
    if (!imu104.expires)
        return;
    i2c_write_reg(s_imu, 0x0a, 0); /* bypass flushes the FIFO */
    i2c_write_reg(s_imu, 0x07, 0);
    i2c_write_reg(s_imu, 0x08, 0);
    i2c_write_reg(s_imu, 0x09, 0);
    i2c_write_reg(s_imu, 0x19, 0);
    i2c_write_reg(s_imu, 0x5c, 0);
    imu104.expires = 0;
    imu104.primed = false;
    imu104.bad_status = 0;
    imu104.bad_reads = 0;
    imu104.suspect_delta = 0;
    imu104.seq++; /* never integrate across a restart, overrun or bus fault */
}

void sensors_imu104_request(void) {
    if (!s_imu_ok)
        return;
    bool start = !imu104.expires;
    imu104.expires = esp_timer_get_time() + 1500000;
    if (!start)
        return;
    const uint8_t setup[][2] = {
        {0x0a, 0}, {0x5c, 0x10}, /* bypass, 25 us resolution before enabling */
        {0x19, 0x34}, {0x42, 0xaa}, /* embedded timer + step counter, reset clock */
        {0x08, 0x09}, {0x09, 0x08}, /* no decimation for gyro, accel or timer */
        {0x07, 0x80}, {0x0a, 0x26}, /* timestamp each ODR, continuous 104 Hz */
    };
    for (size_t i = 0; i < sizeof setup / sizeof setup[0]; i++) {
        if (!i2c_write_reg(s_imu, setup[i][0], setup[i][1])) {
            sensors_imu104_stop();
            break;
        }
    }
}

/* Report the reason before starting another segment. A failed bus must not
 * extend the lease or wait for the next host renewal to attempt recovery. */
static int imu104_recover(const body_session_cfg_t *cfg, uint8_t reason,
                          const uint8_t status[4], uint32_t detail) {
    uint8_t event[10] = {0x7a, reason};
    memcpy(event + 2, status, 4);
    memcpy(event + 6, &detail, 4);
    int64_t expires = imu104.expires;
    sensors_imu104_stop();
    if (body_session_send(cfg, BODY_FTYPE_EVENT, event, sizeof event))
        return -1;
    if (esp_timer_get_time() < expires) {
        sensors_imu104_request();
        if (imu104.expires)
            imu104.expires = expires;
    }
    return 0;
}

static int imu104_send(const body_session_cfg_t *cfg, const uint8_t *raw, uint32_t ticks) {
    imu104.us += (uint64_t)ticks * 25;
    imu104.last_read = esp_timer_get_time();
    uint8_t event[25] = {0x79}; /* ESP32-S3 and FIFO are little-endian */
    memcpy(event + 1, &imu104.seq, 4);
    memcpy(event + 5, &imu104.us, 8);
    memcpy(event + 13, raw + 6, 6);
    memcpy(event + 19, raw, 6);
    imu104.seq++;
    return body_session_send(cfg, BODY_FTYPE_EVENT, event, sizeof event);
}

/* If a counter byte was latched on the other side of a carry, the next
 * interval must have the exact opposite error. Never assume a fixed ODR. */
static int32_t imu104_carry(uint32_t ticks) {
    const int32_t offsets[] = {256, -256, 65536, -65536};
    for (unsigned i = 0; i < sizeof offsets / sizeof offsets[0]; ++i) {
        uint32_t candidate = (ticks + offsets[i]) & 0xffffff;
        if (candidate >= 370 && candidate <= 415)
            return offsets[i];
    }
    return 0;
}

int sensors_imu104_pump(const body_session_cfg_t *cfg) {
    if (!imu104.expires)
        return 0;
    uint8_t status[4] = {0};
    if (esp_timer_get_time() >= imu104.expires) {
        sensors_imu104_stop();
        return 0;
    }
    /* A status read can straddle a FIFO write. Retry on the next pump
     * without consuming any words or throwing away a partial record. */
    bool ok = i2c_read_reg(s_imu, 0x3a, status, sizeof status);
    int groups = (status[0] | ((status[1] & 7) << 8)) / 9;
    if (ok && (status[1] & 0x40))
        return imu104_recover(cfg, 1, status, 0);
    /* An empty FIFO can still report the index of the previous word (8). */
    if (!ok || (groups && !(status[1] & 0x10) && (status[2] || (status[3] & 3)))) {
        if (++imu104.bad_status >= 3)
            return imu104_recover(cfg, ok ? 2 : 3, status, 0);
        return 0;
    }
    imu104.bad_status = 0;
    /* Read only complete 9-word groups. Bound work per pump for touch/WDT. */
    if (!groups || (status[1] & 0x10))
        return 0;
    for (int i = 0; i < groups && i < 8; ++i) {
        uint8_t raw[18];
        if (!i2c_read_reg(s_imu, 0x3e, raw, sizeof raw)) {
            /* A transient NACK may leave the whole sample in FIFO. Check
             * pattern again on the next pump before attempting another read. */
            if (++imu104.bad_reads >= 3)
                return imu104_recover(cfg, 4, status, 0);
            return 0;
        }
        imu104.bad_reads = 0;
        uint32_t tick = (raw[13] << 16) | (raw[12] << 8) | raw[15];
        uint32_t delta = (tick - imu104.prev_tick) & 0xffffff;
        imu104.prev_tick = tick;
        const int64_t now = esp_timer_get_time();
        if (!imu104.primed) {
            imu104.primed = true;
            /* The two oscillators drift relative to one another. Anchor the
             * new segment using elapsed time, keeping the epoch monotonic. */
            imu104.us += now - imu104.last_read;
            imu104.last_read = now;
            continue; /* discard the first conversion after changing FIFO mode */
        }
        if (imu104.suspect_delta) {
            uint32_t first = imu104.suspect_delta;
            int32_t offset = imu104_carry(first);
            if (imu104_carry(delta) != -offset)
                return imu104_recover(cfg, 5, status, first);
            uint8_t diagnostic[10] = {0x7a, 6};
            memcpy(diagnostic + 2, &first, 4);
            memcpy(diagnostic + 6, &delta, 4);
            if (body_session_send(cfg, BODY_FTYPE_EVENT, diagnostic, sizeof diagnostic) ||
                imu104_send(cfg, imu104.suspect_axes, (first + offset) & 0xffffff))
                return -1;
            delta = (delta - offset) & 0xffffff;
            imu104.suspect_delta = 0;
        } else if (delta < 200 || delta > 600) {
            if (imu104_carry(delta)) {
                imu104.suspect_delta = delta;
                memcpy(imu104.suspect_axes, raw, sizeof imu104.suspect_axes);
                continue;
            }
            /* Never integrate across a skipped whole record. */
            return imu104_recover(cfg, 5, status, delta);
        }
        if (imu104_send(cfg, raw, delta))
            return -1;
    }
    return 0;
}

/* ---- 麦克风任务(独立:I2S 阻塞读) ---- */
static void mic_task(void *arg) {
    (void)arg;
    int16_t buf[320]; /* 20ms @16k */
    for (;;) {
        size_t got = 0;
        if (i2s_channel_read(s_mic_chan, buf, sizeof buf, &got, portMAX_DELAY) != ESP_OK || !got)
            continue;
        int n = got / 2;
        uint64_t acc = 0;
        for (int i = 0; i < n; i++) {
            int32_t s = buf[i];
            acc += s * s;
        }
        s_mic_rms = (uint16_t)__builtin_sqrt(acc / (n ? n : 1));
        if (s_ear_lock == NULL)
            continue;
        xSemaphoreTake(s_ear_lock, portMAX_DELAY);
        if (s_ear_on || s_local_mic) {
            if (got != sizeof buf) {
                s_ear_dropped++;
            } else if (xQueueSend(s_ear_q, buf, 0) != pdTRUE) {
                int16_t stale[320];
                if (xQueueReceive(s_ear_q, stale, 0) == pdTRUE)
                    s_ear_dropped++;
                if (xQueueSend(s_ear_q, buf, 0) != pdTRUE)
                    s_ear_dropped++;
            }
        }
        xSemaphoreGive(s_ear_lock);
    }
}

/* ---- 电池:板载分压接到 GPIO10，ADC1 可与 Wi-Fi 共存 ---- */
static adc_oneshot_unit_handle_t battery_adc;
static adc_cali_handle_t battery_calibration;
static adc_channel_t battery_channel;

static void battery_sample(void) {
    int sum = 0, samples = 0;
    for (int i = 0; i < 12; ++i) {
        int raw, mv_pin;
        if (adc_oneshot_read(battery_adc, battery_channel, &raw) == ESP_OK &&
            adc_cali_raw_to_voltage(battery_calibration, raw, &mv_pin) == ESP_OK) {
            sum += mv_pin;
            ++samples;
        }
    }
    if (samples < 8) {
        atomic_store(&battery_reading, 0);
        return;
    }
    unsigned mv = sum * (316 + 160) / (samples * 160);
    unsigned pct = 0;

    /* LiPo 开路电压 → 粗略百分比 */
    static const uint16_t curve[11] = {3300, 3450, 3550, 3630, 3690, 3730,
                                       3770, 3820, 3900, 4050, 4200};
    if (mv >= curve[10])
        pct = 100;
    else if (mv > curve[0])
        for (int i = 0; i < 10; i++)
            if (mv < curve[i + 1]) {
                pct = i * 10 + (mv - curve[i]) * 10 / (curve[i + 1] - curve[i]);
                break;
            }
    atomic_store(&battery_reading, mv | (pct << 16));
}

static void battery_task(void *arg) {
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(2000));
        battery_sample();
    }
}

static void battery_init(void) {
    adc_unit_t unit;
    if (adc_oneshot_io_to_channel(BATT_ADC_GPIO, &unit, &battery_channel) != ESP_OK)
        return;
    const adc_oneshot_unit_init_cfg_t unit_cfg = {.unit_id = unit};
    if (adc_oneshot_new_unit(&unit_cfg, &battery_adc) != ESP_OK)
        return;
    const adc_oneshot_chan_cfg_t channel_cfg = {
        .bitwidth = ADC_BITWIDTH_12, .atten = ADC_ATTEN_DB_12,
    };
    const adc_cali_curve_fitting_config_t calibration_cfg = {
        .unit_id = unit, .chan = battery_channel,
        .atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_12,
    };
    if (adc_oneshot_config_channel(battery_adc, battery_channel, &channel_cfg) != ESP_OK ||
        adc_cali_create_scheme_curve_fitting(&calibration_cfg, &battery_calibration) != ESP_OK) {
        adc_oneshot_del_unit(battery_adc);
        battery_adc = NULL;
        return;
    }
    battery_sample();
    if (xTaskCreate(battery_task, "battery", 3072, NULL, 2, NULL) != pdPASS)
        ESP_LOGE(TAG, "battery sampling task unavailable");
}

/* ---- 公开接口 ---- */

void sensors_init(i2c_master_bus_handle_t i2c_bus) {
    s_i2c_bus = i2c_bus;
    battery_init();

    /* IMU */
    const i2c_device_config_t dc = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = IMU_ADDR,
        .scl_speed_hz = 400000,
    };
    i2c_master_bus_add_device(i2c_bus, &dc, &s_imu);
    uint8_t who = 0;
    s_imu_ok = s_imu != NULL;
    if (s_imu_ok) {
        s_imu_ok = i2c_read_reg(s_imu, REG_WHOAMI, &who, 1) && who == IMU_ADDR;
    }
    if (s_imu_ok) {
        i2c_write_reg(s_imu, REG_CTRL3_C, 0x44); /* block data update + address increment */
        i2c_write_reg(s_imu, REG_CTRL1_XL, 0x40); /* accel 104Hz */
        i2c_write_reg(s_imu, REG_CTRL2_G, 0x40);  /* gyro 104Hz */
        ESP_LOGI(TAG, "imu ok (whoami=0x%02x)", who);
    } else {
        ESP_LOGW(TAG, "imu not responding");
    }

    /* PDM 麦克风 */
    i2s_chan_config_t cc = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    cc.dma_desc_num = 8;
    cc.dma_frame_num = 320;
    if (i2s_new_channel(&cc, NULL, &s_mic_chan) == ESP_OK) {
        i2s_pdm_rx_config_t pdm = {
            .clk_cfg = I2S_PDM_RX_CLK_DEFAULT_CONFIG(16000),
            .slot_cfg =
                I2S_PDM_RX_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
            .gpio_cfg = {.clk = MIC_CLK, .din = MIC_DATA},
        };
        if (i2s_channel_init_pdm_rx_mode(s_mic_chan, &pdm) == ESP_OK &&
            i2s_channel_enable(s_mic_chan) == ESP_OK) {
            s_ear_q = xQueueCreate(EAR_QUEUE_LEN, EAR_CHUNK_BYTES);
            if (s_ear_q != NULL) {
                s_ear_lock = xSemaphoreCreateMutex();
                if (s_ear_lock == NULL) {
                    vQueueDelete(s_ear_q);
                    s_ear_q = NULL;
                }
            }
            if (s_ear_lock == NULL)
                ESP_LOGW(TAG, "ear queue unavailable");
            s_mic_ok = xTaskCreatePinnedToCore(mic_task, "mic", 3072, NULL, 5, NULL, 0) == pdPASS;
            if (s_mic_ok)
                ESP_LOGI(TAG, "pdm mic up");
        }
    }

    /* 按钮 */
    const gpio_config_t btn = {
        .pin_bit_mask = BIT64(USR1_BTN) | BIT64(USR2_BTN),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&btn);
    s_btn_state[0] = s_btn_state[1] = -1;
}

static void send_event(const body_session_cfg_t *cfg, uint8_t sub_id, const uint8_t *data,
                       uint8_t len) {
    uint8_t pl[16];
    pl[0] = sub_id;
    if (len > 15)
        len = 15;
    memcpy(pl + 1, data, len);
    body_session_send(cfg, BODY_FTYPE_EVENT, pl, len + 1);
}

bool sensors_imu_ok(void) { return s_imu_ok; }

bool sensors_read_motion(int gyro[3], int accel[3]) {
    uint8_t raw[12];
    const uint8_t gyro_reg = REG_OUTX_L_G;
    if (!s_imu_ok ||
        i2c_master_transmit_receive(s_imu, &gyro_reg, 1, raw, sizeof raw, 5) != ESP_OK)
        return false;
    for (int i = 0; i < 3; i++) {
        gyro[i] = (int16_t)(raw[2 * i] | raw[2 * i + 1] << 8);
        accel[i] = (int16_t)(raw[6 + 2 * i] | raw[7 + 2 * i] << 8);
    }
    return true;
}
bool sensors_mic_ok(void) { return s_mic_ok; }

/* 耳朵模式开关;poll 里逐块打包成 AUDIO 事件帧(0x07)。 */
void sensors_ear_mode(bool on) {
    if (!s_mic_ok || s_ear_lock == NULL)
        return;
    xSemaphoreTake(s_ear_lock, portMAX_DELAY);
    if ((!on || !s_local_mic) && s_ear_on != on) {
        xQueueReset(s_ear_q);
        s_ear_on = on;
    }
    xSemaphoreGive(s_ear_lock);
    ESP_LOGI(TAG, "ear mode %s", on ? "ON (16k/16bit/mono)" : "OFF");
}

void sensors_local_mic(bool on) {
    xSemaphoreTake(s_ear_lock, portMAX_DELAY);
    s_ear_on = false;
    s_local_mic = on;
    xQueueReset(s_ear_q);
    xSemaphoreGive(s_ear_lock);
}

bool sensors_local_pcm(int16_t samples[320]) {
    xSemaphoreTake(s_ear_lock, portMAX_DELAY);
    bool received = s_local_mic && xQueueReceive(s_ear_q, samples, 0) == pdTRUE;
    xSemaphoreGive(s_ear_lock);
    return received;
}

uint32_t sensors_ear_dropped(void) {
    if (s_ear_lock == NULL)
        return 0;
    xSemaphoreTake(s_ear_lock, portMAX_DELAY);
    uint32_t dropped = s_ear_dropped;
    xSemaphoreGive(s_ear_lock);
    return dropped;
}

/* 会话 pump 调: Ear 开着时,每 20ms 块发一条 AUDIO 事件帧。返回发送的块数。 */
int sensors_ear_pump(const body_session_cfg_t *cfg) {
    if (!s_ear_q) return 0;
    int sent = 0;
    int16_t buf[320];
    while (sent < 4) {
        xSemaphoreTake(s_ear_lock, portMAX_DELAY);
        bool received = s_ear_on && xQueueReceive(s_ear_q, buf, 0) == pdTRUE;
        xSemaphoreGive(s_ear_lock);
        if (!received)
            break;
        uint8_t pl[EAR_CHUNK_BYTES + 1];
        pl[0] = BODY_MSG_AUDIO_ID;
        memcpy(pl + 1, buf, EAR_CHUNK_BYTES);
        if (body_session_send(cfg, BODY_FTYPE_EVENT, pl, EAR_CHUNK_BYTES + 1) != 0)
            return -1;
        sent++;
    }
    return sent;
}
uint32_t sensors_battery_reading(void) { return atomic_load(&battery_reading); }
uint16_t sensors_battery_mv(void) { return (uint16_t)sensors_battery_reading(); }

void sensors_poll(const body_session_cfg_t *cfg) {
    TickType_t now = xTaskGetTickCount();

    static TickType_t last_battery_report;
    if (!last_battery_report || now - last_battery_report >= pdMS_TO_TICKS(2000)) {
        last_battery_report = now;
        sensors_report_battery(cfg);
    }

    /* IMU:每 50ms 采样;摇晃(jerk>0.7g)即报;静息每 2s 报一次 */
    uint8_t raw[12];
    if (s_imu_ok && !board_app_owns(BOARD_APP_IMU) &&
        now - s_last_imu_report >= pdMS_TO_TICKS(50) &&
        i2c_read_reg(s_imu, REG_OUTX_L_G, raw, sizeof raw)) {
        s_last_imu_report = now;
        for (int i = 0; i < 3; i++) {
            int16_t v = (int16_t)(raw[i * 2] | raw[i * 2 + 1] << 8);
            s_gyro[i] = (int16_t)(v * 8.75 / 16);
        }
        for (int i = 0; i < 3; i++) {
            int16_t v = (int16_t)(raw[6 + i * 2] | raw[7 + i * 2] << 8);
            s_acc[i] = (int16_t)(v * 61 / 1000);
        }

        /* 摇晃检测 */
        static int16_t ref[3];
        int jerk = abs(s_acc[0] - ref[0]) + abs(s_acc[1] - ref[1]) + abs(s_acc[2] - ref[2]);
        ref[0] = s_acc[0];
        ref[1] = s_acc[1];
        ref[2] = s_acc[2];

        static TickType_t last_send;
        bool shake = jerk > 700 && now - s_last_shake > pdMS_TO_TICKS(2000);
        if (shake)
            s_last_shake = now;
        bool report_due = shake || now - last_send > pdMS_TO_TICKS(2000);
#ifdef BODY_LCD147_PEN_DEMO
        report_due = true;
#endif
        if (report_due) {
            last_send = now;
            uint8_t d[12];
            for (int i = 0; i < 3; i++) {
                d[i * 2] = s_acc[i] & 0xFF;
                d[i * 2 + 1] = s_acc[i] >> 8;
                d[6 + i * 2] = s_gyro[i] & 0xFF;
                d[7 + i * 2] = s_gyro[i] >> 8;
            }
            send_event(cfg, BODY_MSG_IMU_ID, d, 12);
        }
    }

    /* 按钮:边沿上报 */
    static const uint8_t keys[2] = {LCD_BUTTON_USR1, LCD_BUTTON_USR2};
    uint8_t routed_buttons = board_app_host_buttons();
    for (int i = 0; i < 2; i++) {
        bool down = (routed_buttons & keys[i]) != 0;
        if (s_btn_state[i] != -1 && s_btn_state[i] != (int8_t)down) {
            uint8_t d[2] = {(uint8_t)(i + 1), (uint8_t)down};
            send_event(cfg, BODY_MSG_BTN_ID, d, 2);
        }
        s_btn_state[i] = (int8_t)down;
    }

    /* 麦克风:RMS 超阈值时上报(不连续流) */
    static uint16_t last_rms_sent;
    if (s_mic_ok && s_mic_rms > 2000 && s_mic_rms != last_rms_sent) {
        last_rms_sent = s_mic_rms;
        uint8_t d[2] = {s_mic_rms & 0xFF, s_mic_rms >> 8};
        send_event(cfg, BODY_MSG_SOUND_ID, d, 2);
    }
}

void sensors_report_battery(const body_session_cfg_t *cfg) {
    /* 0 mV 表示未取得有效采样。 */
    uint32_t value = sensors_battery_reading();
    uint8_t d[3] = {value & 0xFF, (value >> 8) & 0xFF, value >> 16};
    send_event(cfg, BODY_MSG_BATT_ID, d, 3);
}

uint8_t sensors_batt_pct(void) {
    return sensors_battery_reading() >> 16;
}

unsigned sensors_mic_level(void) { return s_mic_rms; }

unsigned sensors_backlight_level(void) {
    return (ledc_get_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0) * 100 + 511) / 1023;
}

void sensors_set_backlight(uint8_t pct) {
    if (pct > 100)
        pct = 100;
    ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, pct * 1023 / 100);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0);
}
