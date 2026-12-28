#pragma once

#include <stdbool.h>
#include <stdint.h>

typedef enum {
    CHILD_IDLE, CHILD_HOLDING, CHILD_RELEASE, CHILD_CONFIRM, CHILD_WAIT_CLEAR,
} child_lock_phase_t;

typedef struct {
    child_lock_phase_t phase;
    uint32_t since;
} child_lock_gesture_t;

static inline bool child_lock_visible(const child_lock_gesture_t *g) {
    return g->phase == CHILD_RELEASE || g->phase == CHILD_CONFIRM;
}

static inline bool child_lock_step(child_lock_gesture_t *g, uint32_t now,
                                   bool first, bool second, bool recovery) {
    if (recovery || (child_lock_visible(g) && now - g->since >= 12000)) {
        g->phase = CHILD_WAIT_CLEAR;
        return false;
    }
    switch (g->phase) {
    case CHILD_IDLE:
        if (first && second) {
            g->since = now;
            g->phase = CHILD_HOLDING;
        }
        break;
    case CHILD_HOLDING:
        if (!first || !second)
            g->phase = CHILD_WAIT_CLEAR;
        else if (now - g->since >= 5000) {
            g->since = now;
            g->phase = CHILD_RELEASE;
        }
        break;
    case CHILD_RELEASE:
        if (!first && !second)
            g->phase = CHILD_CONFIRM;
        break;
    case CHILD_CONFIRM:
        if (first || second) {
            g->phase = CHILD_WAIT_CLEAR;
            return true;
        }
        break;
    case CHILD_WAIT_CLEAR:
        if (!first && !second)
            g->phase = CHILD_IDLE;
        break;
    }
    return false;
}
