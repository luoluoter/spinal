#include "ee05_apps.h"
#include "owner_gate.h"
#include "esp_system.h"
#include "mbedtls/md.h"
#include <stdio.h>
#include "ee05_canvas_abi.h"
#include "ee05_settings.h"
#include "calendar_clock.h"
#include "wallpaper_store.h"
#include "reader_store.h"

#include <stdatomic.h>
#include <stdlib.h>

#include "app_runtime.h"
#include "body_elf_slot.h"
#include "esp_elf.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs.h"
#include "panel.h"
#include "nerve.h"
#include "sensors.h"

enum { EE05_APP_REMOVE_FLAG = 1u << 2 };
enum { FIRST_APP = EE05_CALENDAR_APP, LAST_APP = EE05_TODAY_APP, SETTINGS_ITEM = 1 };
static uint32_t boot, generation;
static owner_gate_t gate;
static char confirm_code[40];
static atomic_uchar active;
static uint8_t transfer, installed_mask;
static const body_session_cfg_t *transfer_owner;
static TaskHandle_t calendar_task;
static SemaphoreHandle_t app_lock;
static bool timed_calendar;
static uint8_t wallpaper_slot;
static uint8_t reader_page;
static esp_elf_t running;
static bool menu_open, menu_dirty, menu_full, menu_error;
static bool settings_open;
static ee05_settings_t settings;
static uint8_t menu_selected, boot_app, previous_buttons, reserved_buttons;
static bool boot_configured, middle_armed, middle_in_menu, middle_in_reading;
static uint32_t middle_since, middle_generation;

enum { BUTTON_PREV = 1, BUTTON_OPEN = 2, BUTTON_NEXT = 4, MENU_HOLD_MS = 2200 };
static bool remove_app(uint8_t id);

static bool supports(uint8_t app) { return app >= FIRST_APP && app <= LAST_APP; }

static bool calendar_app(uint8_t id) { return id == EE05_CALENDAR_APP || id == EE05_TODAY_APP; }

static bool supports_abi(uint8_t id, uint32_t abi) {
    if (calendar_app(id))
        return abi == EE05_CANVAS_ABI || abi == EE05_CALENDAR_ABI ||
               abi == EE05_CALENDAR_STATUS_ABI || abi == EE05_CALENDAR_SYNC_ABI;
    if (id == EE05_WALLPAPER_APP)
        return abi == EE05_WALLPAPER_ABI || abi == EE05_WALLPAPER_FIVE_SLOTS_ABI;
    return id == EE05_READER_APP && abi == EE05_READER_ABI;
}

static bool load(esp_elf_t *module, uint8_t id, uint8_t *image, size_t length, uint32_t *abi) {
    if (esp_elf_init(module))
        return false;
    uint32_t descriptor = 0;
    char *args[] = {(char *)&descriptor, NULL};
    if (esp_elf_relocate(module, image, length) == 0 &&
        esp_elf_request(module, 0, EE05_DESCRIBE, args) == 0 && supports_abi(id, descriptor)) {
        *abi = descriptor;
        return true;
    }
    esp_elf_deinit(module);
    return false;
}

static bool validate(uint8_t app, uint8_t *image, size_t length) {
    esp_elf_t candidate;
    uint32_t abi;
    if (!load(&candidate, app, image, length, &abi))
        return false;
    esp_elf_deinit(&candidate);
    return true;
}

static bool app_available(void *ctx, uint8_t id) {
    (void)ctx;
    return supports(id) && (installed_mask & (1 << (id - EE05_APP_MASK_BASE)));
}

static bool render_wallpaper(int operation, uint8_t action, uint8_t requested) {
    ee05_wallpaper_frame_t frame = {
        .read_slot = wallpaper_store_read, .available_mask = wallpaper_store_mask(),
        .selected_slot = wallpaper_slot, .action = action, .requested_slot = requested,
    };
    if (!ee05_app_render_wallpaper(&running, operation, &frame))
        return false;
    if (frame.selected_slot != wallpaper_slot) {
        wallpaper_slot = frame.selected_slot;
        nvs_handle_t nvs;
        if (nvs_open("body", NVS_READWRITE, &nvs) == ESP_OK) {
            if (nvs_set_u8(nvs, "wallpaper_slot", wallpaper_slot) == ESP_OK)
                nvs_commit(nvs);
            nvs_close(nvs);
        }
    }
    return true;
}

