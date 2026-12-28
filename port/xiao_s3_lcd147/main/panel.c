/* panel.c — JD9853A,Seeed_GFX2 官方机制的 IDF 移植(openring hal.c 冻结参照)。
 * 三条用血换的规矩:
 *  1. SD 卡与 LCD 共用 SCK/MOSI —— SPI 起振前先把 SD_CS 拉高(先电平后方向);
 *  2. SPI 同步事务,4092 字节分块,rxlength 显式置 0(全双工复用描述符的坑);
 *  3. 帧缓冲字节序 LE,面板线序 MSB-first —— 推屏逐行交换。*/

#include "panel.h"

#include <string.h>

#include "board.h"
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "driver/spi_master.h"
#include "esp_check.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "sdcard.h"

static const char *TAG = "panel";

#define SPI_CHUNK 4092 /* Arduino SPI 驱动自身的 DMA 分块值,此玻璃上验证过 */

static spi_device_handle_t s_lcd;
static uint8_t s_row_stage[LOGICAL_W * 2]; /* 内部 RAM 行舞台,LE→BE 交换 */
static bool s_overlay;
static SemaphoreHandle_t s_flush_mtx;      /* flush 单一入口锁(F2 根治:纪律变结构) */

static void lcd_raw(const uint8_t *buf, size_t len) {
    spi_transaction_t t = {0};
    while (len > 0) {
        size_t n = len > SPI_CHUNK ? SPI_CHUNK : len;
        t.tx_buffer = buf;
        t.length = n * 8;
        t.rxlength = 0; /* 关键:transmit 会改写描述符,复用 t 必须显式清零 */
        spi_device_transmit(s_lcd, &t);
        buf += n;
        len -= n;
    }
}

static void lcd_cmd(uint8_t cmd, const uint8_t *params, int n) {
    gpio_set_level(LCD_DC, 0);
    spi_transaction_t t = {.tx_buffer = &cmd, .length = 8};
    spi_device_transmit(s_lcd, &t);
    gpio_set_level(LCD_DC, 1);
    if (n > 0)
        lcd_raw(params, (size_t)n);
    vTaskDelay(pdMS_TO_TICKS(2)); /* 冷启动时寄存器写入需要命令间隙 */
}

/* 窗口按逻辑坐标发(rot1:CASET=x+0,RASET=y+34,面板硬件自己换行列) */
static void lcd_window(int x1, int y1, int x2, int y2) {
    uint8_t caset[4] = {(uint8_t)((x1 + ROT1_COLSTART) >> 8), (uint8_t)(x1 + ROT1_COLSTART),
                        (uint8_t)((x2 + ROT1_COLSTART) >> 8), (uint8_t)(x2 + ROT1_COLSTART)};
    uint8_t raset[4] = {(uint8_t)((y1 + ROT1_ROWSTART) >> 8), (uint8_t)(y1 + ROT1_ROWSTART),
                        (uint8_t)((y2 + ROT1_ROWSTART) >> 8), (uint8_t)(y2 + ROT1_ROWSTART)};
    lcd_cmd(0x2A, caset, 4);
    lcd_cmd(0x2B, raset, 4);
}

