#include "board_app.h"
#include "app_runtime.h"
#include "body_elf_slot.h"

#include <stdatomic.h>
#include <stdio.h>
#include "esp_mac.h"
#include "nvs.h"
#include "pointer_ble.h"
#include "sensors.h"
#include "wifi.h"
#include <string.h>
#include "esp_random.h"
#include "esp_app_desc.h"
#include "esp_timer.h"
#include "touch.h"
#include "recovery.h"
#include "sdcard.h"
#include "link.h"
#include "esp_system.h"
#include "system_touch.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#include "board.h"
#include "canvas_elf.h"
#include "fb.h"
#include "panel.h"
#ifdef BODY_LCD147_PEN_DEMO
#include "driver/usb_serial_jtag.h"
#endif
#include "button_route.h"
#include "pointer_slot.h"
#include "preview_app.h"
#include "pointer_app.h"
#include "spectrum.h"
#include "ui.h"
#include "hwcheck_abi.h"
#include "time_stop_abi.h"

bool hwcheck_elf_start(body_fb_t *fb);
void hwcheck_elf_tick(body_fb_t *fb);
void hwcheck_elf_stop(void);
bool time_stop_elf_start(body_fb_t *fb, bool chinese);
void time_stop_elf_tick(body_fb_t *fb);
void time_stop_elf_stop(void);
void time_stop_elf_button(uint8_t raw, uint8_t stable, uint8_t routed, bool suspended,
                          int64_t now);

static bool time_stop_start(body_fb_t *fb);

static const struct {
    unsigned resources;
    bool (*start)(body_fb_t *);
    void (*tick)(body_fb_t *);
    void (*stop)(void);
} apps[] = {
    {BOARD_APP_DISPLAY | BOARD_APP_MICROPHONE, spectrum_start, spectrum_tick, spectrum_stop},
    {BOARD_APP_DISPLAY | BOARD_APP_TOUCH, canvas_elf_start, canvas_elf_tick, canvas_elf_stop},
    {BOARD_APP_DISPLAY | BOARD_APP_TOUCH | BOARD_APP_IMU, pointer_app_start, pointer_app_tick, pointer_app_stop},
    {BOARD_APP_DISPLAY | BOARD_APP_TOUCH | BOARD_APP_IMU, pointer_app_start_game, pointer_app_tick, pointer_app_stop},
    [HWCHECK_APP - 1] = {BOARD_APP_DISPLAY | BOARD_APP_TOUCH | BOARD_APP_IMU, hwcheck_elf_start, hwcheck_elf_tick, hwcheck_elf_stop},
    [TIME_STOP_APP - 1] = {BOARD_APP_DISPLAY, time_stop_start, time_stop_elf_tick, time_stop_elf_stop},
    [PREVIEW_APP - 1] = {BOARD_APP_DISPLAY | BOARD_APP_TOUCH, preview_app_start, preview_app_tick, preview_app_stop},
};

static SemaphoreHandle_t lock;
static atomic_uchar active;
static atomic_bool child_locked;
static lcd_button_route_t button_route;
static atomic_uchar host_buttons;
static uint8_t app_buttons;
static bool app_buttons_suspended;
static uint32_t button_cancel_epoch;
extern bool device_host_has_canvas(void);

static int64_t launch_button_since;
static int64_t next_hold_redraw;
static bool hold_visible;
static atomic_bool menu_open;
static body_fb_t *menu_canvas;
static bool menu_dirty, menu_error, menu_editing, menu_save_boot;
enum system_page {
    SYSTEM_HOME, SYSTEM_SETTINGS, SYSTEM_DETAILS, SYSTEM_STORAGE, SYSTEM_CONFIRM_LINK,
    SYSTEM_APP, SYSTEM_CONFIRM_REMOVE,
};
enum system_setting {
    SETTING_LINK, SETTING_BLE, SETTING_LANGUAGE, SETTING_APPS, SETTING_DEVICE, SETTING_COUNT,
};
static atomic_bool system_open;
static bool system_chinese, system_touch_down, system_editing, menu_button_held;
static uint8_t menu_button;
static int64_t menu_button_since;
static enum system_page system_page;
static enum system_setting system_setting;
static unsigned system_value, system_app_index, system_app_action;
static uint8_t system_app;
static int system_touch_x, system_touch_y;
static int64_t system_restart_at;
static const char *system_message;
static const char *const link_modes[] = {"serial", "wifi", "ap"};
static const char *const link_names[] = {"USB SERIAL", "WI-FI", "SOFTAP"};
static int64_t system_draw_at;
static uint32_t system_frames;
static unsigned menu_selected;
static uint8_t boot_app;
enum { INSTALL_HOLD_MS = 800 };
static body_fb_t *canvas;
static uint32_t boot_id, generation;
static bool authorized, connected;
static bool restore_local;
static int64_t authorization_banner_until;
static bool authorization_banner_granted;
static int64_t install_prompt_until, install_press_since;
static bool install_release_ready;
static unsigned transfer_bytes, transfer_size;
static bool transferring, signed_transfer;
static uint8_t transferring_app;
static int64_t last_transfer_ui;
static uint32_t switch_started, unload_us, load_us, ready_us, first_flush_us;
static uint8_t last_command[15], last_reply[20];
extern const char *g_nerve;
extern void device_batch_reset(void);
extern void device_batch_abort(void);
extern void device_restore_display(void);
extern void device_release_host_canvas(void);
extern body_fb_t *device_fb(void);

void board_app_lock(void) { xSemaphoreTake(lock, portMAX_DELAY); }
void board_app_unlock(void) { xSemaphoreGive(lock); }
bool board_app_active(void) { return atomic_load(&active) != 0; }
bool board_app_camera_active(void) { return atomic_load(&active) == PREVIEW_APP; }
bool board_app_menu_visible(void) { return atomic_load(&menu_open); }
bool board_app_canvas_active(void) { return atomic_load(&active) == 2; }

bool board_app_owns(unsigned resources) {
    if (atomic_load(&menu_open) && (resources & (BOARD_APP_DISPLAY | BOARD_APP_TOUCH)))
        return true;
    uint8_t current = atomic_load(&active);
    return current && (apps[current - 1].resources & resources) != 0;
}

static bool uses_elf_slot(uint8_t app) {
    if (app == POINTER_APP || app == POINTER_GAME_APP)
        return true;
    return app == SPECTRUM_APP || app == PREVIEW_APP || app == HWCHECK_APP || app == TIME_STOP_APP;
}

static bool app_available(void *ctx, uint8_t app) {
    (void)ctx;
    return app <= sizeof apps / sizeof *apps && apps[app - 1].start &&
           (app != 2 || canvas_elf_present()) &&
           (!uses_elf_slot(app) || pointer_slot_present(app));
}