static bool render_reader(int operation, uint8_t action, uint8_t requested) {
    ee05_reader_frame_t frame = {.read_page = reader_store_read, .page_count = reader_store_pages(),
        .current_page = reader_page, .action = action, .requested_page = requested};
    if (!ee05_app_render_reader(&running, operation, &frame))
        return false;
    if (reader_page != frame.current_page) {
        reader_page = frame.current_page;
        nvs_handle_t nvs;
        if (nvs_open("body", NVS_READWRITE, &nvs) == ESP_OK) {
            uint64_t progress = (uint64_t)reader_store_revision() << 8 | reader_page;
            if (nvs_set_u64(nvs, "reader_page", progress) == ESP_OK)
                nvs_commit(nvs);
            nvs_close(nvs);
        }
    }
    return true;
}

static bool app_start(void *ctx, uint8_t id) {
    (void)ctx;
    uint8_t *image;
    size_t length;
    if (!body_elf_slot_read(id, &image, &length))
        return false;
    uint32_t abi;
    bool loaded = load(&running, id, image, length, &abi);
    free(image);
    if (!loaded)
        return false;
    if (id == EE05_WALLPAPER_APP) {
        if (render_wallpaper(EE05_START, EE05_WALLPAPER_STAY, 0))
            return true;
        esp_elf_deinit(&running);
        return false;
    }
    if (id == EE05_READER_APP) {
        if (render_reader(EE05_START, EE05_READER_RESUME, 0))
            return true;
        esp_elf_deinit(&running);
        return false;
    }
    timed_calendar = abi != EE05_CANVAS_ABI;
    if (ee05_app_render_canvas(&running, timed_calendar, EE05_START))
        return true;
    timed_calendar = false;
    esp_elf_deinit(&running);
    return false;
}

static void app_stop(void *ctx, uint8_t id) {
    (void)ctx;
    (void)id;
    char *args[] = {NULL};
    esp_elf_request(&running, 0, EE05_STOP, args);
    esp_elf_deinit(&running);
    timed_calendar = false;
}

static void publish(void *ctx, uint8_t id) {
    (void)ctx;
    active = id;
    xTaskNotifyGive(calendar_task);
}

static void clock_task(void *ctx) {
    (void)ctx;
    const int64_t sync_interval = 23 * 60 * 60;
    int64_t next_sync = 0;
    bool retried_refresh = false;
    for (;;) {
        xSemaphoreTake(app_lock, portMAX_DELAY);
        bool enabled = timed_calendar && calendar_app(active);
        xSemaphoreGive(app_lock);
        if (!enabled) {
            retried_refresh = false;
            ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
            continue;
        }

        int64_t now = esp_timer_get_time() / 1000000;
        if (now >= next_sync) {
            next_sync = now + sync_interval;
            calendar_clock_sync();
        }

        sensors_sample_battery();
        uint32_t wait_seconds = calendar_clock_seconds_until_midnight();
        int64_t until_sync = next_sync - esp_timer_get_time() / 1000000;
        if (until_sync < wait_seconds)
            wait_seconds = until_sync > 0 ? until_sync : 1;
        TickType_t wait_ticks = (TickType_t)wait_seconds * configTICK_RATE_HZ;
        xSemaphoreTake(app_lock, portMAX_DELAY);
        if (timed_calendar && calendar_app(active)) {
            uint32_t ticket;
            panel_refresh_t state = panel_status(&ticket);
            bool failed = state == PANEL_INCOMPLETE || state == PANEL_TIMEOUT || state == PANEL_SPI_ERROR;
            if (state == PANEL_QUEUED || state == PANEL_REFRESHING) {
                wait_ticks = pdMS_TO_TICKS(5000);
            } else if (!failed || !retried_refresh) {
                retried_refresh = failed;
                if (ee05_app_render_canvas(&running, true, failed ? EE05_START : EE05_TICK)) {
                    state = panel_status(&ticket);
                    if (state == PANEL_QUEUED || state == PANEL_REFRESHING)
                        wait_ticks = pdMS_TO_TICKS(5000);
                }
            } else {
                retried_refresh = false;
            }
        }
        xSemaphoreGive(app_lock);
        ulTaskNotifyTake(pdTRUE, wait_ticks);
    }
}

static const body_app_lifecycle_t hooks = {
    .available = app_available, .start = app_start, .stop = app_stop, .publish = publish,
};

void ee05_apps_lock(void) { xSemaphoreTake(app_lock, portMAX_DELAY); }
void ee05_apps_unlock(void) { xSemaphoreGive(app_lock); }
bool ee05_app_installing(void) { return transfer != 0; }

void ee05_apps_host_frame(void) {
    menu_open = settings_open = false;
}

static enum body_app_result switch_app(uint8_t next) {
    uint8_t previous = active;
    enum body_app_result result = body_app_switch(&hooks, NULL, previous, next);
    if (active != previous)
        generation++;
    if (result == BODY_APP_APPLIED && active)
        menu_open = settings_open = false;
    return result;
}

