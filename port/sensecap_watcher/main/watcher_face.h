#pragma once

#include <stdbool.h>
#include "body_cloud_ota.h"

enum {
    WATCHER_MENU_CLOSED,
    WATCHER_MENU_VOLUME,
    WATCHER_MENU_BRIGHTNESS,
    WATCHER_MENU_NETWORK,
    WATCHER_MENU_CAMERA,
    WATCHER_MENU_FIRMWARE_ENTRY,
    WATCHER_MENU_BACK,
    WATCHER_MENU_FIRMWARE,
};

typedef struct {
    int phase;
    int stage;
    int mouth;
    int ear_motion;
    int thought;
    int blink;
    int breathe;
    int volume;
    int brightness;
    int menu;
    bool menu_editing;
    bool firmware_back;
    bool saved_wifi;
    int battery;
    int wifi;
    unsigned caption_revision;
    bool ears_up;
    bool petting;
    bool sleeping;
    unsigned sleep_frame;
    bool volume_overlay;
    bool camera_enabled;
    int gaze;
    bool firmware_enabled;
    body_cloud_ota_snapshot_t ota;
    const char *firmware_version;
    unsigned page;
    const char *caption;
    const char *setup_code;
} watcher_face_t;

bool watcher_face_draw(const watcher_face_t *view);