/* Seeed_GFX2 Driver_JD9853A 官方初始化(Path 2 + INVOFF 覆写) */
static void lcd_init_sequence(void) {
    static const uint8_t gam_p[14] = {0xD0, 0x00, 0x02, 0x07, 0x0A, 0x28, 0x32,
                                      0x44, 0x42, 0x06, 0x0E, 0x12, 0x14, 0x17};
    static const uint8_t gam_n[14] = {0xD0, 0x00, 0x02, 0x07, 0x0A, 0x28, 0x31,
                                      0x54, 0x47, 0x0E, 0x1C, 0x17, 0x1B, 0x1E};

    gpio_set_level(LCD_RST, 0);
    vTaskDelay(pdMS_TO_TICKS(150));
    gpio_set_level(LCD_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(150));

    lcd_cmd(0x11, NULL, 0); /* SLPOUT */
    vTaskDelay(pdMS_TO_TICKS(120));
    lcd_cmd(0x13, NULL, 0);                           /* NORON */
    lcd_cmd(0x36, (const uint8_t[]){ROT1_MADCTL}, 1); /* 横屏 MV|BGR */
    lcd_cmd(0xB6, (const uint8_t[]){0x0A, 0x82}, 2);
    lcd_cmd(0xB0, (const uint8_t[]){0x00, 0xE0}, 2);
    lcd_cmd(0x3A, (const uint8_t[]){0x55}, 1); /* COLMOD 16bit */
    vTaskDelay(pdMS_TO_TICKS(10));
    lcd_cmd(0xB2, (const uint8_t[]){0x0C, 0x0C, 0x00, 0x33, 0x33}, 5);
    lcd_cmd(0xB7, (const uint8_t[]){0x35}, 1);
    lcd_cmd(0xBB, (const uint8_t[]){0x28}, 1);
    lcd_cmd(0xC0, (const uint8_t[]){0x0C}, 1);
    lcd_cmd(0xC2, (const uint8_t[]){0x01, 0xFF}, 2);
    lcd_cmd(0xC3, (const uint8_t[]){0x10}, 1);
    lcd_cmd(0xC4, (const uint8_t[]){0x20}, 1);
    lcd_cmd(0xC6, (const uint8_t[]){0x0F}, 1);
    lcd_cmd(0xD0, (const uint8_t[]){0xA4, 0xA1}, 2);
    lcd_cmd(0xE0, gam_p, 14);
    lcd_cmd(0xE1, gam_n, 14);
    lcd_cmd(0x21, NULL, 0); /* INVON(path-2 结尾) */
    lcd_cmd(0x20, NULL, 0); /* INVOFF(JD9853A 覆写) */
    vTaskDelay(pdMS_TO_TICKS(120));
    lcd_cmd(0x29, NULL, 0); /* DISPON */
    vTaskDelay(pdMS_TO_TICKS(120));

    /* 上电全 GRAM 扫黑:冷启动 GRAM 是雪花,不清会留底 */
    lcd_window(0, 0, LOGICAL_W - 1, LOGICAL_H - 1);
    lcd_cmd(0x2C, NULL, 0);
    memset(s_row_stage, 0, sizeof s_row_stage);
    for (int y = 0; y < LOGICAL_H; y++)
        lcd_raw(s_row_stage, LOGICAL_W * 2);
}

static void backlight_on(void) {
    const ledc_timer_config_t t = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .duty_resolution = LEDC_TIMER_10_BIT,
        .timer_num = LEDC_TIMER_0,
        .freq_hz = 20000,
    };
    ledc_timer_config(&t);
    const ledc_channel_config_t c = {
        .gpio_num = LCD_BL,
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = LEDC_CHANNEL_0,
        .timer_sel = LEDC_TIMER_0,
        .duty = 1023, /* 100% */
    };
    ledc_channel_config(&c);
}

void panel_backlight(bool on) {
    ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, on ? 1023 : 0);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0);
}