static void app_prepare(void *ctx, uint8_t current, uint8_t next) {
    (void)ctx;
    lcd_button_handoff(&button_route);
    launch_button_since = 0;
    atomic_store(&host_buttons, 0);
    app_buttons = 0;
    app_buttons_suspended = button_route.cancelled;
    button_cancel_epoch++;
    switch_started = (uint32_t)esp_timer_get_time();
    unload_us = load_us = ready_us = first_flush_us = 0;
    if ((current && (apps[current - 1].resources & BOARD_APP_DISPLAY)) ||
        (next && (apps[next - 1].resources & BOARD_APP_DISPLAY)))
        device_batch_abort();
    generation++;
}

static void app_stop(void *ctx, uint8_t current) {
    (void)ctx;
    apps[current - 1].stop();
    panel_set_local(NULL);
    body_fb_free(canvas);
    canvas = NULL;
    unload_us = (uint32_t)esp_timer_get_time() - switch_started;
}

static bool app_start(void *ctx, uint8_t next) {
    (void)ctx;
    uint32_t load_started = (uint32_t)esp_timer_get_time();
    canvas = body_fb_new(LOGICAL_W, LOGICAL_H);
    if (!canvas || !apps[next - 1].start(canvas)) {
        if (canvas)
            body_fb_free(canvas);
        canvas = NULL;
        return false;
    }
    if (apps[next - 1].resources & BOARD_APP_DISPLAY)
        panel_set_local(canvas);
    restore_local = true;
    load_us = (uint32_t)esp_timer_get_time() - load_started;
    return true;
}

static void app_publish(void *ctx, uint8_t app) {
    (void)ctx;
    atomic_store(&active, app);
}

static unsigned switch_app(uint8_t next) {
    static const body_app_lifecycle_t lifecycle = {
        .available = app_available, .prepare = app_prepare,
        .start = app_start, .stop = app_stop, .publish = app_publish,
    };
    uint8_t current = atomic_load(&active);
    unsigned result = body_app_switch(&lifecycle, NULL, current, next);
    if (current != next && result != BODY_APP_UNSUPPORTED) {
        if (!atomic_load(&active))
            device_restore_display();
        ready_us = (uint32_t)esp_timer_get_time() - switch_started;
    }
    return result;
}

static const char *app_name(uint8_t app) {
    static const char *const names[] = {
        "SYSTEM", "SPECTRUM", "CANVAS", "POINTER",
        "TOUCH TRIGGER", "CAMERA PREVIEW", "HWCHECK", "TIME STOP",
    };
    return names[app];
}

enum { MENU_ROWS = 3, MENU_MAX_ITEMS = TIME_STOP_APP + 1 };

static unsigned menu_items(uint8_t ids[MENU_MAX_ITEMS]) {
    unsigned count = 1;
    ids[0] = 0;
    for (uint8_t app = 1; app <= TIME_STOP_APP; app++)
        if (app_available(NULL, app))
            ids[count++] = app;
    return count;
}

static const body_fb_t *visible_canvas(void) {
    return menu_canvas ? menu_canvas : canvas ? canvas : device_fb();
}

static void hide_hold(void) {
    if (hold_visible) {
        hold_visible = false;
        ui_app_hold_hide(visible_canvas());
    }
}

static void close_menu(void) {
    if (!menu_canvas)
        return;
    hide_hold();
    panel_set_local(NULL);
    body_fb_free(menu_canvas);
    menu_canvas = NULL;
    system_open = false;
    atomic_store(&menu_open, false);
    device_release_host_canvas();
}

static void open_menu(void) {
    body_fb_t *fb = body_fb_new(LOGICAL_W, LOGICAL_H);
    if (!fb)
        return;
    hide_hold();
    switch_app(0);
    authorization_banner_until = 0;
    panel_show_banner(NULL);
    menu_canvas = fb;
    menu_selected = 0;
    system_open = false;
    menu_button = 0;
    menu_button_held = false;
    menu_editing = false;
    menu_error = false;
    menu_dirty = true;
    atomic_store(&menu_open, true);
    panel_set_local(fb);
}

static void menu_action(bool save_boot) {
    uint8_t ids[MENU_MAX_ITEMS];
    unsigned count = menu_items(ids);
    if (menu_selected >= count)
        return;
    uint8_t selected = ids[menu_selected];
    menu_editing = false;
    if (save_boot) {
        menu_error = !body_elf_boot_app_write(selected);
        if (!menu_error)
            boot_app = selected;
        menu_dirty = true;
        return;
    }
    if (!selected) {
        system_open = true;
        system_page = SYSTEM_HOME;
        system_editing = false;
        system_touch_down = false;
        menu_button = 0;
        system_draw_at = 0;
        menu_error = false;
        return;
    }
    close_menu();
    if (switch_app(selected) != BODY_APP_APPLIED) {
        open_menu();
        menu_error = true;
    }
}

static bool time_stop_start(body_fb_t *fb) {
    return time_stop_elf_start(fb, system_chinese);
}

static unsigned system_current_value(enum system_setting setting) {
    if (setting == SETTING_LINK)
        return g_nerve[0] == 's' ? 0 : g_nerve[0] == 'w' ? 1 : 2;
    if (setting == SETTING_BLE)
        return pointer_ble_allowed();
    if (setting == SETTING_LANGUAGE)
        return system_chinese;
    return 0;
}

static void system_select(enum system_setting setting) {
    system_setting = setting;
    system_editing = false;
    system_value = system_current_value(setting);
    system_message = NULL;
    system_draw_at = 0;
}

static void system_set_language(bool next) {
    if (system_chinese == next)
        return;
    nvs_handle_t handle;
    if (nvs_open("body", NVS_READWRITE, &handle) != ESP_OK) {
        system_message = system_chinese ? "保存失败" : "SAVE FAILED";
        return;
    }
    esp_err_t error = nvs_set_u8(handle, "system_zh", next);
    if (error == ESP_OK)
        error = nvs_commit(handle);
    nvs_close(handle);
    if (error == ESP_OK)
        system_chinese = next;
    else
        system_message = system_chinese ? "保存失败" : "SAVE FAILED";
}

static void system_back(void) {
    if (system_restart_at)
        return;
    if (system_editing) {
        system_editing = false;
        if (system_page == SYSTEM_SETTINGS)
            system_value = system_current_value(system_setting);
        else if (system_page == SYSTEM_APP)
            system_app_action = 0;
        system_message = NULL;
        system_draw_at = 0;
        return;
    }
    if (system_page == SYSTEM_HOME) {
        system_open = false;
        menu_dirty = true;
    } else {
        switch (system_page) {
        case SYSTEM_SETTINGS: system_page = SYSTEM_HOME; break;
        case SYSTEM_APP: system_page = SYSTEM_STORAGE; break;
        case SYSTEM_CONFIRM_REMOVE: system_page = SYSTEM_APP; break;
        default: system_page = SYSTEM_SETTINGS; break;
        }
    }
    system_message = NULL;
    system_draw_at = 0;
}

