#include "pointer_slot.h"

#include "body_elf_slot.h"
#include "app_runtime.h"
#include "canvas_elf.h"
#include "sdkconfig.h"
#include "hwcheck_abi.h"
#include "time_stop_abi.h"
#include "esp_elf.h"
#include "pointer.h"
#include "preview_abi.h"
#include "spectrum.h"
#include "spectrum_abi.h"

static bool supported(uint8_t app) {
    if (app == POINTER_APP || app == POINTER_GAME_APP)
        return true;
    return app == SPECTRUM_APP || app == PREVIEW_APP || app == HWCHECK_APP || app == TIME_STOP_APP;
}

static bool validate(uint8_t app, uint8_t *image, size_t size) {
    bool spectrum = app == SPECTRUM_APP;
    bool preview = app == PREVIEW_APP;
    bool hwcheck = app == HWCHECK_APP;
    bool time_stop = app == TIME_STOP_APP;
    if (spectrum && !spectrum_register_symbols())
        return false;
    esp_elf_t elf;
    if (esp_elf_init(&elf) != 0)
        return false;
    union {
        pointer_sample_t pointer;
        uint32_t spectrum;
    } descriptor = {.pointer = {.mode = -1}};
    char *argv[] = {(char *)&descriptor, NULL};
    int operation = POINTER_DESCRIBE;
    if (time_stop)
        operation = TIME_STOP_DESCRIBE;
    else if (hwcheck)
        operation = HWCHECK_DESCRIBE;
    else if (preview)
        operation = PREVIEW_DESCRIBE;
    else if (spectrum)
        operation = SPECTRUM_DESCRIBE;
    bool valid = esp_elf_relocate(&elf, image, size) == 0 &&
                 esp_elf_request(&elf, 0, operation, argv) == 0;
    if (time_stop)
        valid = valid && descriptor.spectrum == TIME_STOP_ABI;
    else if (hwcheck)
        valid = valid && descriptor.spectrum == HWCHECK_ABI;
    else if (preview)
        valid = valid && descriptor.spectrum == PREVIEW_ABI;
    else if (spectrum)
        valid = valid && descriptor.spectrum == SPECTRUM_ABI;
    else
        valid = valid && descriptor.pointer.mode ==
                         (app == POINTER_GAME_APP ? POINTER_GAME : POINTER_TOUCHPAD);
    esp_elf_deinit(&elf);
    return valid;
}

static const body_elf_policy_t policy = {
    .supports = supported, .validate = validate, .separate_apps = true,
    .directory = CONFIG_ELF_FILE_SYSTEM_BASE_PATH,
    .storage_space = lcd_app_storage_space,
    .limit = 128 * 1024,
};
static unsigned installed_mask;

void pointer_slot_refresh(void) {
    installed_mask = 0;
    for (uint8_t app = 1; app <= TIME_STOP_APP; app++)
        if (supported(app) && body_elf_slot_present(app))
            installed_mask |= 1u << app;
}

void pointer_slot_init(void) {
    body_elf_slot_init(&policy);
    pointer_slot_refresh();
}

bool pointer_slot_present(uint8_t app) {
    return app <= TIME_STOP_APP && (installed_mask & (1u << app));
}

bool pointer_slot_read(uint8_t app, uint8_t **image, size_t *size) {
    return body_elf_slot_read(app, image, size);
}

bool pointer_slot_install(unsigned op, uint8_t app, const uint8_t *data, size_t size) {
    bool ok = body_elf_slot_install(op, app, data, size);
    if (ok && op == BODY_APP_COMMIT)
        pointer_slot_refresh();
    return ok;
}
