#ifndef BODY_PANEL_H
#define BODY_PANEL_H
#include <stdbool.h>
#include "esp_err.h"
#include "fb.h"

/* SSD1677 4.26" ePaper,刷新节拍器架构(lcd147 同接口,语义差在玻璃层背压):
 * flush = 落 mono 影子 + 标脏 + 通知;真正上屏由刷新任务在 BUSY 空闲时执行。
 * 普通局刷会定期全刷，阅读快刷由中键手动清残影。 */
esp_err_t panel_init(void);

/* RGB565 -> 1bpp 量化落影子 + 标脏;立即返回,不等待玻璃。
 * 返回 0 = 已受理(不失败:脏区合并兜底整屏,永不丢块)。 */
void panel_flush_rect(const body_fb_t *fb, int x, int y, int w, int h);

typedef enum {
    PANEL_IDLE, PANEL_QUEUED, PANEL_REFRESHING, PANEL_COMPLETE, PANEL_TIMEOUT, PANEL_SPI_ERROR,
    PANEL_INCOMPLETE
} panel_refresh_t;

void panel_submit(const body_fb_t *fb, uint32_t ticket);
void panel_submit_fast(const body_fb_t *fb, uint32_t ticket);
bool panel_reading_visible(void);
void panel_clear_reading(void);
void panel_submit_region(const body_fb_t *fb, uint32_t ticket, int x, int y, int w, int h);
/* Use the tracked differential waveform without taking over the reader's B2 action. */
void panel_submit_region_fast(const body_fb_t *fb, uint32_t ticket, int x, int y, int w, int h);
void panel_reject(uint32_t ticket);
panel_refresh_t panel_status(uint32_t *ticket);

#endif
