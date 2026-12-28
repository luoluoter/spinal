#pragma once

enum system_swipe { SYSTEM_TAP, SYSTEM_UP, SYSTEM_DOWN, SYSTEM_LEFT, SYSTEM_RIGHT };

static inline enum system_swipe system_swipe_from(int dx, int dy) {
    unsigned ax = dx < 0 ? -dx : dx;
    unsigned ay = dy < 0 ? -dy : dy;
    if (ax < 24 && ay < 24)
        return SYSTEM_TAP;
    if (ax > ay)
        return dx < 0 ? SYSTEM_LEFT : SYSTEM_RIGHT;
    return dy < 0 ? SYSTEM_UP : SYSTEM_DOWN;
}
