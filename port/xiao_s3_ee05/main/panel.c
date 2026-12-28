/* panel.c — SSD1677 4.26" 800x480 ePaper + refresh scheduler.
 * Init/update sequences from Seeed_GFX (combo 506), IDF port.
 * flush() = quantize RGB565 to 1bpp shadow + mark dirty + notify.
 * Refresh task pushes to glass when BUSY idle; partial refresh
 * normally, full refresh every N partials or on large dirty area. */

#include "panel.h"

#include <string.h>

#include "board.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

static const char *TAG = "panel";

#define SPI_CHUNK EPD_SPI_CHUNK

/* SSD1677 command bytes (Seeed_GFX SSD1677_Defines.h) */
#define EPD_CMD_SWRESET 0x12
#define EPD_CMD_BOOSTER 0x0C
#define EPD_CMD_GATE_SCAN 0x01
#define EPD_CMD_DATA_MODE 0x11
#define EPD_CMD_RAM_X 0x44
#define EPD_CMD_RAM_Y 0x45
#define EPD_CMD_CURSOR_X 0x4E
#define EPD_CMD_CURSOR_Y 0x4F
#define EPD_CMD_TEMP_SENSOR 0x18
#define EPD_CMD_BORDER 0x3C
#define EPD_CMD_UPDATE_CTRL 0x22
#define EPD_CMD_MASTER_ACT 0x20
#define EPD_CMD_WRITE_NEW 0x24
#define EPD_CMD_WRITE_OLD 0x26
#define EPD_CMD_DEEP_SLEEP 0x10

static spi_device_handle_t s_epd;
static uint8_t *s_mono;
static uint8_t *s_refresh_mono;
static uint8_t *s_displayed_mono;
static uint32_t s_ticket;
typedef enum {
    TRACKED_FULL,
    TRACKED_FAST,
    TRACKED_READING,
} tracked_refresh_t;
static tracked_refresh_t s_ticket_mode;
static panel_refresh_t s_status;
static bool s_spi_ok;
static SemaphoreHandle_t s_panel_mtx;
static volatile bool s_dirty_pending;
static volatile bool s_ever_full;
static TaskHandle_t s_ref_task;

static struct { int x, y, w, h; } s_dirty[32];
static int s_ndirty;
static int s_partial_count;
static bool s_displayed_known;
static bool s_reading_displayed;
static bool s_clear_reading_pending;
static bool s_clearing_reading;

#define PARTIAL_LIMIT 8
#define FULL_AREA_PCT 50
#define FULL_TIMEOUT_MS 10000
#define PARTIAL_TIMEOUT_MS 3000