esp_err_t panel_init(void) {
    s_flush_mtx = xSemaphoreCreateMutex();
    /* SPI 初始化前保持卡未选中。 */
    gpio_set_level(SD_CS, 1);
    gpio_config_t sd_deselect = {
        .pin_bit_mask = BIT64(SD_CS),
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&sd_deselect);

    const spi_bus_config_t bus = {
        .sclk_io_num = LCD_SCLK,
        .mosi_io_num = LCD_MOSI,
        .miso_io_num = SD_MISO,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = SPI_CHUNK,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(LCD_SPI_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "spi bus");

    const spi_device_interface_config_t dev = {
        .clock_speed_hz = LCD_PCLK_HZ, /* 20MHz:40MHz 坏点前科 */
        .mode = 0,
        .spics_io_num = LCD_CS,
        .queue_size = 2,
    };
    ESP_RETURN_ON_ERROR(spi_bus_add_device(LCD_SPI_HOST, &dev, &s_lcd), TAG, "spi dev");

    /* 冷启动余量:电源轨刚起时面板未稳 */
    vTaskDelay(pdMS_TO_TICKS(350));

    const gpio_config_t io = {
        .pin_bit_mask = BIT64(LCD_DC) | BIT64(LCD_RST) | BIT64(LCD_BL),
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&io);
    gpio_set_level(LCD_DC, 1);
    gpio_set_level(LCD_BL, 0);

    /* 先让卡进入 SPI 模式，再发送首条 LCD 命令。 */
    board_sd_mount();
    lcd_init_sequence();
    backlight_on();
    ESP_LOGI(TAG, "panel up: JD9853A rot1 %dx%d @ %d MHz", LOGICAL_W, LOGICAL_H,
             LCD_PCLK_HZ / 1000000);
    return ESP_OK;
}

static const body_fb_t *local_fb;
static const body_fb_t *banner_fb;
static int banner_x, banner_y;

static void write_rect(const body_fb_t *fb, int x, int y, int w, int h, bool compose_banner) {
    lcd_window(x, y, x + w - 1, y + h - 1);
    lcd_cmd(0x2C, NULL, 0);
    for (int row = y; row < y + h; row++) {
        const uint16_t *pixels = fb->px + (size_t)row * fb->w + x;
        int banner_row = row - banner_y;
        for (int col = 0; col < w; col++) {
            int offset = x + col - banner_x;
            uint16_t pixel = pixels[col];
            if (compose_banner && banner_fb && banner_row >= 0 && banner_row < banner_fb->h &&
                    offset >= 0 && offset < banner_fb->w)
                pixel = banner_fb->px[(size_t)banner_row * banner_fb->w + offset];
            s_row_stage[2 * col] = (uint8_t)(pixel >> 8);
            s_row_stage[2 * col + 1] = (uint8_t)pixel;
        }
        lcd_raw(s_row_stage, (size_t)w * 2);
    }
}

static void flush_rect(const body_fb_t *fb, int x, int y, int w, int h, bool overlay) {
    if (fb == NULL || x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > fb->w || y + h > fb->h)
        return;
    xSemaphoreTake(s_flush_mtx, portMAX_DELAY);
    if (overlay == s_overlay && (overlay || !local_fb || fb == local_fb))
        write_rect(fb, x, y, w, h, !overlay);
    xSemaphoreGive(s_flush_mtx);
}

void panel_show_banner_on(const body_fb_t *banner, const body_fb_t *background, int y) {
    xSemaphoreTake(s_flush_mtx, portMAX_DELAY);
    banner_fb = banner;
    banner_x = banner ? LOGICAL_W - banner->w : 0;
    banner_y = y;
    if (banner && !s_overlay) {
        if (!banner_x)
            write_rect(banner, 0, 0, banner->w, banner->h, false);
        else if (background)
            write_rect(background, banner_x, banner_y, banner->w, banner->h, true);
    }
    xSemaphoreGive(s_flush_mtx);
}

void panel_show_banner(const body_fb_t *banner) {
    panel_show_banner_on(banner, NULL, 0);
}

void panel_set_local(const body_fb_t *fb) {
    xSemaphoreTake(s_flush_mtx, portMAX_DELAY);
    local_fb = fb;
    xSemaphoreGive(s_flush_mtx);
}

void panel_set_overlay(bool active) {
    xSemaphoreTake(s_flush_mtx, portMAX_DELAY);
    s_overlay = active;
    xSemaphoreGive(s_flush_mtx);
}

void panel_flush_rect(const body_fb_t *fb, int x, int y, int w, int h) {
    flush_rect(fb, x, y, w, h, false);
}

void panel_flush_overlay(const body_fb_t *fb) {
    flush_rect(fb, 0, 0, LOGICAL_W, LOGICAL_H, true);
}
