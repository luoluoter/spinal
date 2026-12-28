#pragma once

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    const char *base_url;
    const char *certificate;
    const char *authorization;
    bool (*healthy)(void);
    bool (*reserve)(void);
    void (*release)(void);
    bool (*woke)(void);
    bool manual;
    bool report_reset_reason;
    bool ganglion;
} body_cloud_ota_config_t;

// The board owns the config for the life of the process.
void body_cloud_ota_boot(const body_cloud_ota_config_t *config);
void body_cloud_ota_start(void);
bool body_cloud_ota_is_trial(void);
bool body_cloud_ota_session_enter(void);
void body_cloud_ota_session_leave(void);
bool body_cloud_ota_report(const char *state);


typedef enum {
    BODY_CLOUD_READY = 0,
    BODY_CLOUD_CHECKING,
    BODY_CLOUD_NO_UPDATE,
    BODY_CLOUD_AVAILABLE,
    BODY_CLOUD_DOWNLOADING,
    BODY_CLOUD_VERIFYING,
    BODY_CLOUD_RESTARTING,
    BODY_CLOUD_OFFLINE,
    BODY_CLOUD_FAILED,
    BODY_CLOUD_BUSY,
    BODY_CLOUD_CONFIRMED,
    BODY_CLOUD_TRIAL,
    BODY_CLOUD_ROLLED_BACK,
} body_cloud_ota_state_t;

typedef struct {
    body_cloud_ota_state_t state;
    uint8_t percent;
    uint8_t transfer; /* 0 full, 1 delta, 2 full fallback */
    uint32_t received, total; /* Network transfer bytes for the current attempt. */
    char version[33];
} body_cloud_ota_snapshot_t;

void body_cloud_ota_snapshot(body_cloud_ota_snapshot_t *snapshot);
bool body_cloud_ota_check(void);
bool body_cloud_ota_apply(void);
bool body_cloud_ota_apply_version(const char *version);