static unsigned menu_items(uint8_t items[EE05_MENU_ROWS]) {
    unsigned count = 0;
    for (uint8_t id = FIRST_APP; id <= LAST_APP; id++)
        if (app_available(NULL, id))
            items[count++] = id;
    items[count++] = SETTINGS_ITEM;
    return count;
}

static unsigned index_of(const uint8_t *items, unsigned count, uint8_t id) {
    for (unsigned i = 0; i < count; i++)
        if (items[i] == id)
            return i;
    return 0;
}

static const char *menu_label(const char *en, const char *zh) {
    return settings.chinese ? zh : en;
}

static void open_menu(uint8_t id) {
    menu_open = menu_dirty = menu_full = true;
    settings_open = false;
    menu_error = false;
    menu_selected = id;
}

static void draw_menu(void) {
    uint32_t ticket;
    panel_refresh_t state = panel_status(&ticket);
    if (state == PANEL_QUEUED || state == PANEL_REFRESHING)
        return;
    bool whole_menu = menu_full || state != PANEL_COMPLETE;
    if (gate.session) {
        ee05_menu_view_t view = {
            .title = gate.action == OWNER_RESET ? "FACTORY RESET" :
                     gate.action == OWNER_RELEASE ? "REMOVE OWNER" :
                     gate.action == OWNER_CLAIM ? "BIND OWNER" : "INSTALL ONCE",
            .subtitle = confirm_code, .count = 1, .startup = -1,
            .items = {gate.action == OWNER_RESET ? "ERASE WIFI APPS BOOKS AND IMAGES" :
                      gate.action == OWNER_RELEASE ? "KEEP WIFI BOOKS AND IMAGES" :
                      gate.action == OWNER_CLAIM ? "TRUST THIS PUBLISHER" : "ALLOW ONLY THIS APP"},
            .hint = gate.action == OWNER_RESET ? "B1 取消   长按 B2 5 秒确认" : "B1 取消   长按 B2 2 秒确认"
        };
        ee05_app_render_menu(&view, true);
    } else if (settings_open) {
        ee05_app_render_menu(ee05_settings_view(&settings, installed_mask), whole_menu);
    } else {
        uint8_t items[EE05_MENU_ROWS];
        ee05_menu_view_t view = {.title = menu_label("EE05 APPS", "EE05 应用"),
            .notice = menu_error ? menu_label("ACTION FAILED", "操作失败") : NULL,
            .hint = menu_label("B1/B3 MOVE   B2 OPEN   HOLD B2 SET BOOT", "B1/B3 选择   B2 打开   长按 B2 设为开机项"),
            .count = menu_items(items), .startup = -1, .chinese = settings.chinese};
        view.selected = index_of(items, view.count, menu_selected);
        for (unsigned i = 0; i < view.count; i++) {
            view.items[i] = items[i] == SETTINGS_ITEM ? menu_label("DEVICE SETTINGS", "设备管理") :
                            ee05_settings_app_name(items[i], settings.chinese);
            if ((boot_configured || boot_app) && items[i] == boot_app)
                view.startup = i;
        }
        ee05_app_render_menu(&view, whole_menu);
    }
    menu_dirty = menu_full = false;
}

static void menu_action(bool held) {
    if (transfer)
        return;
    if (settings_open) {
        if (settings.menu.update_view || settings.ota.state == BODY_CLOUD_CHECKING)
            return;
        uint32_t ticket;
        if (!held && (menu_dirty || panel_status(&ticket) != PANEL_COMPLETE))
            return;
        if (ee05_settings_host_selected(&settings)) {
            if (held) {
                if (body_elf_boot_app_write(0)) {
                    boot_app = 0;
                    boot_configured = true;
                    settings.notice = menu_label("BOOT APP CLEARED", "已取消开机项");
                } else {
                    settings.notice = menu_label("SAVE FAILED", "保存失败");
                }
                menu_dirty = menu_full = true;
            } else {
                menu_open = settings_open = false;
                ee05_menu_view_t view = {.title = menu_label("HOST DISPLAY", "主机画面"),
                    .hint = menu_label("HOLD B2 FOR APPS", "长按 B2 打开应用"), .startup = -1,
                    .chinese = settings.chinese};
                ee05_app_render_menu(&view, true);
            }
            return;
        }
        settings_open = ee05_settings_input(&settings, 0, !held, held, remove_app);
        menu_dirty = menu_full = true;
        return;
    }
    uint8_t items[EE05_MENU_ROWS];
    unsigned count = menu_items(items);
    uint8_t id = items[index_of(items, count, menu_selected)];
    if (id == SETTINGS_ITEM) {
        if (!held) {
            ee05_settings_open(&settings, false);
            settings_open = menu_dirty = menu_full = true;
        }
    } else if (held) {
        menu_error = !body_elf_boot_app_write(id);
        if (!menu_error) {
            boot_app = id;
            boot_configured = true;
        }
        menu_dirty = menu_full = true;
    } else if (switch_app(id) != BODY_APP_APPLIED) {
        menu_error = menu_dirty = menu_full = true;
    }
}

