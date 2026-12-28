#include "ee05_settings.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "body_elf_slot.h"
#include "esp_system.h"
#include "esp_app_desc.h"
#include "link.h"
#include "nerve.h"
#include "nvs.h"
#include "sensors.h"
#include "wifi.h"
#include "phone_setup.h"

enum { HOME, CONNECTION, STORAGE, REMOVE, LANGUAGE, TRIAL, FIRMWARE };
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
enum { FIRMWARE_ROW = 0, LINK_FIRST_ROW = 1 };
#else
enum { LINK_FIRST_ROW = 0 };
#endif
enum { STORAGE_ROW = LINK_FIRST_ROW + 3, LANGUAGE_ROW, HOST_DISPLAY_ROW };
static const uint8_t link_modes[] = {1, 3, 0};
extern const char *g_nerve;

static const char *label(bool chinese, const char *en, const char *zh) {
    return chinese ? zh : en;
}

const char *ee05_settings_app_name(uint8_t app, bool chinese) {
    if (app == EE05_CALENDAR_APP)
        return label(chinese, "MONTHLY CALENDAR", "月历");
    if (app == EE05_TODAY_APP)
        return label(chinese, "TODAY", "今日大字日历");
    return app == EE05_READER_APP ? "READER" : "WALLPAPER";
}

static uint8_t current_mode(void) {
    if (strcmp(g_nerve, "wifi") == 0)
        return 1;
    if (strcmp(g_nerve, "ble") == 0)
        return 3;
    return strcmp(g_nerve, "ap") == 0 ? 2 : 0;
}

static const char *link_name(uint8_t mode, bool zh) {
    switch (mode) {
    case 1: return "WI-FI";
    case 2: return label(zh, "HOTSPOT", "热点");
    case 3: return label(zh, "BLUETOOTH", "蓝牙");
    default: return "USB";
    }
}

void ee05_settings_init(ee05_settings_t *s) {
    nvs_handle_t nvs;
    if (nvs_open("body", NVS_READONLY, &nvs) == ESP_OK) {
        uint8_t chinese = 0;
        if (nvs_get_u8(nvs, "system_zh", &chinese) == ESP_OK)
            s->chinese = chinese != 0;
        nvs_close(nvs);
    }
}

static bool set_language(ee05_settings_t *s, bool chinese) {
    if (s->chinese == chinese)
        return true;
    nvs_handle_t nvs;
    if (nvs_open("body", NVS_READWRITE, &nvs) != ESP_OK)
        return false;
    bool ok = nvs_set_u8(nvs, "system_zh", chinese) == ESP_OK && nvs_commit(nvs) == ESP_OK;
    nvs_close(nvs);
    if (ok)
        s->chinese = chinese;
    return ok;
}

static void open_page(ee05_settings_t *s, int page) {
    s->page = page;
    s->selected = 0;
    s->notice = NULL;
}

void ee05_settings_open(ee05_settings_t *s, bool trial) {
    open_page(s, trial ? TRIAL : HOME);
    s->observed = false;
}

void ee05_settings_open_firmware(ee05_settings_t *s)
{
    body_cloud_ota_snapshot(&s->ota);
    open_page(s, FIRMWARE);
}

static bool ota_busy(body_cloud_ota_state_t state)
{
    return state == BODY_CLOUD_CHECKING || state == BODY_CLOUD_DOWNLOADING ||
           state == BODY_CLOUD_VERIFYING || state == BODY_CLOUD_RESTARTING ||
           state == BODY_CLOUD_TRIAL;
}

bool ee05_settings_tick(ee05_settings_t *s) {
    if (s->page == FIRMWARE) {
        body_cloud_ota_snapshot_t current;
        body_cloud_ota_snapshot(&current);
        bool changed = current.state != s->ota.state || current.percent != s->ota.percent ||
                       strcmp(current.version, s->ota.version) != 0;
        if (changed)
            s->notice = NULL;
        s->ota = current;
        return changed;
    }
    if (s->page != TRIAL)
        return false;
    bool observed = link_status_observed();
    bool changed = s->observed != observed;
    s->observed = observed;
    return changed;
}

bool ee05_settings_host_selected(const ee05_settings_t *s) {
    return s->page == HOME && s->selected == HOST_DISPLAY_ROW;
}

