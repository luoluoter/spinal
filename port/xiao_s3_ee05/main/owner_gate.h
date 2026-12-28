#pragma once
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

/* Only RAM. A USB disconnect, a failed comparison or a timeout consumes the request. */
enum { OWNER_CLAIM = 1, OWNER_RELEASE, OWNER_RESET, OWNER_MAX = 92 + 120 };
typedef struct {
    const void *session;
    uint32_t start, hold, boot, generation;
    uint8_t action, size, data[OWNER_MAX];
    bool armed, holding, approved;
} owner_gate_t;

static inline bool owner_expired(const owner_gate_t *g, uint32_t now) {
    return (uint32_t)(now - g->start) >= 60000;
}

static inline bool owner_matches(const owner_gate_t *g, const void *session, uint32_t now,
                                  uint32_t boot, uint32_t generation, uint8_t action,
                                  const uint8_t *data, size_t size) {
    return g->session && session == g->session && !owner_expired(g, now) &&
        boot == g->boot && generation == g->generation && g->action == action &&
        size == g->size && !memcmp(data, g->data, size);
}

static inline bool owner_press(owner_gate_t *g, uint32_t now, uint8_t buttons, bool visible) {
    if (owner_expired(g, now) || (buttons & 5))
        return false;
    if (!visible) {
        g->armed = g->holding = g->approved = false;
    } else if (!buttons) {
        g->armed = true;
        g->holding = false;
    } else if (buttons == 2 && g->armed) {
        if (!g->holding) {
            g->hold = now;
            g->holding = true;
        }
        if ((uint32_t)(now - g->hold) >= (g->action == OWNER_RESET ? 5000u : 2000u))
            g->approved = true;
    }
    return true;
}