uint8_t ee05_apps_buttons(uint8_t buttons, uint32_t now_ms) {
    ee05_apps_lock();
    if (gate.session) {
        uint32_t ticket;
        bool visible = !menu_dirty && panel_status(&ticket) == PANEL_COMPLETE;
        if (!owner_press(&gate, now_ms, buttons, visible)) {
            gate = (owner_gate_t){0};
            open_menu(SETTINGS_ITEM);
        }
        if (menu_dirty)
            draw_menu();
        previous_buttons = buttons;
        reserved_buttons = buttons;
        ee05_apps_unlock();
        return 0;
    }
    uint8_t pressed = buttons & ~previous_buttons;
    bool open_before = menu_open;
    if (open_before)
        reserved_buttons |= buttons;
    else if (active)
        reserved_buttons |= buttons & BUTTON_OPEN;
    if (pressed & BUTTON_OPEN) {
        middle_armed = true;
        middle_since = now_ms;
        middle_in_menu = menu_open;
        middle_in_reading = !menu_open && !active && panel_reading_visible();
        middle_generation = generation;
        if (middle_in_reading)
            reserved_buttons |= BUTTON_OPEN;
    }
    if (middle_armed) {
        bool same_context = middle_in_menu == menu_open && middle_generation == generation;
        bool held = now_ms - middle_since >= MENU_HOLD_MS;
        if (!(buttons & BUTTON_OPEN)) {
            if (same_context && middle_in_menu)
                menu_action(held);
            else if (same_context && middle_in_reading && !held && !active)
                panel_clear_reading();
            middle_armed = false;
        } else if (same_context && !middle_in_menu && held && !transfer && !ee05_canvas_batching()) {
            uint8_t previous = active;
            middle_armed = false;
            reserved_buttons |= BUTTON_OPEN;
            switch_app(0);
            open_menu(previous ? previous : boot_app);
        }
    }
    uint8_t arrow = pressed & (BUTTON_PREV | BUTTON_NEXT);
    if (open_before && menu_open && !(buttons & BUTTON_OPEN) &&
        (arrow == BUTTON_PREV || arrow == BUTTON_NEXT)) {
        if (settings_open) {
            if (!settings.menu.update_view && settings.ota.state != BODY_CLOUD_CHECKING) {
                ee05_settings_input(&settings, arrow == BUTTON_NEXT ? 1 : -1, false, false, NULL);
                menu_dirty = true;
            }
        } else {
            uint8_t items[EE05_MENU_ROWS];
            unsigned count = menu_items(items);
            unsigned selected = index_of(items, count, menu_selected);
            menu_selected = items[(selected + (arrow == BUTTON_NEXT ? 1 : count - 1)) % count];
            menu_dirty = true;
        }
    }
    if (!open_before && !menu_open && active == EE05_WALLPAPER_APP) {
        reserved_buttons |= buttons & (BUTTON_PREV | BUTTON_NEXT);
        if (!(buttons & BUTTON_OPEN) && (arrow == BUTTON_PREV || arrow == BUTTON_NEXT))
            render_wallpaper(EE05_TICK, arrow == BUTTON_NEXT ? EE05_WALLPAPER_NEXT : EE05_WALLPAPER_PREVIOUS, 0);
    }
    if (!open_before && !menu_open && active == EE05_READER_APP) {
        reserved_buttons |= buttons & (BUTTON_PREV | BUTTON_NEXT);
        if (!(buttons & BUTTON_OPEN) && (arrow == BUTTON_PREV || arrow == BUTTON_NEXT))
            render_reader(EE05_TICK, arrow == BUTTON_NEXT ? EE05_READER_NEXT : EE05_READER_PREVIOUS, 0);
    }
    if (settings_open && ee05_settings_tick(&settings))
        menu_dirty = menu_full = true;
    if (menu_open && menu_dirty)
        draw_menu();
    previous_buttons = buttons;
    uint8_t forwarded = buttons & ~reserved_buttons;
    reserved_buttons &= buttons;
    ee05_apps_unlock();
    return forwarded;
}

static bool calendar_enabled(bool save, bool enabled) {
    nvs_handle_t nvs;
    uint8_t value = enabled;
    if (nvs_open("body", save ? NVS_READWRITE : NVS_READONLY, &nvs) != ESP_OK)
        return false;
    if (save) {
        if (nvs_set_u8(nvs, "calendar_on", value) == ESP_OK)
            nvs_commit(nvs);
    } else {
        nvs_get_u8(nvs, "calendar_on", &value);
    }
    nvs_close(nvs);
    return value != 0;
}