bool ee05_settings_input(ee05_settings_t *s, int move, bool select, bool back,
                         bool (*remove_app)(uint8_t)) {
    const bool zh = s->chinese;
    if (s->page == FIRMWARE) {
        body_cloud_ota_snapshot_t current;
        body_cloud_ota_snapshot(&current);
        if (ota_busy(current.state))
            return true;
    }
    if (back) {
        if (s->page == TRIAL)
            esp_restart();
        else if (s->page == HOME)
            return false;
        else
            open_page(s, s->page == REMOVE ? STORAGE : HOME);
        return true;
    }
    if (move && s->menu.count) {
        s->selected = (s->selected + s->menu.count + move) % s->menu.count;
        return true;
    }
    if (!select || s->selected >= s->menu.count)
        return true;
    s->notice = NULL;
    switch (s->page) {
    case HOME:
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
        if (s->selected == FIRMWARE_ROW) {
            ee05_settings_open_firmware(s);
            break;
        }
#endif
        if (s->selected < STORAGE_ROW) {
            s->target = link_modes[s->selected - LINK_FIRST_ROW];
            open_page(s, CONNECTION);
        } else {
            open_page(s, s->selected == STORAGE_ROW ? STORAGE : LANGUAGE);
        }
        break;
    case CONNECTION:
        if (s->target == 1 && (s->selected == 1 || s->selected == 2)) {
            if (phone_setup_schedule(s->selected == 2))
                esp_restart();
            s->notice = label(zh, "SETUP FAILED", "配网启动失败");
            break;
        }
        if (s->selected || s->target == current_mode()) {
            open_page(s, HOME);
        } else if (s->target == 1 && !wifi_has_creds()) {
            s->notice = label(zh, "CHOOSE PHONE SETUP", "请选择手机配网");
        } else if (nerve_local_stage(s->target, g_nerve)) {
            esp_restart();
        } else {
            s->notice = label(zh, "CHANGE FAILED", "切换失败");
        }
        break;
    case FIRMWARE:
        body_cloud_ota_snapshot(&s->ota);
        if (s->selected)
            open_page(s, HOME);
        else if (s->ota.state == BODY_CLOUD_AVAILABLE) {
            if (!body_cloud_ota_apply())
                s->notice = label(zh, "UPDATE NOT READY", "暂不能更新");
        } else if (!body_cloud_ota_check()) {
            s->notice = label(zh, "CONNECT WI-FI FIRST", "请先连接 Wi-Fi");
        }
        break;
    case TRIAL:
        if (s->selected)
            esp_restart();
        else if (!link_status_observed())
            s->notice = label(zh, "WAIT FOR A STATUS REPLY ON NEW LINK", "等待新链路应答");
        else if (nerve_local_confirm(g_nerve))
            esp_restart();
        break;
    case STORAGE:
        /* Map the displayed row back to the current installed slot. */
        s->target = s->storage_ids[s->selected];
        open_page(s, s->target ? REMOVE : HOME);
        break;
    case REMOVE:
        if (!s->selected) {
            open_page(s, STORAGE);
        } else if (remove_app && remove_app(s->target)) {
            open_page(s, STORAGE);
        } else {
            s->notice = label(zh, "REMOVE FAILED", "卸载失败");
        }
        break;
    case LANGUAGE:
        if (s->selected == 2 || set_language(s, s->selected == 1))
            open_page(s, HOME);
        else
            s->notice = label(zh, "SAVE FAILED", "保存失败");
        break;
    }
    return true;
}

static void storage_view(ee05_settings_t *s, uint8_t installed) {
    unsigned count = 0;
    size_t total = 0;
    for (uint8_t app = EE05_CALENDAR_APP; app <= EE05_TODAY_APP; app++) {
        if (!(installed & (1u << (app - EE05_APP_MASK_BASE))))
            continue;
        uint8_t *image;
        size_t size;
        const char *name = ee05_settings_app_name(app, s->chinese);
        if (body_elf_slot_read(app, &image, &size)) {
            snprintf(s->rows[count], sizeof s->rows[count], "%s  %u B", name, (unsigned)size);
            total += size;
            free(image);
        } else {
            snprintf(s->rows[count], sizeof s->rows[count], "%s  -", name);
        }
        s->menu.items[count] = s->rows[count];
        s->storage_ids[count] = app;
        count++;
    }
    s->menu.items[count] = label(s->chinese, "BACK", "返回");
    s->storage_ids[count] = 0;
    s->menu.count = count + 1;
    snprintf(s->subtitle, sizeof s->subtitle,
             label(s->chinese, "%u/3 APPS  %u B ELF  %u B PER SLOT", "%u/3 应用  %u B  每槽 %u B"),
             count, (unsigned)total, EE05_ELF_SLOT_BYTES);
}

