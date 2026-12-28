#include "watcher_display.h"

#include <stdatomic.h>
#include <string.h>

#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "miniz.h"

/* DMA buffer holds 32 full-width rows. Narrow host rectangles may be taller. */
#define DISPLAY_ROWS 32
#define DISPLAY_BYTES (WATCHER_DISPLAY_W * DISPLAY_ROWS * 2)
#define DISPLAY_DMA_TIMEOUT_MS 500

static esp_lcd_panel_handle_t panel;
static SemaphoreHandle_t dma_done, display_lock;
static uint8_t *dma_pixels;
static uint16_t *retained;
/* 为真时只有 App 任务推屏,为假时只有会话任务推屏。两个任务都会读写,所以用原子量。*/
static atomic_bool claimed;
static atomic_uint redraw_epoch;
static bool dma_fault, lamp_on;

static bool color_done(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *event, void *ctx)
{
    BaseType_t woke = pdFALSE;
    xSemaphoreGiveFromISR(dma_done, &woke);
    return woke == pdTRUE;
}

esp_err_t watcher_display_init(void)
{
    dma_done = xSemaphoreCreateBinary();
    display_lock = xSemaphoreCreateMutex();
    dma_pixels = heap_caps_malloc(DISPLAY_BYTES, MALLOC_CAP_DMA);
    if (!dma_done || !display_lock || !dma_pixels)
        return ESP_ERR_NO_MEM;
    esp_lcd_panel_handle_t display;
    esp_lcd_panel_io_handle_t io;
    esp_err_t result = bsp_display_init(&display, &io);
    if (result == ESP_OK) {
        panel = display;
        const esp_lcd_panel_io_callbacks_t callbacks = {.on_color_trans_done = color_done};
        result = esp_lcd_panel_io_register_event_callbacks(io, &callbacks, NULL);
    }
    if (result != ESP_OK)
        return result;
    /* 分不到时 App 退出后不重画,不影响其余功能。*/
    retained = heap_caps_calloc(WATCHER_DISPLAY_W * WATCHER_DISPLAY_H, sizeof *retained,
                                MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    return ESP_OK;
}

unsigned watcher_display_redraw_epoch(void)
{
    return atomic_load(&redraw_epoch);
}

static bool dma_available(void)
{
    if (dma_fault && xSemaphoreTake(dma_done, 0) == pdTRUE)
        dma_fault = false;
    return !dma_fault;
}

static int submit(int x, int y, int w, int h)
{
    // The LCD driver owns the buffer until its completion callback arrives.
    if (dma_fault || esp_lcd_panel_draw_bitmap(panel, x, y, x + w, y + h, dma_pixels) != ESP_OK)
        return -1;
    if (xSemaphoreTake(dma_done, pdMS_TO_TICKS(DISPLAY_DMA_TIMEOUT_MS)) != pdTRUE) {
        dma_fault = true;
        return -1;
    }
    return 0;
}

/* The panel expects big-endian RGB565. App and retained canvases are little-endian. */
static int push(const uint8_t *source, int stride, int x, int y, int w, int h)
{
    if (!dma_available())
        return -1;
    for (int row = 0; row < h; row += DISPLAY_ROWS) {
        int rows = h - row < DISPLAY_ROWS ? h - row : DISPLAY_ROWS;
        for (int r = 0; r < rows; r++) {
            const uint8_t *in = source + (size_t)(row + r) * stride * 2;
            uint8_t *out = dma_pixels + (size_t)r * w * 2;
            for (int i = 0; i < w * 2; i += 2) {
                out[i] = in[i + 1];
                out[i + 1] = in[i];
            }
        }
        if (submit(x, y + row, w, rows))
            return -1;
    }
    return 0;
}

/* 把刚收到的一块 Body 画面按小端存进保留帧缓冲。panel_order:块里是否已是面板字节序。*/
static void remember(const body_canvas_t *canvas, const uint8_t *block, int panel_order)
{
    for (int row = 0; row < canvas->h; row++) {
        const uint8_t *in = block + (size_t)row * canvas->w * 2;
        uint8_t *out = (uint8_t *)(retained + (size_t)(canvas->y + row) * WATCHER_DISPLAY_W + canvas->x);
        for (int i = 0; i < canvas->w * 2; i += 2) {
            out[i] = in[i + panel_order];
            out[i + 1] = in[i + 1 - panel_order];
        }
    }
}

static int blit_locked(const body_canvas_t *canvas)
{
    if (atomic_load(&claimed) || lamp_on)
        return BODY_BLIT_BUSY;
    if (!dma_available() || !canvas->w || !canvas->h || canvas->x + canvas->w > WATCHER_DISPLAY_W ||
        canvas->y + canvas->h > WATCHER_DISPLAY_H)
        return -1;
    size_t bytes = (size_t)canvas->w * canvas->h * 2;
    if (bytes > DISPLAY_BYTES)
        return -1;
    if (canvas->codec == BODY_CODEC_ZLIB565) {
        if (tinfl_decompress_mem_to_mem(dma_pixels, bytes, canvas->pixels, canvas->pixlen,
                                        TINFL_FLAG_PARSE_ZLIB_HEADER) != bytes ||
            submit(canvas->x, canvas->y, canvas->w, canvas->h))
            return -1;
        if (retained)
            remember(canvas, dma_pixels, 1);
    } else if (canvas->codec == BODY_CODEC_RAW && canvas->pixlen == bytes) {
        if (push(canvas->pixels, canvas->w, canvas->x, canvas->y, canvas->w, canvas->h))
            return -1;
        if (retained)
            remember(canvas, canvas->pixels, 0);
    } else {
        return -1;
    }
    return 0;
}

int watcher_display_blit(void *ctx, const body_canvas_t *canvas)
{
    (void)ctx;
    xSemaphoreTake(display_lock, portMAX_DELAY);
    int result = blit_locked(canvas);
    xSemaphoreGive(display_lock);
    return result;
}

static bool lamp_locked(bool enabled)
{
    if (atomic_load(&claimed))
        return !enabled;
    if (enabled == lamp_on)
        return true;
    if (!dma_available())
        return false;
    atomic_fetch_add(&redraw_epoch, 1);
    if (enabled) {
        memset(dma_pixels, 0xff, DISPLAY_BYTES);
        for (int y = 0; y < WATCHER_DISPLAY_H; y += DISPLAY_ROWS) {
            int rows = WATCHER_DISPLAY_H - y;
            if (rows > DISPLAY_ROWS)
                rows = DISPLAY_ROWS;
            if (submit(0, y, WATCHER_DISPLAY_W, rows))
                return false;
        }
    } else if (retained && push((const uint8_t *)retained, WATCHER_DISPLAY_W, 0, 0,
                                WATCHER_DISPLAY_W, WATCHER_DISPLAY_H)) {
        return false;
    }
    lamp_on = enabled;
    return true;
}

bool watcher_display_lamp(bool enabled)
{
    xSemaphoreTake(display_lock, portMAX_DELAY);
    bool result = lamp_locked(enabled);
    xSemaphoreGive(display_lock);
    return result;
}

void watcher_display_claim(void)
{
    xSemaphoreTake(display_lock, portMAX_DELAY);
    lamp_on = false;
    atomic_store(&claimed, true);
    xSemaphoreGive(display_lock);
}

void watcher_display_release(void)
{
    xSemaphoreTake(display_lock, portMAX_DELAY);
    /* 先重画再交还:交还之后会话任务才会往屏上推 Body 画面。从未收到过画面时,保留帧缓冲还是清零的黑屏。*/
    if (retained)
        push((const uint8_t *)retained, WATCHER_DISPLAY_W, 0, 0, WATCHER_DISPLAY_W, WATCHER_DISPLAY_H);
    atomic_fetch_add(&redraw_epoch, 1);
    atomic_store(&claimed, false);
    xSemaphoreGive(display_lock);
}

int watcher_display_push(const uint16_t *pixels, int x, int y, int w, int h)
{
    xSemaphoreTake(display_lock, portMAX_DELAY);
    int result = push((const uint8_t *)pixels, w, x, y, w, h);
    xSemaphoreGive(display_lock);
    return result;
}

int watcher_display_push_home(const uint16_t *pixels, int x, int y, int w, int h)
{
    xSemaphoreTake(display_lock, portMAX_DELAY);
    int result = atomic_load(&claimed) || lamp_on ? -1 :
        push((const uint8_t *)pixels, w, x, y, w, h);
    xSemaphoreGive(display_lock);
    return result;
}
