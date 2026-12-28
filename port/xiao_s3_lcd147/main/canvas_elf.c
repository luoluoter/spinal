#include "canvas_elf.h"
#include <sys/stat.h>
#include <errno.h>

#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <stdint.h>
#include <stdatomic.h>
#include <string.h>
#include <unistd.h>

#include "esp_dlfcn.h"
#include "body_ota.h"
#include "mbedtls/md.h"
#include "nvs.h"
#include "esp_elf.h"
#include "esp_log.h"
#include "esp_heap_caps.h"
#include "esp_partition.h"
#include "esp_spiffs.h"
#include "esp_timer.h"
#include "panel.h"
#include "touch.h"

#define STORE CONFIG_ELF_FILE_SYSTEM_BASE_PATH
/* Slot 2 is also used on devices running earlier firmware. Keep the on-flash
 * namespace, anti-rollback counter and signature domain stable across upgrades. */
#define CANVAS_STORAGE_KEY "aquarium"
#define CANVAS_SIGNATURE_DOMAIN_V1 "BODY-APP-AQUARIUM-V1"
#define ELF STORE "/" CANVAS_STORAGE_KEY ".so"
#define STAGING STORE "/" CANVAS_STORAGE_KEY "-stage.so"
#define BACKUP STORE "/" CANVAS_STORAGE_KEY ".prev"
#define MAX_PACKAGE (128 * 1024)

static void *module;
static uint16_t *previous;
static void (*cleanup)(void);
static bool symbols_ready;
static void (*animate)(uint16_t *, int, int, int);
static FILE *upload;
static unsigned total, expected_size;
static uint32_t release_version;
static uint8_t expected_digest[32];
static bool mounted;
/* Latest event from the input task; down events are consumed separately from held state. */
static atomic_uint touch_event;
static atomic_uint tap_event;
static unsigned tap_ticks, latched_tap;
#define TOUCH_DOWN (1u << 31)

extern float __divsf3(float, float);
static esp_elf_symbol_table_t symbols[] = {
    ESP_ELFSYM_EXPORT(__divsf3), ESP_ELFSYM_EXPORT(atan2f), ESP_ELFSYM_EXPORT(ceilf),
    ESP_ELFSYM_EXPORT(cosf), ESP_ELFSYM_EXPORT(floorf), ESP_ELFSYM_EXPORT(fmaxf),
    ESP_ELFSYM_EXPORT(fminf), ESP_ELFSYM_EXPORT(rand), ESP_ELFSYM_EXPORT(sinf),
    ESP_ELFSYM_EXPORT(sqrtf), ESP_ELFSYM_END,
};

static void *load_module(const char *path) {
    if (!symbols_ready)
        symbols_ready = esp_elf_register_symbol(symbols) == 0;
    void *handle = symbols_ready ? dlopen(strrchr(path, '/') + 1, RTLD_NOW) : NULL;
    if (!handle)
        ESP_LOGE("canvas_elf", "ELF load failed: %s", dlerror());
    return handle;
}

static bool mount(bool initialize) {
    if (mounted)
        return true;
    const esp_vfs_spiffs_conf_t conf = {
        .base_path = STORE, .partition_label = "board_apps", .max_files = 3,
    };
    if (esp_vfs_spiffs_register(&conf) == ESP_OK)
        return mounted = true;
    if (!initialize)
        return false;
    /* Only initialize erased storage. Preserve any existing filesystem or data. */
    const esp_partition_t *p = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                                       ESP_PARTITION_SUBTYPE_DATA_SPIFFS, "board_apps");
    uint32_t page[256];
    if (!p)
        return false;
    for (size_t at = 0; at < p->size; at += sizeof page) {
        if (esp_partition_read(p, at, page, sizeof page) != ESP_OK)
            return false;
        for (unsigned i = 0; i < sizeof page / sizeof *page; i++)
            if (page[i] != UINT32_MAX)
                return false;
    }
    return esp_spiffs_format("board_apps") == ESP_OK &&
           esp_vfs_spiffs_register(&conf) == ESP_OK && (mounted = true);
}

