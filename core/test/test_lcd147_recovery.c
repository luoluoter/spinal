#include "../../port/xiao_s3_lcd147/main/recovery_gesture.h"
#include "../../port/xiao_s3_lcd147/main/button_route.h"

#include "../../port/xiao_s3_lcd147/main/system_touch.h"
#include <stdio.h>

#define CHECK(condition)                                                                           \
    do {                                                                                           \
        if (!(condition)) {                                                                        \
            fprintf(stderr, "line %d\n", __LINE__);                                                \
            return 1;                                                                              \
        }                                                                                          \
    } while (0)

static int test_button_route(void) {
    lcd_button_debounce_t debounce = {0};
    CHECK(lcd_button_sample(&debounce, LCD_BUTTON_USR1, 10) == 0);
    CHECK(lcd_button_sample(&debounce, 0, 20) == 0);
    CHECK(lcd_button_sample(&debounce, LCD_BUTTON_USR1, 30) == 0);
    CHECK(lcd_button_sample(&debounce, LCD_BUTTON_USR1, 54) == 0);
    CHECK(lcd_button_sample(&debounce, LCD_BUTTON_USR1, 55) == LCD_BUTTON_USR1);

    lcd_button_route_t route = {0};
    bool suspended;
    CHECK(lcd_button_route(&route, 1, 1, false, &suspended) == 1 && !suspended);
    lcd_button_handoff(&route);
    CHECK(lcd_button_route(&route, 1, 1, false, &suspended) == 0 && suspended);
    CHECK(lcd_button_route(&route, 0, 1, false, &suspended) == 0 && suspended);
    CHECK(lcd_button_route(&route, 0, 0, false, &suspended) == 0 && suspended);
    CHECK(lcd_button_route(&route, 2, 2, false, &suspended) == 2 && !suspended);
    CHECK(lcd_button_route(&route, 3, 3, true, &suspended) == 0 && suspended);
    CHECK(lcd_button_route(&route, 2, 2, false, &suspended) == 0 && suspended);
    CHECK(lcd_button_route(&route, 0, 0, false, &suspended) == 0 && suspended);
    CHECK(lcd_button_route(&route, 1, 1, false, &suspended) == 1 && !suspended);
    CHECK(lcd_button_route(&route, 0, 0, false, &suspended) == 0 && !suspended);

    /* A switch during debounce cancels the in-flight press as well. */
    CHECK(lcd_button_route(&route, 1, 0, false, &suspended) == 0 && !suspended);
    lcd_button_handoff(&route);
    CHECK(lcd_button_route(&route, 1, 1, false, &suspended) == 0 && suspended);
    CHECK(lcd_button_route(&route, 0, 0, false, &suspended) == 0 && suspended);
    return 0;
}

int main(void) {
    CHECK(system_swipe_from(7, -8) == SYSTEM_TAP);
    CHECK(system_swipe_from(5, -42) == SYSTEM_UP);
    CHECK(system_swipe_from(-8, 32) == SYSTEM_DOWN);
    CHECK(system_swipe_from(-40, 6) == SYSTEM_LEFT);
    CHECK(system_swipe_from(28, -7) == SYSTEM_RIGHT);

    CHECK(test_button_route() == 0);
    recovery_gesture_t g = {0};
    CHECK(!recovery_step(&g, 1000, true, false));
    CHECK(!recovery_step(&g, 5999, true, false) && !recovery_visible(&g));
    CHECK(!recovery_step(&g, 6000, true, false) && recovery_visible(&g));
    CHECK(!recovery_step(&g, 6100, false, false));
    CHECK(!recovery_step(&g, 6200, false, true));
    CHECK(!recovery_step(&g, 9199, false, true));
    CHECK(recovery_step(&g, 9200, false, true));
    CHECK(!recovery_step(&g, 9500, false, true));

    g = (recovery_gesture_t){0};
    CHECK(!recovery_step(&g, 100, true, false));
    CHECK(!recovery_step(&g, 5100, true, false) && recovery_visible(&g));
    CHECK(!recovery_step(&g, 5200, true, true) && !recovery_visible(&g));
    CHECK(!recovery_step(&g, 10000, false, true));
    CHECK(!recovery_step(&g, 10001, false, false));

    CHECK(!recovery_step(&g, 11000, true, false));
    CHECK(!recovery_step(&g, 16000, true, false));
    CHECK(!recovery_step(&g, 16020, false, false));
    CHECK(!recovery_step(&g, 27900, false, true));
    CHECK(!recovery_step(&g, 28000, false, true) && !recovery_visible(&g));

    g = (recovery_gesture_t){0};
    CHECK(!recovery_step(&g, UINT32_MAX - 4000, true, false));
    CHECK(!recovery_step(&g, 999, true, false) && recovery_visible(&g));
    CHECK(!recovery_step(&g, 1100, false, false));
    CHECK(!recovery_step(&g, 1200, false, true));
    CHECK(!recovery_step(&g, 2000, false, false));
    CHECK(!recovery_step(&g, 2200, false, true));
    CHECK(recovery_step(&g, 5200, false, true));
    return 0;
}