static bool system_has_options(void) {
    return system_page == SYSTEM_APP ||
           (system_page == SYSTEM_SETTINGS && system_setting <= SETTING_LANGUAGE);
}

static void system_apply(void) {
    if (system_restart_at)
        return;
    system_message = NULL;
    if (system_has_options() && !system_editing) {
        system_editing = true;
        system_draw_at = 0;
        return;
    }
    system_editing = false;
    if (system_page == SYSTEM_HOME) {
        system_page = SYSTEM_SETTINGS;
        system_select(SETTING_LINK);
    } else if (system_page == SYSTEM_CONFIRM_LINK) {
        if (link_store_nerve_trial(link_modes[system_value]) == ESP_OK) {
            system_message = system_chinese ? "正在重启" : "RESTARTING";
            system_restart_at = esp_timer_get_time() + 650000;
        } else {
            system_message = system_chinese ? "保存失败" : "SAVE FAILED";
        }
    } else if (system_page == SYSTEM_STORAGE) {
        uint8_t ids[MENU_MAX_ITEMS];
        unsigned count = menu_items(ids) - 1;
        if (system_app_index < count) {
            system_app = ids[system_app_index + 1];
            system_app_action = 0;
            system_page = SYSTEM_APP;
        }
    } else if (system_page == SYSTEM_APP) {
        if (system_app_action) {
            system_page = SYSTEM_CONFIRM_REMOVE;
        } else if (body_elf_boot_app_write(system_app)) {
            boot_app = system_app;
            system_message = system_chinese ? "已保存" : "SAVED";
        } else {
            system_message = system_chinese ? "保存失败" : "SAVE FAILED";
        }
    } else if (system_page == SYSTEM_CONFIRM_REMOVE) {
        if (transferring) {
            system_message = system_chinese ? "请稍候" : "PLEASE WAIT";
        } else if (boot_app == system_app && !body_elf_boot_app_write(0)) {
            system_message = system_chinese ? "保存失败" : "SAVE FAILED";
        } else {
            if (boot_app == system_app)
                boot_app = 0;
            bool removed = system_app == 2 ? canvas_elf_remove() : body_elf_slot_remove(system_app);
            if (removed) {
                pointer_slot_refresh();
                system_app_index = 0;
                system_page = SYSTEM_STORAGE;
                generation++;
                memset(last_command, 0, sizeof last_command);
            } else {
                system_message = system_chinese ? "卸载失败" : "REMOVE FAILED";
            }
        }
    } else if (system_page == SYSTEM_SETTINGS) {
        switch (system_setting) {
        case SETTING_LINK:
            if (system_value == system_current_value(SETTING_LINK))
                break;
            if (system_value == 1 && !wifi_has_creds()) {
                system_message = system_chinese ? "请先配网" : "SET UP WI-FI FIRST";
                break;
            }
            system_page = SYSTEM_CONFIRM_LINK;
            break;
        case SETTING_BLE:
            if (!pointer_ble_set_allowed(system_value != 0))
                system_message = system_chinese ? "切换失败" : "CHANGE FAILED";
            break;
        case SETTING_LANGUAGE:
            system_set_language(system_value != 0);
            break;
        case SETTING_APPS:
            system_page = SYSTEM_STORAGE;
            system_app_index = 0;
            break;
        case SETTING_DEVICE:
            system_page = SYSTEM_DETAILS;
            break;
        default:
            break;
        }
    }
    system_draw_at = 0;
}

static void system_swipe(enum system_swipe swipe) {
    if (system_restart_at)
        return;
    if (system_page == SYSTEM_STORAGE && (swipe == SYSTEM_UP || swipe == SYSTEM_DOWN)) {
        uint8_t ids[MENU_MAX_ITEMS];
        unsigned count = menu_items(ids) - 1;
        if (count)
            system_app_index = (system_app_index + (swipe == SYSTEM_UP ? 1 : count - 1)) % count;
        system_draw_at = 0;
        return;
    }
    if (system_page == SYSTEM_APP && system_editing &&
            (swipe == SYSTEM_LEFT || swipe == SYSTEM_RIGHT)) {
        system_app_action = !system_app_action;
        system_message = NULL;
        system_draw_at = 0;
        return;
    }
    if (system_page != SYSTEM_SETTINGS)
        return;
    if (!system_editing && (swipe == SYSTEM_UP || swipe == SYSTEM_DOWN)) {
        unsigned step = swipe == SYSTEM_UP ? 1 : SETTING_COUNT - 1;
        system_select((system_setting + step) % SETTING_COUNT);
    } else if (system_editing && (swipe == SYSTEM_LEFT || swipe == SYSTEM_RIGHT)) {
        unsigned count = system_setting == SETTING_LINK ? 3 :
                         system_setting <= SETTING_LANGUAGE ? 2 : 0;
        if (count) {
            system_value = (system_value + (swipe == SYSTEM_LEFT ? 1 : count - 1)) % count;
            system_message = NULL;
            system_draw_at = 0;
        }
    }
}

static void menu_button_redraw(void) {
    menu_dirty = true;
    system_draw_at = 0;
}

static void menu_route_buttons(uint8_t routed, bool suspended, int64_t now) {
    const int64_t hold_us = LCD_BUTTON_HOLD_US;
    if (suspended || (system_open && system_restart_at)) {
        if (menu_button)
            menu_button_redraw();
        menu_button = 0;
        menu_button_held = false;
        return;
    }
    if (routed) {
        if (routed != menu_button) {
            menu_button = routed;
            menu_button_since = now;
            menu_button_held = false;
            menu_button_redraw();
        } else if (!menu_button_held && now - menu_button_since >= hold_us) {
            menu_button_held = true;
            menu_button_redraw();
        }
        return;
    }
    uint8_t key = menu_button;
    menu_button = 0;
    if (!key)
        return;
    menu_button_held = false;
    menu_button_redraw();
    bool upper = key == LCD_BUTTON_USR2;
    bool held = now - menu_button_since >= hold_us;
    if (!menu_canvas) {
        if (!upper && !held && !transferring) {
            open_menu();
            if (menu_canvas) {
                system_open = true;
                system_page = SYSTEM_SETTINGS;
                system_select(SETTING_LINK);
            }
        }
        return;
    }
    if (!system_open) {
        if (held && upper && menu_editing)
            menu_action(menu_save_boot);
        else if (held && upper) {
            menu_editing = true;
            menu_save_boot = false;
        } else if (held && menu_editing)
            menu_editing = false;
        else if (held)
            close_menu();
        else if (menu_editing)
            menu_save_boot = !upper;
        else {
            uint8_t ids[MENU_MAX_ITEMS];
            unsigned count = menu_items(ids);
            menu_selected = (menu_selected + (upper ? count - 1 : 1)) % count;
        }
        return;
    }
    if (system_page == SYSTEM_SETTINGS || system_page == SYSTEM_STORAGE || system_page == SYSTEM_APP) {
        if (held) {
            if (upper)
                system_apply();
            else
                system_back();
        } else if (system_editing)
            system_swipe(upper ? SYSTEM_RIGHT : SYSTEM_LEFT);
        else
            system_swipe(upper ? SYSTEM_DOWN : SYSTEM_UP);
    } else if (system_page == SYSTEM_HOME) {
        if (!held && !upper)
            system_apply();
    } else if (upper) {
        system_apply();
    } else {
        system_back();
    }
}

