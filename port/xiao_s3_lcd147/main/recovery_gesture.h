#ifndef LCD147_RECOVERY_GESTURE_H
#define LCD147_RECOVERY_GESTURE_H

#include <stdbool.h>
#include <stdint.h>

enum { RECOVERY_USR1_HOLD_MS = 5000 };

enum recovery_phase {
    RECOVERY_IDLE,
    RECOVERY_ARMING,
    RECOVERY_RELEASE_FIRST,
    RECOVERY_WAIT_SECOND,
    RECOVERY_CONFIRMING,
    RECOVERY_LOCKED
};

typedef struct {
    enum recovery_phase phase;
    uint32_t since;
    uint32_t armed_at;
} recovery_gesture_t;

static inline bool recovery_visible(const recovery_gesture_t *g) {
    return g->phase >= RECOVERY_RELEASE_FIRST && g->phase <= RECOVERY_CONFIRMING;
}

/* Elapsed differences tolerate unsigned millisecond counter rollover. */
static inline bool recovery_step(recovery_gesture_t *g, uint32_t now, bool first, bool second) {
    if (recovery_visible(g) && now - g->armed_at >= 12000) {
        g->phase = RECOVERY_LOCKED;
        return false;
    }
    switch (g->phase) {
    case RECOVERY_IDLE:
        if (first && !second) {
            g->since = now;
            g->phase = RECOVERY_ARMING;
        } else if (second) {
            g->phase = RECOVERY_LOCKED;
        }
        break;
    case RECOVERY_ARMING:
        if (!first || second) {
            g->phase = RECOVERY_LOCKED;
        } else if (now - g->since >= RECOVERY_USR1_HOLD_MS) {
            g->armed_at = now;
            g->phase = RECOVERY_RELEASE_FIRST;
        }
        break;
    case RECOVERY_RELEASE_FIRST:
        if (second)
            g->phase = RECOVERY_LOCKED;
        else if (!first)
            g->phase = RECOVERY_WAIT_SECOND;
        break;
    case RECOVERY_WAIT_SECOND:
        if (first) {
            g->phase = RECOVERY_LOCKED;
        } else if (second) {
            g->since = now;
            g->phase = RECOVERY_CONFIRMING;
        }
        break;
    case RECOVERY_CONFIRMING:
        if (first) {
            g->phase = RECOVERY_LOCKED;
        } else if (!second) {
            g->phase = RECOVERY_WAIT_SECOND;
        } else if (now - g->since >= 3000) {
            g->phase = RECOVERY_LOCKED;
            return true;
        }
        break;
    case RECOVERY_LOCKED:
        if (!first && !second)
            g->phase = RECOVERY_IDLE;
        break;
    }
    return false;
}

#endif
