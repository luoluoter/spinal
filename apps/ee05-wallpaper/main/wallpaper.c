#include "ee05_wallpaper_abi.h"
#include <stdbool.h>

static bool available(uint8_t mask, unsigned slot) {
    return slot >= 1 && slot <= EE05_WALLPAPER_SLOTS && (mask & (1u << (slot - 1)));
}

static unsigned next_slot(const ee05_wallpaper_frame_t *frame) {
    bool reverse = frame->action == EE05_WALLPAPER_PREVIOUS;
    unsigned slot = frame->selected_slot;
    if (slot < 1 || slot > EE05_WALLPAPER_SLOTS)
        slot = reverse ? 1 : EE05_WALLPAPER_SLOTS;
    for (unsigned step = 0; step < EE05_WALLPAPER_SLOTS; step++) {
        if (reverse)
            slot = slot == 1 ? EE05_WALLPAPER_SLOTS : slot - 1;
        else
            slot = slot == EE05_WALLPAPER_SLOTS ? 1 : slot + 1;
        if (available(frame->available_mask, slot))
            return slot;
    }
    return 0;
}

static void draw_bitmap(ee05_wallpaper_frame_t *frame, const uint8_t *bitmap) {
    uint16_t *pixel = frame->canvas.pixels;
    for (unsigned i = 0; i < EE05_WALLPAPER_BYTES; i++) {
        for (unsigned bit = 0x80; bit; bit >>= 1)
            *pixel++ = bitmap[i] & bit ? 0xffff : 0;
    }
}

int main(int operation, char **args) {
    if (operation == EE05_DESCRIBE) {
        *(uint32_t *)args[0] = EE05_WALLPAPER_FIVE_SLOTS_ABI;
        return 0;
    }
    if (operation == EE05_STOP)
        return 0;
    if (operation != EE05_START && operation != EE05_TICK)
        return -1;

    ee05_wallpaper_frame_t *frame = (ee05_wallpaper_frame_t *)args[0];
    frame->result = EE05_WALLPAPER_INVALID;
    if (!frame->canvas.pixels || !frame->read_slot || frame->canvas.width != EE05_WALLPAPER_WIDTH ||
        frame->canvas.height != EE05_WALLPAPER_HEIGHT || frame->action > EE05_WALLPAPER_SELECT)
        return 0;

    unsigned slot = frame->selected_slot;
    if (frame->action == EE05_WALLPAPER_SELECT) {
        slot = frame->requested_slot;
        if (slot < 1 || slot > EE05_WALLPAPER_SLOTS)
            return 0;
    } else if (frame->action != EE05_WALLPAPER_STAY || !available(frame->available_mask, slot)) {
        slot = next_slot(frame);
    }
    if (!available(frame->available_mask, slot)) {
        frame->result = EE05_WALLPAPER_EMPTY;
        return 0;
    }
    if (operation == EE05_TICK && slot == frame->selected_slot && frame->action != EE05_WALLPAPER_SELECT) {
        frame->result = EE05_WALLPAPER_UNCHANGED;
        return 0;
    }

    const uint8_t *bitmap = frame->read_slot(frame->context, slot);
    if (!bitmap) {
        frame->result = EE05_WALLPAPER_READ_FAILED;
        return 0;
    }
    draw_bitmap(frame, bitmap);
    frame->selected_slot = slot;
    frame->result = EE05_WALLPAPER_DRAWN;
    return 0;
}
