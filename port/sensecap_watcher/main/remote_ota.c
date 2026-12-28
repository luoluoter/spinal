#include "remote_ota.h"

#include "body_cloud_ota.h"
#include "home_voice.h"
#include "standby.h"
#include "voice.h"
#include "watcher_ota_deployment.h"

static bool healthy(void)
{
    return watcher_home_voice_online() && watcher_home_display_ready() && watcher_voice_available();
}

void watcher_remote_ota_boot(void)
{
    static const body_cloud_ota_config_t config = {
        .base_url = WATCHER_OTA_BASE,
        .certificate = WATCHER_OTA_CERTIFICATE,
        .authorization = "Bearer " WATCHER_OTA_TOKEN,
        .healthy = healthy,
        .reserve = watcher_voice_reserve_ota,
        .release = watcher_voice_release_ota,
        .manual = true,
        .ganglion = true,
        .woke = watcher_standby_button_wake,
        .report_reset_reason = true,
    };
    body_cloud_ota_boot(&config);
}

void watcher_remote_ota_start(void) { body_cloud_ota_start(); }
bool watcher_remote_ota_usb_enter(void) { return body_cloud_ota_session_enter(); }
void watcher_remote_ota_usb_leave(void) { body_cloud_ota_session_leave(); }
void watcher_remote_ota_report_standby(void) { body_cloud_ota_report("standby"); }
