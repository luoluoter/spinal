#include "recovery.h"

#include <stdatomic.h>

#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "board.h"
#include "app_runtime.h"
#include "board_app.h"
#include "button_route.h"
#include "child_lock_gesture.h"
#include "canvas_elf.h"
#include "link.h"
#include "panel.h"
#include "recovery_gesture.h"
#include "ui.h"

extern void device_restore_display(void);

static atomic_bool touch_suspended;

bool recovery_input_suspended(void) { return atomic_load(&touch_suspended); }

static void canvas_touch_task(void *arg) {
    (void)arg;
    TickType_t wake = xTaskGetTickCount();
    for (;;) {
        if (!atomic_load(&touch_suspended) &&
            board_app_canvas_active())
            canvas_elf_sample_touch();
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(10));
    }
}

static void recovery_task(void *arg) {
    (void)arg;
    recovery_gesture_t gesture = {0};
    child_lock_gesture_t child = {0};
    body_app_exit_t exit_gesture = {0};
    unsigned countdown_target = 0;
    uint32_t countdown_drawn = 0;
    body_fb_t *overlay = NULL;
    int shown = 0;
    lcd_button_debounce_t debounce = {0};
    TickType_t wake = xTaskGetTickCount();
    for (;;) {
        uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
        uint8_t raw = (gpio_get_level(USR1_BTN) == 0 ? LCD_BUTTON_USR1 : 0) |
                      (gpio_get_level(USR2_BTN) == 0 ? LCD_BUTTON_USR2 : 0);
        uint8_t stable = lcd_button_sample(&debounce, raw, now);
        bool first = (stable & LCD_BUTTON_USR1) != 0;
        bool second = (stable & LCD_BUTTON_USR2) != 0;
        /* Camera owns a standalone shutter press, including its long-press action.
         * Finish an already visible system prompt before passing keys back. */
        bool recovery_open = recovery_visible(&gesture);
        bool camera_owns_key = board_app_camera_active() && !recovery_open;
        if (camera_owns_key)
            gesture = (recovery_gesture_t){0};
        bool recover = !camera_owns_key && (child.phase == CHILD_IDLE || recovery_open) &&
                       recovery_step(&gesture, now, first, second);
        bool show_recovery = recovery_visible(&gesture);
        bool toggle_lock = child_lock_step(&child, now, first, second, show_recovery || recover);
        bool show_child = child_lock_visible(&child);
        bool can_exit = board_app_active() && !board_app_child_locked();
        bool exit_confirmed = body_app_exit_step(&exit_gesture, now, first, second,
                                                !can_exit || show_recovery || recover || show_child);
        bool show_exit = exit_gesture.phase == BODY_APP_EXIT_RELEASE ||
                         exit_gesture.phase == BODY_APP_EXIT_CONFIRM;
        bool reserve = recover || show_recovery || child.phase != CHILD_IDLE ||
                       exit_gesture.phase != BODY_APP_EXIT_IDLE;
        bool chord = (raw & (LCD_BUTTON_USR1 | LCD_BUTTON_USR2)) ==
                     (LCD_BUTTON_USR1 | LCD_BUTTON_USR2);
        atomic_store(&touch_suspended, reserve || chord);
        board_app_route_buttons(raw, stable, reserve || chord);
        bool exit_holding = exit_gesture.phase == BODY_APP_EXIT_HOLD;
        bool usb_holding = gesture.phase == RECOVERY_ARMING && first && !second && !show_child &&
                           (!board_app_menu_visible() || now - gesture.since >= 2000);
        unsigned target = exit_holding ? BODY_APP_EXIT_HOLD_MS :
                          usb_holding ? RECOVERY_USR1_HOLD_MS : 0;
        if (target && (target != countdown_target || now - countdown_drawn >= 100)) {
            board_app_system_countdown(exit_holding ? UI_KEY_BOTH : UI_KEY_LOWER,
                                       now - (exit_holding ? exit_gesture.since_ms : gesture.since),
                                       target);
            countdown_drawn = now;
        } else if (!target && countdown_target) {
            if (show_exit || show_recovery || show_child)
                panel_show_banner(NULL);
            else
                board_app_system_countdown(UI_KEY_NONE, 0, 0);
        }
        countdown_target = target;
        if (recover) {
            esp_err_t result = link_store_nerve("serial");
            if (result == ESP_OK) {
                ui_recovery_show(overlay, "USB SERIAL SAVED", "RESTARTING...");
                vTaskDelay(pdMS_TO_TICKS(350));
                esp_restart();
            }
            ESP_LOGE("recovery", "Cannot save serial mode: %s", esp_err_to_name(result));
            ui_recovery_show(overlay, "USB SAVE FAILED", "RELEASE KEYS TO RETRY");
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
        if (show_recovery || show_child || show_exit) {
            if (!overlay) {
                overlay = body_fb_new(LOGICAL_W, LOGICAL_H);
                if (overlay)
                    panel_set_overlay(true);
                else {
                    gesture.phase = RECOVERY_LOCKED;
                    child.phase = CHILD_WAIT_CLEAR;
                    exit_gesture.phase = BODY_APP_EXIT_CLEAR;
                }
            }
            int page = show_recovery ? (int)gesture.phase :
                       show_child ? 10 + (int)child.phase : 20;
            if (overlay && shown != page) {
                shown = page;
                if (show_recovery) {
                    const char *upper = gesture.phase == RECOVERY_WAIT_SECOND ? "HOLD 3 SEC" :
                                        gesture.phase == RECOVERY_CONFIRMING ? "KEEP HOLDING" : NULL;
                    const char *lower = gesture.phase == RECOVERY_RELEASE_FIRST ? "RELEASE" : NULL;
                    ui_key_prompt(overlay, "SWITCH TO USB SERIAL", upper, lower);
                } else if (show_exit) {
                    ui_key_prompt(overlay, "EXIT APP?", "EXIT", "CANCEL");
                } else {
                    const char *title = board_app_child_locked() ? "UNLOCK CURRENT APP" : "LOCK CURRENT APP";
                    const char *action = child.phase == CHILD_RELEASE ? "RELEASE" : "CONFIRM";
                    ui_key_prompt(overlay, title, action, action);
                }
            }
        } else if (overlay) {
            body_fb_free(overlay);
            overlay = NULL;
            shown = 0;
            panel_set_overlay(false);
            board_app_overlay_closed();
            device_restore_display();
        }
        if (exit_confirmed)
            board_app_confirm_exit();
        if (toggle_lock)
            board_app_toggle_child_lock();
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(10));
    }
}

void recovery_start(void) {
    /* The button task can block on the frame lock. Keep I2C polling off that path. */
    if (xTaskCreate(canvas_touch_task, "canvas_touch", 3072, NULL, 3, NULL) != pdPASS)
        ESP_LOGE("recovery", "Could not start Canvas touch task");
    if (xTaskCreate(recovery_task, "usb_recovery", 4096, NULL, 5, NULL) != pdPASS)
        ESP_LOGE("recovery", "Could not start GPIO recovery task");
}