static void system_touch(int x, int y, int phase) {
    if (system_restart_at)
        return;
    if (phase == 0) {
        system_touch_down = x >= 30 && x < 290;
        system_touch_x = x;
        system_touch_y = y;
    } else if (phase == 2 && system_touch_down) {
        system_touch_down = false;
        enum system_swipe swipe = system_swipe_from(x - system_touch_x, y - system_touch_y);
        if (swipe != SYSTEM_TAP)
            system_swipe(swipe);
        else if (y >= 140 && x >= 30 && x < 147)
            system_back();
        else if ((system_page == SYSTEM_HOME && y >= 140 && x >= 173 && x < 290) ||
                 (system_page != SYSTEM_HOME && system_page != SYSTEM_DETAILS &&
                  x >= 48 && x < 272 && y >= 56 && y < 108))
            system_apply();
    }
}

static void system_tick(void) {
    int64_t now = esp_timer_get_time();
    if (system_restart_at && now >= system_restart_at)
        esp_restart();
    if (now < system_draw_at)
        return;
    system_draw_at = now + 1000000;
    ui_key_t pressed = menu_button == LCD_BUTTON_USR2 ? UI_KEY_UPPER :
                       menu_button == LCD_BUTTON_USR1 ? UI_KEY_LOWER : UI_KEY_NONE;
    if (system_page == SYSTEM_SETTINGS || system_page == SYSTEM_CONFIRM_LINK) {
        const char *const en[] = {"CONNECTION", "BLUETOOTH", "LANGUAGE", "APPS AND STORAGE", "DEVICE DETAILS"};
        const char *const zh[] = {"连接方式", "蓝牙", "语言", "应用与存储", "设备详情"};
        const char *const *names = system_chinese ? zh : en;
        const char *value = system_setting == SETTING_LINK ? link_names[system_value] :
                            system_setting == SETTING_BLE ? (system_value ? (system_chinese ? "开" : "ON") : (system_chinese ? "关" : "OFF")) :
                            system_setting == SETTING_LANGUAGE ? (system_value ? "简体中文" : "ENGLISH") :
                            (system_chinese ? "点按打开" : "TAP TO OPEN");
        if (system_page == SYSTEM_CONFIRM_LINK) {
            ui_system_confirm(menu_canvas, system_chinese,
                system_chinese ? "切换后重启" : "SWITCH AND RESTART", value,
                system_message ? system_message : (system_chinese ? "当前连接会断开" : "CURRENT LINK WILL CLOSE"));
        } else {
            ui_system_settings(menu_canvas, system_chinese,
                names[(system_setting + SETTING_COUNT - 1) % SETTING_COUNT],
                names[system_setting], value, names[(system_setting + 1) % SETTING_COUNT],
                system_editing, system_message, pressed, menu_button_held);
        }
        system_frames++;
        return;
    }
    if (system_page == SYSTEM_STORAGE) {
        uint8_t ids[MENU_MAX_ITEMS];
        unsigned count = menu_items(ids) - 1;
        if (system_app_index >= count)
            system_app_index = 0;
        size_t total = 0, used = 0;
        lcd_app_storage_space(&total, &used, false);
        char capacity[38];
        snprintf(capacity, sizeof capacity, "%s %u KIB",
                 system_chinese ? "可用" : "FREE", (unsigned)((total > used ? total - used : 0) / 1024));
        if (count) {
            uint8_t app = ids[system_app_index + 1];
            size_t bytes = app == 2 ? canvas_elf_size() : body_elf_slot_size(app);
            char size[30];
            snprintf(size, sizeof size, "%u B  %s", (unsigned)bytes,
                     app == boot_app ? (system_chinese ? "自启" : "BOOT") : "");
            ui_system_settings(menu_canvas, system_chinese, capacity, app_name(app), size,
                               system_chinese ? "应用与存储" : "APPS AND STORAGE", false, NULL, pressed, menu_button_held);
        } else {
            ui_system_settings(menu_canvas, system_chinese, capacity,
                               system_chinese ? "应用与存储" : "APPS AND STORAGE",
                               system_chinese ? "暂无应用" : "NO APPS", NULL, false, NULL, pressed, menu_button_held);
        }
        system_frames++;
        return;
    }
    if (system_page == SYSTEM_APP || system_page == SYSTEM_CONFIRM_REMOVE) {
        if (system_page == SYSTEM_CONFIRM_REMOVE)
            ui_system_confirm(menu_canvas, system_chinese,
                              system_chinese ? "卸载应用" : "REMOVE APP", app_name(system_app),
                              system_message ? system_message : (system_chinese ? "点中间确认" : "TAP CENTER TO CONFIRM"));
        else
            ui_system_settings(menu_canvas, system_chinese, NULL, app_name(system_app),
                system_app_action ? (system_chinese ? "卸载应用" : "REMOVE APP") :
                                    (system_chinese ? "设为开机项" : "SET STARTUP"),
                NULL, system_editing, system_message, pressed, menu_button_held);
        system_frames++;
        return;
    }
    uint8_t mac[6] = {0};
    esp_efuse_mac_get_default(mac);
    char id[18], fingerprint[10];
    snprintf(id, sizeof id, "%02X:%02X:%02X:%02X:%02X:%02X",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    esp_app_get_elf_sha256(fingerprint, sizeof fingerprint);
    for (char *ch = fingerprint; *ch; ch++)
        if (*ch >= 'a' && *ch <= 'f')
            *ch -= 'a' - 'A';
    uint32_t sample = sensors_battery_reading();
    ui_system_view_t view = {
        .chinese = system_chinese, .details = system_page == SYSTEM_DETAILS, .pressed = pressed, .held = menu_button_held,
        .bluetooth_allowed = pointer_ble_allowed(), .bluetooth_error = menu_error,
        .battery_mv = sample & 0xffff, .battery_pct = sample >> 16,
        .uptime = now / 1000000, .id = id, .build = fingerprint,
        .mode = g_nerve[0] == 's' ? "USB" : g_nerve[0] == 'a' ? "SOFTAP" : "WI-FI",
        .ip = g_nerve[0] == 's' ? "" : wifi_ip_str(),
        .bluetooth_status = pointer_ble_status(),
        .startup = boot_app && boot_app <= TIME_STOP_APP ? app_name(boot_app) : "SYSTEM",
    };
    lcd_app_storage_space(&view.storage_total, &view.storage_used, false);
    ui_system_page(menu_canvas, &view);
    system_frames++;
}

static void menu_tick(void) {
    int x = 0, y = 0, phase;
    bool event = !recovery_input_suspended() && touch_poll(&x, &y, &phase);
    if (install_prompt_until || launch_button_since) {
        system_touch_down = false;
        event = false;
    }
    if (system_open) {
        if (recovery_input_suspended())
            system_touch_down = false;
        else if (event)
            system_touch(x, y, phase);
        if (system_open)
            system_tick();
        return;
    }
    bool tap = event && phase == 0;
    if (!tap && !menu_dirty)
        return;
    uint8_t ids[MENU_MAX_ITEMS];
    unsigned count = menu_items(ids);
    if (menu_selected >= count)
        menu_selected = 0;
    unsigned start = menu_selected / MENU_ROWS * MENU_ROWS;
    unsigned visible = count - start < MENU_ROWS ? count - start : MENU_ROWS;
    unsigned pages = (count + MENU_ROWS - 1) / MENU_ROWS;
    if (tap) {
        bool open = x >= 8 && x < 156;
        bool save_boot = x >= 164 && x < 312;
        if (y >= 143 && y < 165 && (open || save_boot)) {
            menu_action(save_boot);
            if (!menu_canvas || system_open)
                return;
        } else if (y >= 4 && y < 24 && x >= 160 && x < 280 && pages > 1) {
            menu_editing = false;
            menu_selected = ((start / MENU_ROWS + 1) % pages) * MENU_ROWS;
            menu_dirty = true;
        } else if (y >= 33 && (unsigned)(y - 33) / 28 < visible && x < 196) {
            menu_editing = false;
            menu_selected = start + (y - 33) / 28;
            menu_dirty = true;
        }
    }
    if (!menu_dirty)
        return;
    start = menu_selected / MENU_ROWS * MENU_ROWS;
    visible = count - start < MENU_ROWS ? count - start : MENU_ROWS;
    const char *items[MENU_ROWS];
    int startup = -1;
    for (unsigned i = 0; i < visible; i++) {
        items[i] = app_name(ids[start + i]);
        if (ids[start + i] == boot_app)
            startup = i;
    }
    ui_app_menu(menu_canvas, items, visible, menu_selected - start, startup,
                menu_error, start / MENU_ROWS + 1, pages, system_chinese,
                menu_editing, menu_save_boot,
                menu_button == LCD_BUTTON_USR2 ? UI_KEY_UPPER :
                menu_button == LCD_BUTTON_USR1 ? UI_KEY_LOWER : UI_KEY_NONE,
                menu_button_held);
    menu_dirty = false;
}

static enum body_app_result boot_launch(void *ctx, uint8_t app) {
    (void)ctx;
    return switch_app(app);
}

void board_app_boot(bool maintenance) {
    board_app_lock();
    pointer_ble_settings_init();
    nvs_handle_t handle;
    if (nvs_open("body", NVS_READONLY, &handle) == ESP_OK) {
        uint8_t value = 0;
        nvs_get_u8(handle, "system_zh", &value);
        nvs_close(handle);
        system_chinese = value != 0;
    }
    bool configured = body_elf_boot_app_read(&boot_app);
    body_app_boot_result_t result = body_app_boot(maintenance, configured, boot_app, boot_launch, NULL);
    if (result == BODY_APP_BOOT_MENU || result == BODY_APP_BOOT_STATUS) {
        open_menu();
        system_open = menu_canvas && result == BODY_APP_BOOT_STATUS;
    }
    board_app_unlock();
}

uint8_t board_app_host_buttons(void) { return atomic_load(&host_buttons); }

static bool is_pointer_app(unsigned app) { return app == POINTER_APP || app == POINTER_GAME_APP; }

static void pointer_task(void *arg) {
    (void)arg;
    TickType_t wake = xTaskGetTickCount();
    uint32_t seen_cancel = 0;
    for (;;) {
        if (is_pointer_app(atomic_load(&active))) {
            board_app_lock();
            if (is_pointer_app(atomic_load(&active))) {
                bool suspended = app_buttons_suspended || seen_cancel != button_cancel_epoch;
                seen_cancel = button_cancel_epoch;
                if (pointer_app_sample(suspended ? 0 : app_buttons, suspended) && !board_app_child_locked())
                    switch_app(0);
            }
            board_app_unlock();
        }
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(10));
    }
}

