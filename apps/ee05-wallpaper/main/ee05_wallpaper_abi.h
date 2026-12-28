#ifndef EE05_WALLPAPER_ABI_H
#define EE05_WALLPAPER_ABI_H

#include "ee05_canvas_abi.h"

#define EE05_WALLPAPER_ABI 0x45453039u
#define EE05_WALLPAPER_FIVE_SLOTS_ABI 0x4545303au

enum {
    EE05_WALLPAPER_SLOTS = 5,
    EE05_WALLPAPER_WIDTH = 800,
    EE05_WALLPAPER_HEIGHT = 480,
    EE05_WALLPAPER_BYTES = EE05_WALLPAPER_WIDTH * EE05_WALLPAPER_HEIGHT / 8,
};

enum {
    EE05_WALLPAPER_STAY, EE05_WALLPAPER_PREVIOUS, EE05_WALLPAPER_NEXT,
    EE05_WALLPAPER_SELECT,
};

enum {
    EE05_WALLPAPER_INVALID, EE05_WALLPAPER_DRAWN, EE05_WALLPAPER_UNCHANGED,
    EE05_WALLPAPER_EMPTY, EE05_WALLPAPER_READ_FAILED,
};

/* Slots are 1–5. Zero means no previous selection. */
typedef struct {
    ee05_canvas_t canvas;
    /* Returns a validated EE05_WALLPAPER_BYTES bitmap valid for this invocation, or NULL. */
    const uint8_t *(*read_slot)(void *context, uint8_t slot);
    void *context;
    uint8_t available_mask;
    uint8_t selected_slot;
    uint8_t action;
    uint8_t requested_slot;
    uint8_t result;
} ee05_wallpaper_frame_t;

#endif
