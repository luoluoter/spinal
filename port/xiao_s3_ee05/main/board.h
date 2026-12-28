/* board.h — XIAO ePaper DIY Kit EE05(XIAO ESP32-S3 Plus)+ 4.26" 800x480 SSD1677.
 * 引脚双源交叉验证:Seeed_GFX(USE_XIAO_EPAPER_DISPLAY_BOARD_EE05)× 官方原理图 Ex05_V1.0。
 * 主控 = Plus 变体:16MB flash + 8MB PSRAM(标准版 8MB flash,勿配错——变体陷阱)。 */
#pragma once

/* 面板:SSD1677(Solomon),单色 800x480,NEW RAM=0x24 / OLD RAM=0x26,
 * BUSY 高电平 = 忙(Seeed_GFX CHECK_BUSY 等高);Seeed 流程 = 每次更新后深睡 0x10 0x01,
 * 唤醒 = RST 脉冲 + 全量重初始化(EPD_SLPOUT 不可用,0xFF 标记)。 */
#define LOGICAL_W 800
#define LOGICAL_H 480

#define EPD_SPI_HOST SPI2_HOST
#define EPD_CS 44   /* D7  */
#define EPD_DC 10   /* D16 */
#define EPD_SCLK 7  /* D8  */
#define EPD_MOSI 9  /* D10 */
#define EPD_RST 38  /* D11 */
#define EPD_BUSY 4  /* D3,输入,高 = 忙 */
#define EPD_PWR_EN 43 /* D6,面板电源轨 TPS22916 使能,高有效 */

#define BTN1_GPIO 2 /* D1,低有效(外部 10K 上拉 + 300pF) */
#define BTN2_GPIO 3 /* D2,低有效 */
#define BTN3_GPIO 8 /* D9,低有效 */

#define BATT_ADC_GPIO 1  /* D0, ADC1_CH0(ADC1 与 WiFi 不互斥,可随时读) */
#define BATT_ADC_EN 39   /* D12, 高 = 接通分压(10K/10K,2:1) */
#define BATT_DIV_NUM 2   /* mv = pin_mv * 2 */
#define BATT_DIV_DEN 1

/* SSD1677 RAM 全推一次 = 480 行 x 100B = 48000B;SPI 8MHz 分块事务 */
#define EPD_SPI_HZ (8 * 1000 * 1000)
#define EPD_SPI_CHUNK 4092