static void clear_install_prompt(void) {
    if (!install_prompt_until)
        return;
    install_prompt_until = 0;
    install_press_since = 0;
    install_release_ready = false;
    lcd_button_handoff(&button_route);
    ui_authorization_hide(visible_canvas());
}

static void request_install_authorization(void) {
    if (!install_prompt_until) {
        lcd_button_handoff(&button_route);
        launch_button_since = 0;
        hide_hold();
        menu_button = 0;
        menu_button_held = false;
        menu_button_redraw();
        authorization_banner_until = 0;
        app_buttons = 0;
        button_cancel_epoch++;
        ui_install_authorization_prompt(system_chinese, false);
    }
    install_prompt_until = esp_timer_get_time() + 12000000;
}

static void route_install_authorization(uint8_t key, bool suspended, int64_t now) {
    if (suspended || key == LCD_BUTTON_USR1) {
        if (install_release_ready)
            ui_install_authorization_prompt(system_chinese, false);
        install_press_since = 0;
        install_release_ready = false;
        return;
    }
    if (key == LCD_BUTTON_USR2) {
        if (!install_press_since)
            install_press_since = now;
        if (!install_release_ready && now - install_press_since >= INSTALL_HOLD_MS * 1000) {
            install_release_ready = true;
            ui_install_authorization_prompt(system_chinese, true);
        }
    } else if (install_press_since) {
        bool held = now - install_press_since >= INSTALL_HOLD_MS * 1000;
        install_press_since = 0;
        if (held) {
            clear_install_prompt();
            authorized = connected;
            authorization_banner_granted = authorized;
            authorization_banner_until = now + 3000000;
            ui_authorization_show(system_chinese, authorized);
        }
    }
}

static void app_task(void *arg) {
    (void)arg;
    TickType_t wake = xTaskGetTickCount();
    for (;;) {
        board_app_lock();
        uint8_t current = atomic_load(&active);
        if (install_prompt_until && esp_timer_get_time() >= install_prompt_until)
            clear_install_prompt();
        if (authorization_banner_until && esp_timer_get_time() >= authorization_banner_until) {
            authorization_banner_until = 0;
            ui_authorization_hide(visible_canvas());
        }
        if (menu_canvas)
            menu_tick();
        else if (current) {
            if (restore_local) {
                panel_flush_rect(canvas, 0, 0, LOGICAL_W, LOGICAL_H);
                restore_local = false;
                if (!first_flush_us)
                    first_flush_us = (uint32_t)esp_timer_get_time() - switch_started;
            }
            apps[current - 1].tick(canvas);
        }
        board_app_unlock();
        /* An over-budget ELF frame must still give the system input task a turn. */
        if (xTaskDelayUntil(&wake, pdMS_TO_TICKS(40)) == pdFALSE) {
            vTaskDelay(1);
            wake = xTaskGetTickCount();
        }
    }
}