static bool busy_wait(int timeout_ms) {
    /* BUSY high = busy (Seeed_GFX CHECK_BUSY polarity) */
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000;
    while (gpio_get_level(EPD_BUSY) == 1) {
        if (esp_timer_get_time() > deadline) {
            ESP_LOGW(TAG, "busy timeout %d ms, proceed", timeout_ms);
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
    return true;
}

static void epd_raw(const uint8_t *buf, size_t len) {
    spi_transaction_t t = {0};
    while (len > 0) {
        size_t n = len > SPI_CHUNK ? SPI_CHUNK : len;
        t.tx_buffer = buf;
        t.length = n * 8;
        t.rxlength = 0;
        if (spi_device_polling_transmit(s_epd, &t) != ESP_OK)
            s_spi_ok = false;
        buf += n;
        len -= n;
    }
}

static void epd_cmd(uint8_t cmd, const uint8_t *params, int n) {
    gpio_set_level(EPD_DC, 0);
    spi_transaction_t t = {.tx_buffer = &cmd, .length = 8};
    if (spi_device_transmit(s_epd, &t) != ESP_OK)
        s_spi_ok = false;
    gpio_set_level(EPD_DC, 1);
    if (n > 0)
        epd_raw(params, (size_t)n);
}

static void epd_window(int x1, int y1, int x2, int y2) {
    uint8_t xr[4] = {(uint8_t)(x1 & 0xFF), (uint8_t)(x1 >> 8),
                     (uint8_t)(x2 & 0xFF), (uint8_t)(x2 >> 8)};
    uint8_t yr[4] = {(uint8_t)(y1 & 0xFF), (uint8_t)(y1 >> 8),
                     (uint8_t)(y2 & 0xFF), (uint8_t)(y2 >> 8)};
    epd_cmd(EPD_CMD_RAM_X, xr, 4);
    epd_cmd(EPD_CMD_RAM_Y, yr, 4);
    epd_cmd(EPD_CMD_CURSOR_X, (const uint8_t[]){(uint8_t)(x1 & 0xFF), (uint8_t)(x1 >> 8)}, 2);
    epd_cmd(EPD_CMD_CURSOR_Y, (const uint8_t[]){(uint8_t)(y1 & 0xFF), (uint8_t)(y1 >> 8)}, 2);
}

/* init after RST pulse (Seeed_GFX EPD_INIT, combo 506) */
static bool epd_init_seq(void) {
    static const uint8_t booster[5] = {0xAE, 0xC7, 0xC3, 0xC0, 0x80};
    uint8_t gate[3] = {(uint8_t)((LOGICAL_H - 1) & 0xFF),
                       (uint8_t)((LOGICAL_H - 1) >> 8), 0x02};
    epd_cmd(EPD_CMD_BOOSTER, booster, 5);
    epd_cmd(EPD_CMD_BORDER, (const uint8_t[]){0x05}, 1);
    epd_cmd(EPD_CMD_GATE_SCAN, gate, 3);
    epd_cmd(EPD_CMD_DATA_MODE, (const uint8_t[]){0x03}, 1);
    epd_cmd(EPD_CMD_TEMP_SENSOR, (const uint8_t[]){0x80}, 1);
    uint8_t xr[4] = {0x00, 0x00, (uint8_t)((LOGICAL_W - 1) & 0xFF),
                     (uint8_t)((LOGICAL_W - 1) >> 8)};
    uint8_t yr[4] = {0x00, 0x00, (uint8_t)((LOGICAL_H - 1) & 0xFF),
                     (uint8_t)((LOGICAL_H - 1) >> 8)};
    epd_cmd(EPD_CMD_RAM_X, xr, 4);
    epd_cmd(EPD_CMD_RAM_Y, yr, 4);
    epd_window(0, 0, LOGICAL_W - 1, LOGICAL_H - 1);
    return busy_wait(1000);
}

static bool epd_rst_wake(void) {
    gpio_set_level(EPD_RST, 0);
    vTaskDelay(pdMS_TO_TICKS(10));
    gpio_set_level(EPD_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(120));
    epd_cmd(EPD_CMD_SWRESET, NULL, 0);
    /* electrical probe: BUSY must go high within ~10ms of soft reset */
    int saw_high = 0;
    for (int i = 0; i < 10; i++) {
        if (gpio_get_level(EPD_BUSY)) { saw_high = 1; break; }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
    ESP_LOGI(TAG, "swrst probe: busy high=%d lvl_now=%d", saw_high,
             gpio_get_level(EPD_BUSY));
    return busy_wait(1000) && epd_init_seq();
}

static void epd_sleep(void) {
    epd_cmd(EPD_CMD_DEEP_SLEEP, (const uint8_t[]){0x01}, 1);
    vTaskDelay(pdMS_TO_TICKS(100));
}

static uint8_t reverse_bits(uint8_t value) {
    value = (uint8_t)((value >> 4) | (value << 4));
    value = (uint8_t)(((value & 0xCC) >> 2) | ((value & 0x33) << 2));
    return (uint8_t)(((value & 0xAA) >> 1) | ((value & 0x55) << 1));
}

/* EE05 glass wires the SSD1677 source columns right to left. */
static void epd_push_ram(uint8_t cmd, const uint8_t *mono, int x, int y, int w, int h) {
    /* The caller aligns X and width to bytes. The shadow uses logical X. */
    static uint8_t stage[LOGICAL_W / 8];
    const int stride = LOGICAL_W / 8;
    const int ram_x = LOGICAL_W - x - w;
    epd_window(ram_x, y, ram_x + w - 1, y + h - 1);
    epd_cmd(cmd, NULL, 0);
    const int row_bytes = w / 8;
    for (int r = 0; r < h; r++) {
        const uint8_t *src = mono + (size_t)(y + r) * stride + (x >> 3);
        for (int i = 0; i < row_bytes; i++)
            stage[i] = reverse_bits(src[row_bytes - 1 - i]);
        epd_raw(stage, row_bytes);
    }
}

/* quantize: luma > 128 -> bit 1 (white); MSB = leftmost pixel */
static void quantize_rect(const body_fb_t *fb, int x, int y, int w, int h) {
    const int stride = LOGICAL_W / 8;
    for (int r = 0; r < h; r++) {
        const uint16_t *src = fb->px + (size_t)(y + r) * fb->w + x;
        uint8_t *dst = s_mono + (size_t)(y + r) * stride + (x >> 3);
        int cx = x;
        for (int q = 0; q < w; q++) {
            uint16_t px = src[q];
            int r8 = (px >> 8) & 0xF8, g8 = (px >> 3) & 0xFC, b8 = (px & 0x1F) << 3;
            int luma = (r8 * 77 + g8 * 151 + b8 * 28) >> 8;
            int bit = luma > 128 ? 1 : 0;
            uint8_t m = (uint8_t)(0x80 >> (cx & 7));
            dst[0] = (uint8_t)((dst[0] & ~m) | (bit ? m : 0));
            if ((cx & 7) == 7)
                dst++;
            cx++;
        }
    }
}

static void dirty_mark(int x, int y, int w, int h) {
    /* union-merge on intersection, same policy as lcd147 batch_rect */
    for (int i = 0; i < s_ndirty; i++) {
        int *dx = &s_dirty[i].x, *dy = &s_dirty[i].y;
        int *dw = &s_dirty[i].w, *dh = &s_dirty[i].h;
        if (x < *dx + *dw && x + w > *dx && y < *dy + *dh && y + h > *dy) {
            int nx = *dx < x ? *dx : x, ny = *dy < y ? *dy : y;
            int nx2 = (*dx + *dw) > (x + w) ? (*dx + *dw) : (x + w);
            int ny2 = (*dy + *dh) > (y + h) ? (*dy + *dh) : (y + h);
            *dx = nx; *dy = ny; *dw = nx2 - nx; *dh = ny2 - ny;
            return;
        }
    }
    if (s_ndirty < 32) {
        s_dirty[s_ndirty].x = x; s_dirty[s_ndirty].y = y;
        s_dirty[s_ndirty].w = w; s_dirty[s_ndirty].h = h;
        s_ndirty++;
    } else { /* table full: full-screen fallback, never drop a rect */
        s_dirty[0].x = 0; s_dirty[0].y = 0;
        s_dirty[0].w = LOGICAL_W; s_dirty[0].h = LOGICAL_H;
        s_ndirty = 1;
    }
}

/* merge dirty list into one bounding box; returns pixel area */
static long dirty_bbox(int *bx, int *by, int *bw, int *bh) {
    if (s_ndirty == 0)
        return 0;
    int x0 = s_dirty[0].x, y0 = s_dirty[0].y;
    int x1 = x0 + s_dirty[0].w, y1 = y0 + s_dirty[0].h;
    for (int i = 1; i < s_ndirty; i++) {
        if (s_dirty[i].x < x0) x0 = s_dirty[i].x;
        if (s_dirty[i].y < y0) y0 = s_dirty[i].y;
        if (s_dirty[i].x + s_dirty[i].w > x1) x1 = s_dirty[i].x + s_dirty[i].w;
        if (s_dirty[i].y + s_dirty[i].h > y1) y1 = s_dirty[i].y + s_dirty[i].h;
    }
    *bx = x0; *by = y0; *bw = x1 - x0; *bh = y1 - y0;
    return (long)*bw * *bh;
}

static bool drive_refresh(uint8_t waveform, int timeout_ms) {
    epd_cmd(EPD_CMD_UPDATE_CTRL, &waveform, 1);
    epd_cmd(EPD_CMD_MASTER_ACT, NULL, 0);
    /* BUSY may assert after SPI returns. Idle alone cannot confirm refresh. */
    int64_t deadline = esp_timer_get_time() + 500000;
    while (gpio_get_level(EPD_BUSY) == 0) {
        if (esp_timer_get_time() >= deadline)
            return false;
        vTaskDelay(1);
    }
    return busy_wait(timeout_ms);
}

static bool do_full_refresh(bool fast) {
    /* Rebuild both full-screen planes after wake. A fast waveform needs
     * the last confirmed paper image in OLD to erase changed pixels. */
    const uint8_t *previous = fast ? s_displayed_mono : s_refresh_mono;
    if (fast)
        epd_cmd(EPD_CMD_BORDER, (const uint8_t[]){0x80}, 1);
    epd_push_ram(EPD_CMD_WRITE_OLD, previous, 0, 0, LOGICAL_W, LOGICAL_H);
    epd_push_ram(EPD_CMD_WRITE_NEW, s_refresh_mono, 0, 0, LOGICAL_W, LOGICAL_H);
    return drive_refresh(fast ? 0xFF : 0xF7, fast ? PARTIAL_TIMEOUT_MS : FULL_TIMEOUT_MS);
}

static bool do_partial_refresh(int x, int y, int w, int h) {
    /* partial: border 0x80, push NEW window only, 0xFF waveform */
    epd_cmd(EPD_CMD_BORDER, (const uint8_t[]){0x80}, 1);
    /* align window x down to 8, w up to 8 (panel byte layout) */
    int ax = x & ~7;
    int aw = ((x + w + 7) & ~7) - ax;
    if (ax + aw > LOGICAL_W) aw = LOGICAL_W - ax;
    epd_push_ram(EPD_CMD_WRITE_NEW, s_refresh_mono, ax, y, aw, h);
    bool completed = drive_refresh(0xFF, PARTIAL_TIMEOUT_MS);
    if (completed)
        epd_cmd(EPD_CMD_BORDER, (const uint8_t[]){0x05}, 1);
    return completed;
}

static void refresh_task(void *arg) {
    (void)arg;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        xSemaphoreTake(s_panel_mtx, portMAX_DELAY);
        bool clear_reading = !s_dirty_pending && s_clear_reading_pending &&
                             s_displayed_known && s_reading_displayed;
        if (!s_dirty_pending && !clear_reading) {
            s_clear_reading_pending = false;
            xSemaphoreGive(s_panel_mtx);
            continue;
        }
        int bx = 0, by = 0, bw = LOGICAL_W, bh = LOGICAL_H;
        long area = dirty_bbox(&bx, &by, &bw, &bh);
        s_ndirty = 0;
        s_dirty_pending = false;
        if (clear_reading)
            s_clear_reading_pending = false;
        s_clearing_reading = clear_reading;
        uint32_t ticket = !clear_reading && s_status == PANEL_QUEUED ? s_ticket : 0;
        if (ticket)
            s_status = PANEL_REFRESHING;
        const size_t frame_bytes = LOGICAL_W / 8 * LOGICAL_H;
        memcpy(s_refresh_mono, clear_reading ? s_displayed_mono : s_mono, frame_bytes);
        bool reading = ticket && s_ticket_mode == TRACKED_READING;
        bool fast = ticket && s_ticket_mode != TRACKED_FULL && s_displayed_known;
        bool full = !fast && (clear_reading || ticket || !s_ever_full || s_partial_count >= PARTIAL_LIMIT ||
                             area >= (long)LOGICAL_W * LOGICAL_H * FULL_AREA_PCT / 100);
        bool same_reading = clear_reading ||
                            (full && s_displayed_known && s_reading_displayed &&
                             memcmp(s_displayed_mono, s_refresh_mono, frame_bytes) == 0);
        xSemaphoreGive(s_panel_mtx);
        s_spi_ok = true;
        bool completed = epd_rst_wake();
        if (completed) {
            completed = (full || fast) ? do_full_refresh(fast) : do_partial_refresh(bx, by, bw, bh);
            if (completed)
                epd_sleep();
        }
        xSemaphoreTake(s_panel_mtx, portMAX_DELAY);
        s_ever_full = completed && s_spi_ok;
        s_displayed_known = s_ever_full && (full || fast) && s_displayed_mono;
        s_reading_displayed = s_displayed_known && (reading || same_reading);
        if (s_displayed_known)
            memcpy(s_displayed_mono, s_refresh_mono, frame_bytes);
        if (full)
            s_partial_count = 0;
        else if (s_partial_count < PARTIAL_LIMIT)
            s_partial_count++;
        if (ticket && ticket == s_ticket && s_status == PANEL_REFRESHING)
            s_status = !s_spi_ok ? PANEL_SPI_ERROR : completed ? PANEL_COMPLETE : PANEL_TIMEOUT;
        s_clearing_reading = false;
        bool service_clear = s_clear_reading_pending;
        xSemaphoreGive(s_panel_mtx);
        if (service_clear)
            xTaskNotifyGive(s_ref_task);

        ESP_LOGI(TAG, "%s refresh %dx%d @%d,%d", fast ? "fast" : full ? "full" : "partial", bw, bh, bx, by);
    }
}

void panel_flush_rect(const body_fb_t *fb, int x, int y, int w, int h) {
    if (fb == NULL || x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > fb->w || y + h > fb->h)
        return;
    xSemaphoreTake(s_panel_mtx, portMAX_DELAY);
    quantize_rect(fb, x, y, w, h);
    dirty_mark(x, y, w, h);
    s_dirty_pending = true;
    xSemaphoreGive(s_panel_mtx);
    if (s_ref_task)
        xTaskNotifyGive(s_ref_task);
}

static void panel_submit_tracked(const body_fb_t *fb, uint32_t ticket, int x, int y, int w, int h,
                                 tracked_refresh_t mode) {
    xSemaphoreTake(s_panel_mtx, portMAX_DELAY);
    quantize_rect(fb, x, y, w, h);
    dirty_mark(x, y, w, h);
    s_ticket = ticket;
    s_ticket_mode = mode;
    s_status = PANEL_QUEUED;
    s_dirty_pending = true;
    xSemaphoreGive(s_panel_mtx);
    xTaskNotifyGive(s_ref_task);
}

void panel_submit_region(const body_fb_t *fb, uint32_t ticket, int x, int y, int w, int h) {
    panel_submit_tracked(fb, ticket, x, y, w, h, TRACKED_FULL);
}

void panel_submit_region_fast(const body_fb_t *fb, uint32_t ticket, int x, int y, int w, int h) {
    panel_submit_tracked(fb, ticket, x, y, w, h, TRACKED_FAST);
}

void panel_submit(const body_fb_t *fb, uint32_t ticket) {
    panel_submit_region(fb, ticket, 0, 0, LOGICAL_W, LOGICAL_H);
}

void panel_submit_fast(const body_fb_t *fb, uint32_t ticket) {
    panel_submit_tracked(fb, ticket, 0, 0, LOGICAL_W, LOGICAL_H, TRACKED_READING);
}

bool panel_reading_visible(void) {
    xSemaphoreTake(s_panel_mtx, portMAX_DELAY);
    bool visible = s_reading_displayed;
    xSemaphoreGive(s_panel_mtx);
    return visible;
}

void panel_clear_reading(void) {
    xSemaphoreTake(s_panel_mtx, portMAX_DELAY);
    bool requested = s_reading_displayed && !s_clearing_reading && !s_clear_reading_pending;
    if (requested)
        s_clear_reading_pending = true;
    xSemaphoreGive(s_panel_mtx);
    if (requested)
        xTaskNotifyGive(s_ref_task);
}

void panel_reject(uint32_t ticket) {
    xSemaphoreTake(s_panel_mtx, portMAX_DELAY);
    s_ticket = ticket;
    s_status = PANEL_INCOMPLETE;
    xSemaphoreGive(s_panel_mtx);
}

panel_refresh_t panel_status(uint32_t *ticket) {
    xSemaphoreTake(s_panel_mtx, portMAX_DELAY);
    *ticket = s_ticket;
    panel_refresh_t status = s_status;
    xSemaphoreGive(s_panel_mtx);
    return status;
}

esp_err_t panel_init(void) {
    s_mono = heap_caps_malloc(LOGICAL_W / 8 * LOGICAL_H, MALLOC_CAP_SPIRAM);
    s_refresh_mono = heap_caps_malloc(LOGICAL_W / 8 * LOGICAL_H, MALLOC_CAP_SPIRAM);
    if (s_mono == NULL || s_refresh_mono == NULL)
        return ESP_ERR_NO_MEM;
    s_displayed_mono = heap_caps_malloc(LOGICAL_W / 8 * LOGICAL_H, MALLOC_CAP_SPIRAM);
    memset(s_mono, 0, LOGICAL_W / 8 * LOGICAL_H);
    s_panel_mtx = xSemaphoreCreateMutex();
    if (s_panel_mtx == NULL)
        return ESP_ERR_NO_MEM;

    const spi_bus_config_t bus = {
        .sclk_io_num = EPD_SCLK,
        .mosi_io_num = EPD_MOSI,
        .miso_io_num = -1,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = SPI_CHUNK,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(EPD_SPI_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "spi bus");
    const spi_device_interface_config_t dev = {
        .clock_speed_hz = EPD_SPI_HZ,
        .mode = 0,
        .spics_io_num = EPD_CS,
        .queue_size = 2,
    };
    ESP_RETURN_ON_ERROR(spi_bus_add_device(EPD_SPI_HOST, &dev, &s_epd), TAG, "spi dev");

    const gpio_config_t out = {
        .pin_bit_mask = BIT64(EPD_DC) | BIT64(EPD_RST) | BIT64(EPD_PWR_EN),
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&out);
    const gpio_config_t in = {
        .pin_bit_mask = BIT64(EPD_BUSY),
        .mode = GPIO_MODE_INPUT,
    };
    gpio_config(&in);
    gpio_set_level(EPD_PWR_EN, 1); /* panel power rail on */
    vTaskDelay(pdMS_TO_TICKS(350)); /* power rail settle */
    if (!epd_rst_wake())
        ESP_LOGW(TAG, "panel remained busy during initial wake");
    gpio_set_level(EPD_DC, 1);
    if (xTaskCreatePinnedToCore(refresh_task, "epd_ref", 4096, NULL, 4, &s_ref_task, 0) != pdPASS)
        return ESP_ERR_NO_MEM;
    ESP_LOGI(TAG, "panel up: SSD1677 %dx%d", LOGICAL_W, LOGICAL_H);
    return ESP_OK;
}