const ee05_menu_view_t *ee05_settings_view(ee05_settings_t *s, uint8_t installed) {
    const bool zh = s->chinese;
    s->subtitle[0] = 0;
    s->menu = (ee05_menu_view_t){.subtitle = s->subtitle, .startup = -1, .chinese = zh,
        .notice = s->notice, .hint = label(zh, "B1/B3 MOVE   B2 SELECT   HOLD B2 BACK",
                                             "B1/B3 选择   B2 确认   长按 B2 返回")};
    uint8_t mode = current_mode();
    switch (s->page) {
    case HOME:
        s->menu.title = label(zh, "DEVICE SETTINGS", "设备管理");
        snprintf(s->subtitle, sizeof s->subtitle, "%s %s  /  %s %u%%",
                 label(zh, "LINK", "链路"), link_name(mode, zh), label(zh, "BATTERY", "电量"), sensors_batt_pct());
#ifdef CONFIG_BODY_EE05_CLOUD_OTA
        s->menu.items[FIRMWARE_ROW] = label(zh, "FIRMWARE UPDATE", "固件更新");
#endif
        s->menu.items[LINK_FIRST_ROW] = "WI-FI";
        s->menu.items[LINK_FIRST_ROW + 1] = link_name(3, zh);
        s->menu.items[LINK_FIRST_ROW + 2] = "USB";
        s->menu.items[STORAGE_ROW] = label(zh, "APP STORAGE", "应用存储");
        s->menu.items[LANGUAGE_ROW] = label(zh, "LANGUAGE", "语言");
        s->menu.items[HOST_DISPLAY_ROW] = label(zh, "HOST DISPLAY", "主机画面");
        s->menu.count = HOST_DISPLAY_ROW + 1;
        if (ee05_settings_host_selected(s))
            s->menu.hint = label(zh, "B2 HOST DISPLAY   HOLD B2 CLEAR BOOT", "B2 主机画面   长按 B2 取消开机项");
        break;
    case CONNECTION:
        s->menu.title = link_name(s->target, zh);
        snprintf(s->subtitle, sizeof s->subtitle, "%s %s", label(zh, "CURRENT", "当前"), link_name(mode, zh));
        if (s->target == 1) {
            s->menu.items[0] = label(zh, "TRY SAVED WI-FI", "试用已保存网络");
            s->menu.items[1] = "PHONE BLUETOOTH SETUP";
            s->menu.items[2] = "PHONE HOTSPOT SETUP";
            s->menu.items[3] = label(zh, "BACK", "返回");
            s->menu.count = 4;
        } else if (s->target == mode) {
            s->menu.items[0] = label(zh, "BACK", "返回");
            s->menu.count = 1;
        } else {
            s->menu.items[0] = label(zh, "TRY THIS LINK", "试用此链路");
            s->menu.items[1] = label(zh, "BACK", "返回");
            s->menu.count = 2;
        }
        if (!s->notice && s->target == 1)
            s->menu.notice = wifi_has_creds() ? label(zh, "WI-FI CONFIGURED", "已配网") :
                                               label(zh, "CHOOSE PHONE SETUP", "请选择手机配网");
        break;
    case FIRMWARE: {
        body_cloud_ota_snapshot(&s->ota);
        s->menu.title = label(zh, "FIRMWARE UPDATE", "固件更新");
        snprintf(s->subtitle, sizeof s->subtitle, "%s %.*s", label(zh, "CURRENT", "当前版本"),
                 32, esp_app_get_description()->version);
        const char *state = NULL;
        switch (s->ota.state) {
        case BODY_CLOUD_CHECKING: state = label(zh, "CHECKING VERSION", "正在检查版本"); break;
        case BODY_CLOUD_NO_UPDATE: state = label(zh, "NO UPDATE AVAILABLE", "暂无可用更新"); break;
        case BODY_CLOUD_DOWNLOADING: state = label(zh, "DOWNLOADING", "正在下载"); break;
        case BODY_CLOUD_VERIFYING: state = label(zh, "VERIFYING FIRMWARE", "正在校验固件"); break;
        case BODY_CLOUD_RESTARTING: state = label(zh, "RESTARTING", "正在重启"); break;
        case BODY_CLOUD_OFFLINE: state = label(zh, "CONNECT WI-FI FIRST", "请先连接 Wi-Fi"); break;
        case BODY_CLOUD_FAILED: state = label(zh, "UPDATE UNAVAILABLE. TRY AGAIN", "更新未完成，请重试"); break;
        case BODY_CLOUD_BUSY: state = label(zh, "DEVICE BUSY. TRY AGAIN", "设备忙，请重试"); break;
        case BODY_CLOUD_TRIAL: state = label(zh, "TESTING NEW FIRMWARE", "正在验证新版本"); break;
        case BODY_CLOUD_ROLLED_BACK: state = label(zh, "RESTORED PREVIOUS VERSION", "已恢复旧版本"); break;
        case BODY_CLOUD_CONFIRMED: state = label(zh, "UPDATE CONFIRMED", "已确认新版本"); break;
        default: break;
        }
        if (ota_busy(s->ota.state)) {
            s->menu.count = 0;
            s->menu.update_view = s->ota.state != BODY_CLOUD_CHECKING;
            s->menu.update_percent = s->ota.percent;
            s->menu.notice = state;
            s->menu.hint = s->menu.update_view ? label(zh, "KEEP DEVICE POWERED", "请保持供电") : NULL;
            if (s->menu.update_view && s->ota.version[0])
                snprintf(s->subtitle, sizeof s->subtitle, "%s %s", label(zh, "UPDATE TO", "更新至"), s->ota.version);
            break;
        }
        if (s->ota.state == BODY_CLOUD_AVAILABLE) {
            snprintf(s->rows[0], sizeof s->rows[0], "%s %s", label(zh, "UPDATE TO", "更新至"), s->ota.version);
            s->menu.items[0] = s->rows[0];
        } else {
            s->menu.items[0] = label(zh, "CHECK VERSION", "检查版本");
        }
        s->menu.items[1] = label(zh, "BACK", "返回");
        s->menu.count = 2;
        if (!s->notice)
            s->menu.notice = state;
        break;
    }
    case TRIAL:
        s->menu.title = label(zh, "LINK TRIAL", "链路试用");
        snprintf(s->subtitle, sizeof s->subtitle, "%s  /  %s", link_name(mode, zh),
                 label(zh, "AUTO RETURN AFTER 50 S", "50 秒后自动回退"));
        s->menu.items[0] = label(zh, "KEEP NEW LINK", "保留新链路");
        s->menu.items[1] = label(zh, "CANCEL AND RETURN", "取消并回退");
        s->menu.notice = link_status_observed() ?
            label(zh, "STATUS REPLY VERIFIED", "已收到状态查询") :
            label(zh, "QUERY STATUS OVER NEW LINK FIRST", "请先从新链路查询状态");
        s->menu.count = 2;
        break;
    case STORAGE:
        s->menu.title = label(zh, "APP STORAGE", "应用存储");
        storage_view(s, installed);
        break;
    case REMOVE:
        s->menu.title = label(zh, "REMOVE APP", "卸载应用");
        snprintf(s->subtitle, sizeof s->subtitle, "%s", ee05_settings_app_name(s->target, zh));
        s->menu.items[0] = label(zh, "CANCEL", "取消");
        s->menu.items[1] = label(zh, "CONFIRM REMOVE", "确认卸载");
        s->menu.count = 2;
        break;
    case LANGUAGE:
        s->menu.title = label(zh, "LANGUAGE", "语言");
        s->menu.items[0] = "ENGLISH";
        s->menu.items[1] = "中文";
        s->menu.items[2] = label(zh, "BACK", "返回");
        s->menu.count = 3;
        break;
    }
    if (s->selected >= s->menu.count)
        s->selected = 0;
    s->menu.selected = s->selected;
    return &s->menu;
}