void board_app_init(void) {
    pointer_slot_init();
    lock = xSemaphoreCreateMutex();
    configASSERT(lock);
    boot_id = esp_random();
    body_elf_signed_owner_enable(boot_id, &generation);
    BaseType_t started = xTaskCreate(app_task, "board_app", 4096, NULL, 3, NULL);
    configASSERT(started == pdPASS);
    started = xTaskCreate(pointer_task, "lcd_pointer", 4096, NULL, 3, NULL);
    configASSERT(started == pdPASS);
}

void board_app_session_begin(void) {
    board_app_lock();
    clear_install_prompt();
    memset(last_command, 0, sizeof last_command);
    connected = true;
    authorized = false;
    device_batch_reset();
    board_app_unlock();
}

static void transfer_feedback(const char *phase, bool terminal) {
    authorization_banner_granted = false;
    authorization_banner_until = terminal ? esp_timer_get_time() + 1800000 : 0;
    ui_transfer_show(phase, transfer_bytes, transfer_size);
    last_transfer_ui = esp_timer_get_time();
}

void board_app_session_end(void) {
    board_app_lock();
    canvas_elf_install(7, NULL, 0);
    pointer_slot_install(7, 0, NULL, 0);
    if (transferring) {
        transferring = false;
        transfer_feedback(system_chinese ? "传输中断" : "TRANSFER INTERRUPTED", true);
    }
    clear_install_prompt();
    connected = false;
    device_release_host_canvas();
    authorized = false;
    if (authorization_banner_until && authorization_banner_granted) {
        authorization_banner_granted = false;
        authorization_banner_until = esp_timer_get_time() + 1800000;
        ui_authorization_show(system_chinese, false);
    }
    board_app_unlock();
}

bool board_app_child_locked(void) { return atomic_load(&child_locked); }

void board_app_toggle_child_lock(void) {
    board_app_lock();
    bool has_app = board_app_active();
    if (has_app) {
        atomic_store(&child_locked, !board_app_child_locked());
        generation++;
        memset(last_command, 0, sizeof last_command);
    }
    authorization_banner_granted = false;
    authorization_banner_until = esp_timer_get_time() + 1800000;
    ui_child_lock_show(board_app_child_locked(), has_app);
    board_app_unlock();
}

static void home_upper_button(bool pressed, int64_t now) {
    if (pressed) {
        if (!launch_button_since) {
            launch_button_since = now;
            next_hold_redraw = now;
        }
        if (now >= next_hold_redraw && !transferring) {
            hold_visible = true;
            authorization_banner_until = 0;
            ui_app_hold(visible_canvas(), UI_KEY_UPPER, (now - launch_button_since) / 1000, INSTALL_HOLD_MS);
            next_hold_redraw = now + 100000;
        }
        return;
    }
    if (!launch_button_since)
        return;
    unsigned held_ms = (now - launch_button_since) / 1000;
    launch_button_since = 0;
    hide_hold();
    if (transferring)
        return;
    if (held_ms >= INSTALL_HOLD_MS) {
        authorized = connected;
        authorization_banner_granted = connected;
        authorization_banner_until = now + 3000000;
        ui_authorization_show(system_chinese, connected);
    } else if (system_open && system_page == SYSTEM_HOME) {
        system_back();
    } else if (!board_app_child_locked()) {
        open_menu();
    }
}

void board_app_system_countdown(ui_key_t key, unsigned elapsed_ms, unsigned target_ms) {
    board_app_lock();
    if (key) {
        authorization_banner_until = 0;
        ui_app_hold(visible_canvas(), key, elapsed_ms, target_ms);
    } else {
        ui_app_hold_hide(visible_canvas());
    }
    board_app_unlock();
}

void board_app_confirm_exit(void) {
    board_app_lock();
    if (board_app_active() && !board_app_child_locked() && !transferring)
        open_menu();
    board_app_unlock();
}

void board_app_overlay_closed(void) {
    board_app_lock();
    restore_local = true;
    menu_dirty = true;
    if (install_prompt_until)
        ui_install_authorization_prompt(system_chinese, install_release_ready);
    board_app_unlock();
}

void board_app_route_buttons(uint8_t raw, uint8_t stable, bool system) {
    int64_t now = esp_timer_get_time();
    board_app_lock();
    bool suspended;
    uint8_t routed = lcd_button_route(&button_route, raw, stable, system, &suspended);
    uint8_t current = atomic_load(&active);
    static uint8_t preview_button;
    static int64_t preview_button_since;
    if (install_prompt_until) {
        preview_button = 0;
        if (atomic_load(&active) == TIME_STOP_APP)
            time_stop_elf_button(0, 0, 0, true, now);
        atomic_store(&host_buttons, 0);
        route_install_authorization(routed, suspended, esp_timer_get_time());
        board_app_unlock();
        return;
    }
    if (current == PREVIEW_APP) {
        if (routed && !suspended && preview_app_wake()) {
            lcd_button_handoff(&button_route);
            preview_button = 0;
            routed = 0;
        }
        if (suspended || routed == (LCD_BUTTON_USR1 | LCD_BUTTON_USR2)) {
            if (routed)
                lcd_button_handoff(&button_route);
            preview_button = 0;
        } else if (routed) {
            if (routed != preview_button) {
                preview_button = routed;
                preview_button_since = now;
            }
        } else if (preview_button) {
            uint8_t key = preview_button;
            preview_button = 0;
            bool held = now - preview_button_since >= LCD_BUTTON_HOLD_US;
            if (preview_app_button(key, held, system_chinese) &&
                !board_app_child_locked()) {
                open_menu();
                if (menu_canvas)
                    menu_action(false);
            }
        }
        if (atomic_load(&active) == PREVIEW_APP)
            preview_app_hint(preview_button,
                             preview_button && now - preview_button_since >= LCD_BUTTON_HOLD_US,
                             system_chinese);
        atomic_store(&host_buttons, 0);
        board_app_unlock();
        return;
    }
    preview_button = 0;
    bool home = system_open && system_page == SYSTEM_HOME;
    if (suspended && launch_button_since) {
        launch_button_since = 0;
        hide_hold();
    }
#ifdef BODY_LCD147_PEN_DEMO
    /* In the demo firmware, USB host control owns both keys on the idle screen. */
    if (!current && !menu_canvas && (!system_open || home) && usb_serial_jtag_is_connected()) {
        atomic_store(&host_buttons, routed);
        board_app_unlock();
        return;
    }
#endif
    if (home && (routed == LCD_BUTTON_USR2 || launch_button_since)) {
        atomic_store(&host_buttons, 0);
        home_upper_button(routed == LCD_BUTTON_USR2, now);
        board_app_unlock();
        return;
    }
    if (menu_canvas) {
        atomic_store(&host_buttons, 0);
        menu_route_buttons(routed, suspended, esp_timer_get_time());
        board_app_unlock();
        return;
    }
    if (current == TIME_STOP_APP) {
        time_stop_elf_button(raw, stable, routed, suspended, now);
        atomic_store(&host_buttons, 0);
        board_app_unlock();
        return;
    }
    if (is_pointer_app(current)) {
        app_buttons = routed;
        if (suspended && !app_buttons_suspended)
            button_cancel_epoch++;
        app_buttons_suspended = suspended;
        atomic_store(&host_buttons, 0);
        launch_button_since = 0;
        board_app_unlock();
        return;
    }
    bool idle = !current && !device_host_has_canvas();
    atomic_store(&host_buttons, idle ? 0 : routed);
    if (idle) {
        if (routed == LCD_BUTTON_USR1 || menu_button)
            menu_route_buttons(routed, suspended, now);
        else if (!suspended)
            home_upper_button(routed == LCD_BUTTON_USR2, now);
    } else if (launch_button_since) {
        launch_button_since = 0;
        hide_hold();
    }
    board_app_unlock();
}