static bool remove_app(uint8_t id) {
    if (transfer || active == id || !app_available(NULL, id) ||
        !body_elf_slot_remove_independent(id))
        return false;
    installed_mask &= ~(1u << (id - EE05_APP_MASK_BASE));
    if (boot_app == id) {
        boot_app = 0;
        boot_configured = body_elf_boot_app_write(0) || boot_configured;
        if (!boot_configured && id == EE05_CALENDAR_APP)
            calendar_enabled(true, false);
    }
    generation++;
    return true;
}

static enum body_app_result launch_boot_app(void *ctx, uint8_t app) {
    (void)ctx;
    return switch_app(app);
}

void ee05_apps_resume(bool maintenance) {
    ee05_apps_lock();
    boot_configured = body_elf_boot_app_read(&boot_app);
    bool legacy_calendar = !boot_configured && calendar_enabled(false, false);
    if (legacy_calendar)
        boot_app = EE05_CALENDAR_APP;
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
    body_cloud_ota_snapshot_t update;
    body_cloud_ota_snapshot(&update);
    if (!maintenance && (update.state == BODY_CLOUD_TRIAL || update.state == BODY_CLOUD_ROLLED_BACK)) {
        open_menu(SETTINGS_ITEM);
        ee05_settings_open_firmware(&settings);
        settings_open = menu_dirty = menu_full = true;
        previous_buttons = sensors_buttons();
        ee05_apps_unlock();
        return;
    }
#endif
    if (nerve_local_pending()) {
        open_menu(SETTINGS_ITEM);
        ee05_settings_open(&settings, true);
        settings_open = true;
        previous_buttons = sensors_buttons();
        ee05_apps_unlock();
        return;
    }
    body_app_boot_result_t result = body_app_boot(maintenance, boot_configured || legacy_calendar,
                                                  boot_app, launch_boot_app, NULL);
    if (result == BODY_APP_BOOT_MENU && installed_mask)
        open_menu(boot_app);
    previous_buttons = sensors_buttons();
    ee05_apps_unlock();
}

