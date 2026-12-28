#ifndef EE05_SETTINGS_H
#define EE05_SETTINGS_H

#include <stdint.h>
#include "ee05_menu.h"
#include "body_cloud_ota.h"

enum { EE05_APP_MASK_BASE = 32, EE05_CALENDAR_APP = 34, EE05_WALLPAPER_APP = 35,
       EE05_READER_APP = 36, EE05_TODAY_APP = 37, EE05_ELF_SLOT_BYTES = 4096 };

typedef struct {
    ee05_menu_view_t menu;
    char subtitle[88];
    char rows[EE05_MENU_ROWS][56];
    uint8_t storage_ids[EE05_MENU_ROWS];
    int page;
    unsigned selected;
    uint8_t target;
    bool chinese, observed;
    body_cloud_ota_snapshot_t ota;
    const char *notice;
} ee05_settings_t;

void ee05_settings_init(ee05_settings_t *s);
void ee05_settings_open(ee05_settings_t *s, bool trial);
void ee05_settings_open_firmware(ee05_settings_t *s);
bool ee05_settings_tick(ee05_settings_t *s);
bool ee05_settings_host_selected(const ee05_settings_t *s);
bool ee05_settings_input(ee05_settings_t *s, int move, bool select, bool back,
                         bool (*remove_app)(uint8_t));
const ee05_menu_view_t *ee05_settings_view(ee05_settings_t *s, uint8_t installed);
const char *ee05_settings_app_name(uint8_t app, bool chinese);

#endif
