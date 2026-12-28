#pragma once

#include <stdbool.h>
#include <stdint.h>

enum { LCD_BUTTON_USR2 = 1, LCD_BUTTON_USR1 = 2, LCD_BUTTON_HOLD_US = 650000 };

typedef struct {
    uint8_t raw, stable;
    uint32_t changed_ms;
} lcd_button_debounce_t;

static inline uint8_t lcd_button_sample(lcd_button_debounce_t *state, uint8_t raw, uint32_t now) {
    if (state->raw != raw) {
        state->raw = raw;
        state->changed_ms = now;
    }
    if (now - state->changed_ms >= 25)
        state->stable = raw;
    return state->stable;
}

typedef struct {
    uint8_t raw, stable;
    bool system, cancelled;
} lcd_button_route_t;

static inline void lcd_button_handoff(lcd_button_route_t *route) {
    route->cancelled = route->system || route->raw || route->stable;
}

/* Cancellation remains visible through the final release so it cannot fire an action. */
static inline uint8_t lcd_button_route(lcd_button_route_t *route, uint8_t raw, uint8_t stable,
                                       bool system, bool *suspended) {
    route->raw = raw;
    route->stable = stable;
    route->system = system;
    if (system)
        route->cancelled = true;
    *suspended = route->cancelled;
    if (!system && !raw && !stable)
        route->cancelled = false;
    return *suspended ? 0 : stable;
}
