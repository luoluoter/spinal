/* board.h — XIAO ESP32-S3 + 1.47" Touch LCD 扩展板引脚与板级事实。
 * 事实来源:openring ports/xiao_s3/board.h(真机验证过的值,冻结参照物)。*/
#pragma once

/* 面板:JD9853A(非 ST7789 —— Seeed 官方 Seeed_GFX2 Driver_JD9853A 路径),
 * 原生竖屏 172×320,横屏(rot1 MADCTL=0x28 MV|BGR)逻辑 320×172。*/
#define LCD_NATIVE_W 172
#define LCD_NATIVE_H 320
#define LOGICAL_W 320 /* rot1 横屏 */
#define LOGICAL_H 172

#define LCD_SPI_HOST SPI2_HOST
#define LCD_CS 3                       /* D2  */
#define LCD_DC 4                       /* D3  */
#define LCD_SCLK 7                     /* D8  */
#define LCD_MOSI 9                     /* D10 */
#define LCD_RST 13                     /* D17,与触摸复位共用 */
#define LCD_BL 12                      /* D18,高有效,LEDC PWM */
#define LCD_PCLK_HZ (30 * 1000 * 1000) /* 40MHz 坏点前科;30MHz 未试——END 整帧刷需 <16ms 扫描窗 */

#define SD_CS 43   /* D6, microSD 和 LCD 各自有片选 */
#define SD_MISO 8  /* D9, 仅 microSD 回传数据 */

#define MIC_CLK 1        /* D0, PDM clock out */
#define MIC_DATA 2       /* D1, PDM data in   */
#define USR1_BTN 11      /* D19, active low */
#define USR2_BTN 42      /* D15, active low */
#define BATT_ADC_GPIO 10 /* XIAO ESP32-S3 Plus D16, 分压 316k/160k */

#define I2C_SDA 5       /* D4 */
#define I2C_SCL 6       /* D5 */
#define TOUCH_ADDR 0x63 /* AXS5106L */

/* JD9853A 官方旋转表(BGR 位 0x08 固定);body 钉死 rot1 横屏 */
#define ROT1_MADCTL 0x28
#define ROT1_COLSTART 0
#define ROT1_ROWSTART 34