static uint32_t get_u32(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void put_u32(uint8_t *p, uint32_t value) {
    for (unsigned i = 0; i < 4; i++)
        p[i] = (uint8_t)(value >> (8 * i));
}

void board_app_command(const body_session_cfg_t *cfg, const body_frame_t *frame) {
    if (board_sd_command(cfg, frame))
        return;
    if (frame->length < 15 || (frame->length != 15 && frame->payload[1] != BODY_APP_APPEND &&
        frame->payload[1] != BODY_APP_BEGIN && frame->payload[1] != BODY_APP_TRUST_UPDATE))
        return;
    const uint8_t *p = frame->payload;
    bool extended = p[14] == TIME_STOP_APP;
    uint8_t reply[20] = {BODY_APP_COMMAND, p[1]};
    size_t reply_size = extended ? sizeof reply : sizeof reply - 1;
    put_u32(reply + 2, get_u32(p + 2));
    board_app_lock();
    bool mutation = p[1] == BODY_APP_ACTIVATE || p[1] == BODY_APP_RELEASE;
    if (mutation && memcmp(last_command, p, sizeof last_command) == 0) {
        memcpy(reply, last_reply, sizeof reply);
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, reply, reply_size);
        return;
    }
    bool can_install = authorized || g_nerve[0] == 's';
    unsigned result = BODY_APP_APPLIED;
    if (p[1] == BODY_APP_TRUST_STATUS) {
        uint8_t trust[47] = {BODY_APP_COMMAND, p[1]};
        put_u32(trust + 2, get_u32(p + 2));
        body_elf_slot_trust_status(trust + 6);
        trust[46] = body_elf_owned();
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, trust, p[14] == 0xfe ? 47 : 46);
        return;
    }
    /* Same release record format as EE05. Canvas uses a separate loader. */
    if (p[1] == BODY_APP_RELEASES) {
        const uint8_t ids[] = {SPECTRUM_APP, POINTER_APP, POINTER_GAME_APP, PREVIEW_APP, HWCHECK_APP, TIME_STOP_APP};
        uint8_t table[14 + sizeof(ids) * 5] = {BODY_APP_COMMAND, BODY_APP_RELEASES};
        put_u32(table + 2, get_u32(p + 2));
        put_u32(table + 6, boot_id);
        put_u32(table + 10, generation);
        for (size_t i = 0; i < sizeof(ids); i++) {
            table[14 + 5 * i] = ids[i];
            if (pointer_slot_present(ids[i]))
                put_u32(table + 15 + 5 * i, body_elf_slot_app_release(ids[i]));
        }
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, table, sizeof table);
        return;
    }
    if (p[1] == 9) {
        uint8_t identity[42] = {BODY_APP_COMMAND, p[1]};
        put_u32(identity + 2, get_u32(p + 2));
        put_u32(identity + 6, boot_id);
        memcpy(identity + 10, esp_app_get_description()->app_elf_sha256, 32);
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, identity, sizeof identity);
        return;
    }
    if (p[1] == 10 || p[1] == 18) {
        uint8_t metrics[26] = {BODY_APP_COMMAND, p[1]};
        put_u32(metrics + 2, get_u32(p + 2));
        uint32_t values[5];
        if (p[1] == 18)
            preview_app_link_stats(values);
        else
            preview_app_stats(values);
        for (unsigned i = 0; i < 5; i++)
            put_u32(metrics + 6 + 4 * i, values[i]);
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, metrics, sizeof metrics);
        return;
    }
    if (p[1] == 8) {
        uint8_t metrics[26] = {BODY_APP_COMMAND, p[1]};
        put_u32(metrics + 2, get_u32(p + 2));
        put_u32(metrics + 6, generation);
        put_u32(metrics + 10, unload_us);
        put_u32(metrics + 14, load_us);
        put_u32(metrics + 18, ready_us);
        put_u32(metrics + 22, first_flush_us);
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, metrics, sizeof metrics);
        return;
    }
    if (p[1] == 14 || p[1] == 15) {
        if (p[1] == 14) {
            if (board_app_child_locked())
                result = BODY_APP_LOCKED;
            else if (transferring)
                result = BODY_APP_BUSY;
            else if (get_u32(p + 6) != boot_id || get_u32(p + 10) != generation)
                result = BODY_APP_STALE;
            else {
                if (!menu_canvas)
                    open_menu();
                if (!menu_canvas)
                    result = BODY_APP_FAILED;
                else {
                    system_open = true;
                    system_page = SYSTEM_SETTINGS;
                    system_select(SETTING_LINK);
                    system_touch_down = false;
                    menu_button = 0;
                    system_draw_at = 0;
                    menu_error = false;
                }
            }
        }
        uint8_t system[26] = {BODY_APP_COMMAND, p[1]};
        put_u32(system + 2, get_u32(p + 2));
        put_u32(system + 6, result);
        put_u32(system + 10, system_open);
        put_u32(system + 14, system_chinese);
        put_u32(system + 18, system_frames);
        put_u32(system + 22, generation);
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, system, sizeof system);
        return;
    }
    if (p[1] == 13) {
        uint8_t space[26] = {BODY_APP_COMMAND, p[1]};
        put_u32(space + 2, get_u32(p + 2));
        size_t total = 0, used = 0;
        bool mounted = lcd_app_storage_space(&total, &used, false);
        put_u32(space + 6, mounted);
        put_u32(space + 10, total);
        put_u32(space + 14, used);
        put_u32(space + 18, total > used ? total - used : 0);
        put_u32(space + 22, 128 * 1024);
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, space, sizeof space);
        return;
    }
    if (p[1] == 18) { /* Read-only pointer startup diagnostics. */
        int elf_code, ble_code;
        uint8_t debug[17] = {BODY_APP_COMMAND, p[1]};
        put_u32(debug + 2, get_u32(p + 2));
        debug[6] = pointer_app_start_diagnostic(&elf_code);
        put_u32(debug + 7, (uint32_t)elf_code);
        debug[11] = pointer_ble_start_diagnostic(&ble_code);
        put_u32(debug + 12, (uint32_t)ble_code);
        debug[16] = pointer_ble_allowed();
        board_app_unlock();
        body_session_send(cfg, BODY_FTYPE_EVENT, debug, sizeof debug);
        return;
    }
    if (p[1] == BODY_APP_TRUST_UPDATE) {
        if (board_app_child_locked())
            result = BODY_APP_LOCKED;
        else if (transferring)
            result = BODY_APP_BUSY;
        else if (get_u32(p + 6) != boot_id || get_u32(p + 10) != generation)
            result = BODY_APP_STALE;
        else if (!body_elf_slot_trust_update(boot_id, generation, p + 15, frame->length - 15))
            result = BODY_APP_DENIED;
        else {
            uint32_t previous = generation;
            uint8_t current = atomic_load(&active);
            pointer_slot_refresh();
            menu_dirty = true;
            if (uses_elf_slot(current) && !pointer_slot_present(current))
                switch_app(0);
            if (generation == previous)
                generation++;
            memset(last_command, 0, sizeof last_command);
        }
    } else if (p[1] >= BODY_APP_BEGIN && p[1] <= BODY_APP_ABORT) {
        unsigned size = frame->length - 15;
        uint8_t app = p[14];
        bool signed_begin = p[1] == BODY_APP_BEGIN && size > 40;
        bool slot = uses_elf_slot(app);
        if (app != 2 && !slot)
            result = BODY_APP_UNSUPPORTED;
        else if (p[1] == BODY_APP_BEGIN && transferring)
            result = BODY_APP_BUSY;
        else if (p[1] != BODY_APP_BEGIN && (!transferring || app != transferring_app))
            result = BODY_APP_STALE;
        else if (slot && p[1] == BODY_APP_BEGIN && !signed_begin)
            result = BODY_APP_DENIED;
        else if (get_u32(p + 6) != boot_id || (p[1] != BODY_APP_ABORT && get_u32(p + 10) != generation))
            result = BODY_APP_STALE;
        else if (!can_install && !(signed_begin || (p[1] != BODY_APP_BEGIN && transferring && signed_transfer))) {
            result = BODY_APP_DENIED;
            if (p[1] == BODY_APP_BEGIN)
                request_install_authorization();
        }
        else {
            if (p[1] == BODY_APP_BEGIN)
                clear_install_prompt();
            if (p[1] == BODY_APP_COMMIT && transferring)
                transfer_feedback(system_chinese ? "正在验证应用" : "VERIFYING APP", false);
            if (slot) {
                result = body_elf_slot_command(p[1], app, p + 15, size, atomic_load(&active));
                if (result == BODY_APP_APPLIED && p[1] == BODY_APP_COMMIT)
                    pointer_slot_refresh();
            } else {
                result = canvas_elf_install(p[1], p + 15, size) ? BODY_APP_APPLIED : BODY_APP_FAILED;
            }
            if (result != BODY_APP_APPLIED) {
                if (!slot)
                    canvas_elf_install(BODY_APP_ABORT, NULL, 0);
                transferring = false;
                if (result == BODY_APP_ALREADY_INSTALLED)
                    transfer_feedback(system_chinese ? "应用已安装" : "APP INSTALLED", true);
                else
                    transfer_feedback(system_chinese ? "安装失败" : "INSTALL FAILED", true);
            } else if (p[1] == BODY_APP_BEGIN) {
                transfer_bytes = 0;
                transfer_size = size >= 4 ? get_u32(p + 15) : 0;
                transferring = true;
                transferring_app = app;
                signed_transfer = signed_begin;
                transfer_feedback(system_chinese ? "正在接收应用" : "RECEIVING APP", false);
            } else if (p[1] == BODY_APP_APPEND) {
                transfer_bytes += size;
                if (esp_timer_get_time() - last_transfer_ui > 100000 || transfer_bytes == transfer_size)
                    transfer_feedback(system_chinese ? "正在接收应用" : "RECEIVING APP", false);
            } else if (p[1] == BODY_APP_COMMIT) {
                transferring = false;
                if (slot) {
                    if (atomic_load(&active) == app)
                        switch_app(0);
                    else
                        generation++;
                    memset(last_command, 0, sizeof last_command);
                }
                menu_dirty = true;
                transfer_feedback(system_chinese ? "应用已安装" : "APP INSTALLED", true);
            } else if (transferring) {
                transferring = false;
                transfer_feedback(system_chinese ? "传输中断" : "TRANSFER INTERRUPTED", true);
            }
        }
    } else if (mutation) {
        if (board_app_child_locked())
            result = BODY_APP_LOCKED;
        else if (get_u32(p + 6) != boot_id || get_u32(p + 10) != generation ||
                 (p[1] == BODY_APP_RELEASE && p[14] != atomic_load(&active)))
            result = BODY_APP_STALE;
        else if (!p[14])
            result = BODY_APP_UNSUPPORTED;
        else {
            if (p[1] == BODY_APP_ACTIVATE && app_available(NULL, p[14]))
                close_menu();
            result = switch_app(p[1] == BODY_APP_ACTIVATE ? p[14] : 0);
        }
    } else if (p[1] != BODY_APP_LIST && p[1] != BODY_APP_STATUS) {
        result = BODY_APP_UNSUPPORTED;
    }
    reply[6] = result;
    put_u32(reply + 7, boot_id);
    put_u32(reply + 11, generation);
    reply[15] = atomic_load(&active);
    reply[16] = (!board_app_child_locked() ? 1 : 0) |
                (board_app_child_locked() ? 2 : 0) | (can_install ? 4 : 0);
    bool canvas_present = canvas_elf_present();
    reply[17] = canvas_present;
    for (uint8_t app = 1; app <= HWCHECK_APP; app++)
        reply[17] += pointer_slot_present(app);
    if (pointer_slot_present(POINTER_APP))
        reply[16] |= 8;
    if (pointer_slot_present(POINTER_GAME_APP))
        reply[16] |= 16;
    if (pointer_slot_present(SPECTRUM_APP))
        reply[16] |= 32;
    if (canvas_present)
        reply[16] |= 64;
    if (pointer_slot_present(PREVIEW_APP))
        reply[16] |= 128;
    reply[18] = extended ? 8 : 6;
    if (extended) {
        reply[19] = pointer_slot_present(TIME_STOP_APP);
        reply[17] += reply[19];
    }
    if (mutation) {
        memcpy(last_command, p, sizeof last_command);
        memcpy(last_reply, reply, sizeof last_reply);
    }
    board_app_unlock();
    body_session_send(cfg, BODY_FTYPE_EVENT, reply, reply_size);
}