bool lcd_app_storage_space(size_t *total, size_t *used, bool initialize) {
    if (!mount(initialize) || esp_spiffs_info("board_apps", total, used) != ESP_OK)
        return false;
    /* SPIFFS needs free blocks for garbage collection and file metadata. */
    *total = *total * 3 / 4;
    return true;
}

static bool file_present(const char *path) {
    FILE *file = fopen(path, "rb");
    if (!file)
        return false;
    fclose(file);
    return true;
}

static const char *installed_path(void) {
    if (!mount(false))
        return NULL;
    if (file_present(ELF))
        return ELF;
    return file_present(BACKUP) ? BACKUP : NULL;
}

bool canvas_elf_present(void) {
    return installed_path() != NULL;
}

size_t canvas_elf_size(void) {
    const char *path = installed_path();
    struct stat info;
    return path && stat(path, &info) == 0 ? info.st_size : 0;
}

bool canvas_elf_remove(void) {
    if (!mount(false))
        return false;
    /* Remove the fallback first so interruption never resurrects it. */
    return (unlink(BACKUP) == 0 || errno == ENOENT) &&
           (unlink(ELF) == 0 || errno == ENOENT);
}

void canvas_elf_sample_touch(void) {
    int x, y, phase;
    if (!touch_poll(&x, &y, &phase))
        return;
    unsigned event = (unsigned)x | (unsigned)y << 10;
    if (phase != 2)
        event |= TOUCH_DOWN;
    atomic_store(&touch_event, event);
    if (phase == 0)
        atomic_store(&tap_event, event);
}

bool canvas_elf_start(body_fb_t *fb) {
    const char *path = installed_path();
    if (!path)
        return false;
    module = load_module(path);
    if (!module)
        return false;
    unsigned (*abi)(void) = dlsym(module, "body_app_abi");
    void (*start)(void) = dlsym(module, "body_app_start");
    animate = dlsym(module, "body_app_tick");
    size_t bytes = fb->w * fb->h * sizeof *previous;
    if (!abi || abi() != 1 || !start || !animate ||
        !(previous = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT))) {
        canvas_elf_stop();
        return false;
    }
    atomic_store(&touch_event, 0);
    atomic_store(&tap_event, 0);
    tap_ticks = latched_tap = 0;
    cleanup = dlsym(module, "body_app_stop");
    start();
    animate(fb->px, 0, 0, 0);
    memcpy(previous, fb->px, bytes);
    return true;
}

void canvas_elf_tick(body_fb_t *fb) {
    unsigned tap = atomic_exchange(&tap_event, 0);
    if (tap) {
        latched_tap = tap;
        tap_ticks = 6;
    }
    unsigned event = atomic_load(&touch_event);
    if (!(event & TOUCH_DOWN) && tap_ticks)
        event = latched_tap;
    if (tap_ticks)
        tap_ticks--;
    animate(fb->px, event & 1023, (event >> 10) & 1023, !!(event & TOUCH_DOWN));
    /* Send only changed tile runs. The app holds display ownership throughout. */
    for (int top = 0; top < fb->h; top += 16) {
        int h = fb->h - top < 16 ? fb->h - top : 16;
        int run = -1;
        for (int left = 0; left <= fb->w; left += 16) {
            bool changed = false;
            for (int row = 0; left < fb->w && row < h; row++) {
                size_t i = (top + row) * fb->w + left;
                if (memcmp(previous + i, fb->px + i, 16 * sizeof *previous) != 0)
                    changed = true;
            }
            if (changed && run < 0)
                run = left;
            if (!changed && run >= 0) {
                panel_flush_rect(fb, run, top, left - run, h);
                run = -1;
            }
        }
    }
    memcpy(previous, fb->px, fb->w * fb->h * sizeof *previous);
}

void canvas_elf_stop(void) {
    heap_caps_free(previous);
    previous = NULL;
    if (cleanup)
        cleanup();
    cleanup = NULL;
    if (module)
        dlclose(module);
    module = NULL;
    animate = NULL;
}

