#ifndef EE05_CANVAS_ABI_H
#define EE05_CANVAS_ABI_H

#include <stdint.h>

#define EE05_CANVAS_ABI 0x45453036u
#define EE05_CALENDAR_ABI 0x45453037u
#define EE05_CALENDAR_STATUS_ABI 0x45453038u
#define EE05_CALENDAR_SYNC_ABI 0x45453039u
enum { EE05_DESCRIBE, EE05_START, EE05_STOP, EE05_TICK };
enum { EE05_FRAME_INVALID, EE05_FRAME_DRAWN, EE05_FRAME_UNCHANGED, EE05_FRAME_HEADER };
enum { EE05_MODE_SERIAL, EE05_MODE_WIFI, EE05_MODE_AP, EE05_MODE_BLE };
enum { EE05_HEADER_X = 420, EE05_HEADER_Y = 20, EE05_HEADER_W = 336, EE05_HEADER_H = 64 };

typedef struct {
    uint16_t *pixels; /* Borrowed RGB565 canvas, valid only during EE05_START. */
    uint32_t width, height;
} ee05_canvas_t;

typedef struct {
    ee05_canvas_t canvas;
    uint16_t year;
    uint8_t month, day;
    uint8_t result; /* App writes EE05_FRAME_*; the ELF loader discards return values. */
    uint8_t mode, usb_host, battery_pct; /* 255 = no usable battery reading. */
    uint8_t clock_synced;
} ee05_calendar_frame_t;

#endif