void ee05_apps_init(void) {
    static const body_elf_policy_t policy = {
        .supports = supports, .validate = validate, .separate_apps = true,
    };
    calendar_clock_init();
    wallpaper_store_init();
    reader_store_init();
    nvs_handle_t nvs;
    if (nvs_open("body", NVS_READONLY, &nvs) == ESP_OK) {
        nvs_get_u8(nvs, "wallpaper_slot", &wallpaper_slot);
        uint64_t progress = 0;
        if (nvs_get_u64(nvs, "reader_page", &progress) == ESP_OK && progress >> 8 == reader_store_revision())
            reader_page = progress & 0xff;
        nvs_close(nvs);
    }
    ee05_settings_init(&settings);
    app_lock = xSemaphoreCreateMutex();
    ESP_ERROR_CHECK(app_lock ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(xTaskCreate(clock_task, "calendar_clock", 8192, NULL, 2, &calendar_task)
                    == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
    boot = esp_random();
    body_elf_slot_init(&policy);
    for (uint8_t id = FIRST_APP; id <= LAST_APP; id++)
        if (body_elf_slot_present(id))
            installed_mask |= 1 << (id - EE05_APP_MASK_BASE);
}

bool ee05_app_active(void) { return gate.session || active != 0 || nerve_local_pending(); }

static uint32_t read32(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void write32(uint8_t *p, uint32_t value) {
    for (unsigned i = 0; i < 4; i++)
        p[i] = value >> (8 * i);
}

static void abort_install(void) {
    if (transfer)
        body_elf_slot_install(BODY_APP_ABORT, transfer, NULL, 0);
    transfer = 0;
    transfer_owner = NULL;
}

void ee05_app_abort(const body_session_cfg_t *session, bool primary) {
    ee05_apps_lock();
    if (gate.session == session && gate.session) {
        gate = (owner_gate_t){0};
        open_menu(SETTINGS_ITEM);
    }
    if (transfer_owner == session)
        abort_install();
    if (primary) {
        wallpaper_store_abort();
        reader_store_abort();
    }
    ee05_apps_unlock();
}

static enum body_app_result owner_command(const body_session_cfg_t *cfg, uint8_t op,
                                          uint8_t id, const uint8_t *data, size_t size) {
    uint32_t now = esp_timer_get_time() / 1000;
    if (transfer || active || body_cloud_ota_is_trial())
        return BODY_APP_BUSY;
    if (op == BODY_APP_OWNER_REQUEST) {
        if (gate.session)
            return BODY_APP_BUSY;
        if (id == OWNER_RELEASE && !body_elf_owned())
            return BODY_APP_DENIED;
        bool claim = id == OWNER_CLAIM;
        bool guest = supports(id);
        if (claim || guest) {
            if (claim == body_elf_owned() || size < 92 || size > OWNER_MAX ||
                !body_elf_owner_check(claim ? data[0] : id, data + (claim ? 1 : 0),
                                      data + (claim ? 92 : 91), size - (claim ? 92 : 91)))
                return BODY_APP_DENIED;
        } else if (size || (id != OWNER_RELEASE && id != OWNER_RESET)) {
            return BODY_APP_DENIED;
        }
        uint8_t hash[32];
        if (size && mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                              data + (claim ? 1 : 0), 91, hash) != 0)
            return BODY_APP_FAILED;
        if (size)
            snprintf(confirm_code, sizeof confirm_code, "KEY %02X%02X%02X%02X   SLOT %u",
                     hash[0], hash[1], hash[2], hash[3], (claim ? data[0] : id) - FIRST_APP + 1);
        else
            snprintf(confirm_code, sizeof confirm_code, "EE05 USB");
        gate = (owner_gate_t){.session = cfg, .start = now, .action = id,
            .boot = boot, .generation = generation, .size = size};
        memcpy(gate.data, data, size);
        middle_armed = false;
        open_menu(SETTINGS_ITEM);
        return BODY_APP_APPLIED;
    }
    if (!gate.session)
        return BODY_APP_STALE;
    if (!owner_matches(&gate, cfg, now, boot, generation, id, data, size)) {
        gate = (owner_gate_t){0};
        open_menu(SETTINGS_ITEM);
        return BODY_APP_STALE;
    }
    if (!gate.approved)
        return BODY_APP_LOCKED;
    gate = (owner_gate_t){0};
    open_menu(SETTINGS_ITEM);
    if (supports(id)) {
        enum body_app_result result = body_elf_guest_begin(id, data, data + 91, size - 91);
        if (result == BODY_APP_APPLIED) {
            transfer = id;
            transfer_owner = cfg;
        }
        return result;
    }
    if (id == OWNER_RESET)
        return ee05_reset_schedule() ? BODY_APP_APPLIED : BODY_APP_FAILED;
    if (!body_elf_owner_change(id == OWNER_CLAIM ? data + 1 : NULL))
        return BODY_APP_FAILED;
    installed_mask = 0;
    for (uint8_t app = FIRST_APP; app <= LAST_APP; app++)
        if (body_elf_slot_present(app))
            installed_mask |= 1 << (app - EE05_APP_MASK_BASE);
    generation++;
    return BODY_APP_APPLIED;
}

int ee05_app_command(const body_session_cfg_t *cfg, const body_frame_t *frame, bool usb) {
    if (frame->length < 15)
        return 0;
    const uint8_t *p = frame->payload;
    uint8_t op = p[1], id = p[14];
    bool read_only = op == BODY_APP_OWNER_STATUS || op == BODY_APP_STATUS || op == BODY_APP_LIST || op == BODY_APP_TRUST_STATUS || op == BODY_APP_RELEASES;
    bool flash_access = !read_only && body_cloud_ota_session_enter();
    xSemaphoreTake(app_lock, portMAX_DELAY);
    size_t size = frame->length - 15;
    enum body_app_result result = BODY_APP_UNSUPPORTED;
    if (op == BODY_APP_OWNER_STATUS && !size && usb) {
        uint8_t reply[55] = {BODY_APP_COMMAND, op};
        write32(reply + 2, read32(p + 2));
        write32(reply + 6, boot);
        write32(reply + 10, generation);
        body_elf_slot_trust_status(reply + 14);
        reply[54] = body_elf_owned();
        ee05_apps_unlock();
        return body_session_send(cfg, BODY_FTYPE_EVENT, reply, sizeof reply);
    }
    if (op == BODY_APP_TRUST_STATUS && !size) {
        uint8_t trust[46] = {BODY_APP_COMMAND, op};
        write32(trust + 2, read32(p + 2));
        body_elf_slot_trust_status(trust + 6);
        xSemaphoreGive(app_lock);
        return body_session_send(cfg, BODY_FTYPE_EVENT, trust, sizeof trust);
    }
    if (op == BODY_APP_RELEASES && !size) {
        uint8_t releases[14 + 4 * 5] = {BODY_APP_COMMAND, op};
        write32(releases + 2, read32(p + 2));
        write32(releases + 6, boot);
        write32(releases + 10, generation);
        for (uint8_t app = FIRST_APP; app <= LAST_APP; app++) {
            uint8_t *entry = releases + 14 + (app - FIRST_APP) * 5;
            *entry = app;
            write32(entry + 1, body_elf_slot_app_release(app));
        }
        xSemaphoreGive(app_lock);
        return body_session_send(cfg, BODY_FTYPE_EVENT, releases, sizeof releases);
    }
    if (size && op != BODY_APP_OWNER_REQUEST && op != BODY_APP_OWNER_COMMIT && op != BODY_APP_BEGIN && op != BODY_APP_APPEND && op != BODY_APP_TRUST_UPDATE)
        result = BODY_APP_FAILED;
    else if (op == BODY_APP_STATUS || op == BODY_APP_LIST)
        result = BODY_APP_APPLIED;
    else if (boot != read32(p + 6) || generation != read32(p + 10))
        result = BODY_APP_STALE;
    else if (!flash_access || nerve_local_pending() || ee05_canvas_batching() ||
             (transfer && transfer_owner != cfg))
        result = BODY_APP_BUSY;
    else if (op == BODY_APP_OWNER_REQUEST || op == BODY_APP_OWNER_COMMIT)
        result = usb ? owner_command(cfg, op, id, p + 15, size) : BODY_APP_DENIED;
    else if (gate.session)
        result = BODY_APP_BUSY;
    else if (op == BODY_APP_TRUST_UPDATE) {
        if (transfer)
            result = BODY_APP_BUSY;
        else if (!body_elf_slot_trust_update(boot, generation, p + 15, size))
            result = BODY_APP_DENIED;
        else {
            for (uint8_t id = FIRST_APP; id <= LAST_APP; id++)
                if (!body_elf_slot_present(id))
                    installed_mask &= ~(1 << (id - EE05_APP_MASK_BASE));
            if (active && !body_elf_slot_present(active)) {
                if (active == EE05_CALENDAR_APP)
                    calendar_enabled(true, false);
                body_app_switch(&hooks, NULL, active, 0);
            }
            generation++;
            menu_dirty = menu_full = true;
            result = BODY_APP_APPLIED;
        }
    } else if (op == BODY_APP_REMOVE) {
        if (!usb)
            result = BODY_APP_DENIED;
        else if (transfer || (active && active == id))
            result = BODY_APP_BUSY;
        else if (!app_available(NULL, id))
            result = BODY_APP_UNSUPPORTED;
        else if (remove_app(id)) {
            menu_dirty = menu_full = true;
            result = BODY_APP_APPLIED;
        } else
            result = BODY_APP_FAILED;
    } else if (op == BODY_APP_ACTIVATE || op == BODY_APP_RELEASE) {
        if (transfer)
            result = BODY_APP_BUSY;
        else if (!supports(id) || (op == BODY_APP_RELEASE && id != active))
            result = BODY_APP_UNSUPPORTED;
        else {
            uint8_t previous = active;
            result = switch_app(op == BODY_APP_RELEASE ? 0 : id);
            if (active != previous) {
                if (!boot_configured && (active == EE05_CALENDAR_APP || previous == EE05_CALENDAR_APP)) {
                    bool resume_calendar = active == EE05_CALENDAR_APP && timed_calendar;
                    calendar_enabled(true, resume_calendar);
                    boot_app = resume_calendar ? EE05_CALENDAR_APP : 0;
                }
            }
        }
    } else if (op >= BODY_APP_BEGIN && op <= BODY_APP_ABORT && supports(id)) {
        if (op == BODY_APP_BEGIN) {
            if (transfer)
                result = BODY_APP_BUSY;
            else {
                result = body_elf_slot_command(op, id, p + 15, size, active);
                if (result == BODY_APP_APPLIED) {
                    transfer = id;
                    transfer_owner = cfg;
                }
            }
        } else if (id != transfer) {
            result = BODY_APP_STALE;
        } else {
            result = body_elf_slot_command(op, id, p + 15, size, active);
            bool ok = result == BODY_APP_APPLIED;
            if (!ok || op == BODY_APP_ABORT || op == BODY_APP_COMMIT)
                abort_install();
            if (ok && op == BODY_APP_COMMIT) {
                installed_mask |= 1 << (id - EE05_APP_MASK_BASE);
                generation++;
                menu_dirty = menu_full = true;
            }
        }
    }
    uint8_t reply[20] = {BODY_APP_COMMAND, op};
    write32(reply + 2, read32(p + 2));
    reply[6] = result;
    write32(reply + 7, boot);
    write32(reply + 11, generation);
    reply[15] = active;
    reply[16] = 1 | (installed_mask << 3);
    if (usb)
        reply[16] |= EE05_APP_REMOVE_FLAG;
    reply[17] = __builtin_popcount(installed_mask);
    reply[18] = 7;
    reply[19] = (installed_mask >> (EE05_TODAY_APP - EE05_APP_MASK_BASE)) & 1;
    xSemaphoreGive(app_lock);
    if (flash_access)
        body_cloud_ota_session_leave();
    int sent = body_session_send(cfg, BODY_FTYPE_EVENT, reply, sizeof reply);
    if (op == BODY_APP_OWNER_COMMIT && id == OWNER_RESET && result == BODY_APP_APPLIED) {
        vTaskDelay(pdMS_TO_TICKS(350));
        esp_restart();
    }
    return sent;
}

int ee05_wallpaper_command(const body_session_cfg_t *cfg, const body_frame_t *frame) {
    if (frame->length < 3)
        return 0;
    const uint8_t *p = frame->payload;
    size_t size = frame->length - 3;
    uint8_t op = p[1], slot = p[2];
    enum { LEGACY_SLOTS = 4, LIST_SIZE = 10 + 4 * EE05_WALLPAPER_SLOTS, READ_LIMIT = 864 };
    uint8_t reply[LIST_SIZE + READ_LIMIT] = {0x0A, op, slot};
    unsigned reported_slots = op >= 6 || slot > LEGACY_SLOTS ? EE05_WALLPAPER_SLOTS : LEGACY_SLOTS;
    size_t read_bytes = 0;
    bool ok = false;
    ee05_apps_lock();
    switch (op) {
    case 0: ok = size == 0; break;
    case 1: ok = size == 4 && wallpaper_store_begin(slot, read32(p + 3)); break;
    case 2: ok = wallpaper_store_append(slot, p + 3, size); break;
    case 3:
        ok = size == 0 && wallpaper_store_commit(slot);
        wallpaper_store_abort();
        break;
    case 4:
        ok = size == 0 && !transfer && active == EE05_WALLPAPER_APP &&
             render_wallpaper(EE05_TICK, EE05_WALLPAPER_SELECT, slot);
        break;
    case 5:
        wallpaper_store_abort();
        ok = size == 0;
        break;
    case 6: ok = size == 0 && slot == 0; break;
    case 7:
        ok = size == 0 && (active != EE05_WALLPAPER_APP || wallpaper_slot != slot) &&
             wallpaper_store_clear(slot);
        break;
    case 8:
        if (size == 4) {
            size_t start = p[3] | (size_t)p[4] << 8;
            size_t count = p[5] | (size_t)p[6] << 8;
            ok = count <= READ_LIMIT && wallpaper_store_read_chunk(slot, start, reply + LIST_SIZE, count);
            if (ok)
                read_bytes = count;
        }
        break;
    }
    reply[3] = ok;
    reply[4] = wallpaper_store_mask() & ((1u << reported_slots) - 1);
    if (wallpaper_slot && wallpaper_slot <= reported_slots && (reply[4] & (1u << (wallpaper_slot - 1))))
        reply[5] = wallpaper_slot;
    uint32_t ticket;
    panel_status(&ticket);
    write32(reply + 6, ticket);
    for (unsigned i = 0; i < reported_slots; i++)
        write32(reply + 10 + 4 * i, wallpaper_store_crc(i + 1));
    ee05_apps_unlock();
    return body_session_send(cfg, BODY_FTYPE_EVENT, reply, 10 + 4 * reported_slots + read_bytes);
}

int ee05_reader_command(const body_session_cfg_t *cfg, const body_frame_t *frame) {
    if (frame->length < 3)
        return 0;

    const uint8_t *p = frame->payload;
    const uint8_t op = p[1], page = p[2];
    const size_t size = frame->length - 3;
    uint32_t token = 0;
    bool ok = false;
    ee05_apps_lock();
    switch (op) {
    case 0: ok = size == 0 && page == 0; break;
    case 1:
        if (size == 4 && active != EE05_READER_APP)
            token = reader_store_begin(page, read32(p + 3));
        ok = token != 0;
        break;
    case 2:
        ok = size > 6 && reader_store_append(read32(p + 3), page, p[7] | (uint16_t)p[8] << 8,
                                               p + 9, size - 6);
        break;
    case 3:
        ok = size == 4 && active != EE05_READER_APP && reader_store_commit(read32(p + 3));
        if (ok)
            reader_page = 0;
        break;
    case 4:
        ok = size == 0 && !transfer && active == EE05_READER_APP &&
             render_reader(EE05_TICK, EE05_READER_GOTO, page);
        break;
    case 5: ok = size == 4 && reader_store_cancel(read32(p + 3)); break;
    }
    uint8_t reply[19] = {0x0B, op, page, ok, reader_store_pages(), reader_page, reader_store_next_page()};
    uint32_t ticket;
    panel_status(&ticket);
    write32(reply + 7, ticket);
    write32(reply + 11, token);
    write32(reply + 15, reader_store_crc());
    ee05_apps_unlock();
    return body_session_send(cfg, BODY_FTYPE_EVENT, reply, sizeof reply);
}