static uint32_t read_u32(const unsigned char *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static bool release_record(uint32_t version, bool save) {
    nvs_handle_t handle;
    if (nvs_open("body_apps", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    uint32_t recorded = 0;
    esp_err_t result = nvs_get_u32(handle, CANVAS_STORAGE_KEY, &recorded);
    bool ok = (result == ESP_OK || result == ESP_ERR_NVS_NOT_FOUND) && version > recorded;
    if (ok && save)
        ok = nvs_set_u32(handle, CANVAS_STORAGE_KEY, version) == ESP_OK && nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    return ok;
}

static bool signed_manifest(const unsigned char *data, unsigned size) {
    static const char domain[] = CANVAS_SIGNATURE_DOMAIN_V1;
    if (size <= 40 || size > 120)
        return false;
    unsigned char message[sizeof domain - 1 + 40];
    memcpy(message, domain, sizeof domain - 1);
    memcpy(message + sizeof domain - 1, data, 40);
    uint32_t version = read_u32(data + 4);
    if (!body_ota_verify_signature(message, sizeof message, data + 40, size - 40) ||
        !release_record(version, false))
        return false;
    release_version = version;
    memcpy(expected_digest, data + 8, sizeof expected_digest);
    return true;
}

static bool verify_digest(void) {
    FILE *file = fopen(STAGING, "rb");
    if (!file)
        return false;
    mbedtls_md_context_t sha;
    mbedtls_md_init(&sha);
    bool ok = mbedtls_md_setup(&sha, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 0) == 0 &&
              mbedtls_md_starts(&sha) == 0;
    unsigned char block[512], digest[32];
    size_t n;
    while (ok && (n = fread(block, 1, sizeof block, file)) != 0)
        ok = mbedtls_md_update(&sha, block, n) == 0;
    ok = ok && !ferror(file) && mbedtls_md_finish(&sha, digest) == 0 &&
         memcmp(digest, expected_digest, sizeof digest) == 0;
    mbedtls_md_free(&sha);
    fclose(file);
    return ok;
}

int canvas_elf_install(unsigned op, const unsigned char *data, unsigned size) {
    if (op == 4) { /* begin */
        release_version = 0;
        if (size != 0 && size != 4 && !signed_manifest(data, size))
            return 0;
        expected_size = size >= 4 ? read_u32(data) : 0;
        if (size >= 4 && (expected_size < 52 || expected_size > MAX_PACKAGE))
            return 0;
        if (upload)
            fclose(upload);
        upload = mount(true) ? fopen(STAGING, "wb") : NULL;
        total = 0;
        return upload != NULL;
    }
    if (op == 7) { /* abort */
        if (upload)
            fclose(upload);
        upload = NULL;
        if (mounted)
            unlink(STAGING);
        return 1;
    }
    if (!upload)
        return 0;
    if (op == 5) { /* append */
        if (!size || size > (expected_size ? expected_size : MAX_PACKAGE) - total || fwrite(data, 1, size, upload) != size)
            return 0;
        total += size;
        return 1;
    }
    int closed = fclose(upload);
    upload = NULL;
    if (closed || total < 52 || (expected_size && total != expected_size) ||
        (release_version && !verify_digest()))
        return 0;
    void *candidate = load_module(STAGING);
    if (!candidate)
        return 0;
    unsigned (*abi)(void) = dlsym(candidate, "body_app_abi");
    bool compatible = abi && abi() == 1 && dlsym(candidate, "body_app_start") &&
                      dlsym(candidate, "body_app_tick");
    dlclose(candidate);
    if (!compatible)
        return 0;
    if (file_present(ELF)) {
        unlink(BACKUP);
        if (rename(ELF, BACKUP) != 0)
            return 0;
    }
    if (rename(STAGING, ELF) != 0) {
        if (!file_present(ELF))
            rename(BACKUP, ELF);
        return 0;
    }
    if (release_version && !release_record(release_version, true)) {
        unlink(ELF);
        rename(BACKUP, ELF);
        return 0;
    }
    unlink(BACKUP);
    return 1;
}
