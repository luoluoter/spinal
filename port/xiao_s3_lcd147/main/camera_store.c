#include "camera_store.h"

#include <dirent.h>
#include <errno.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "esp_partition.h"
#include "esp_spiffs.h"
#include "esp_vfs_fat.h"
#include "sdcard.h"

#define INTERNAL_LABEL "storage"
#define INTERNAL_PATH "/photos"
#define INTERNAL_PREFIX "CAM_"
#define SD_PATH "/sd"
#define SD_PHOTOS SD_PATH "/DCIM/BODY"

static bool internal_is_erased(void) {
    const esp_partition_t *partition = esp_partition_find_first(
        ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_SPIFFS, INTERNAL_LABEL);
    if (!partition)
        return false;
    uint8_t block[512];
    for (size_t offset = 0; offset < partition->size; offset += sizeof block) {
        if (esp_partition_read(partition, offset, block, sizeof block) != ESP_OK)
            return false;
        for (size_t i = 0; i < sizeof block; ++i)
            if (block[i] != UINT8_MAX)
                return false;
    }
    return true;
}

static bool make_directory(const char *path) {
    if (mkdir(path, 0775) == 0)
        return true;
    struct stat info;
    return errno == EEXIST && stat(path, &info) == 0 && S_ISDIR(info.st_mode);
}

esp_err_t camera_store_open(camera_store_t *store) {
    store->kind = CAMERA_STORE_UNAVAILABLE;
    if (board_sd_is_mounted()) {
        if (!make_directory(SD_PATH "/DCIM") || !make_directory(SD_PHOTOS))
            return ESP_FAIL;
        store->kind = CAMERA_STORE_SD;
        return ESP_OK;
    }
    if (!esp_spiffs_mounted(INTERNAL_LABEL)) {
        esp_vfs_spiffs_conf_t config = {
            .base_path = INTERNAL_PATH,
            .partition_label = INTERNAL_LABEL,
            .max_files = 2,
        };
        esp_err_t result = esp_vfs_spiffs_register(&config);
        if (result != ESP_OK && internal_is_erased()) {
            config.format_if_mount_failed = true;
            result = esp_vfs_spiffs_register(&config);
        }
        if (result != ESP_OK)
            return result;
    }
    store->kind = CAMERA_STORE_INTERNAL;
    return ESP_OK;
}

esp_err_t camera_store_available(const camera_store_t *store, uint64_t *bytes) {
    if (store->kind == CAMERA_STORE_SD) {
        uint64_t total;
        return esp_vfs_fat_info(SD_PATH, &total, bytes);
    }
    if (store->kind == CAMERA_STORE_INTERNAL) {
        size_t total, used;
        esp_err_t result = esp_spiffs_info(INTERNAL_LABEL, &total, &used);
        if (result == ESP_OK)
            *bytes = total > used ? total - used : 0;
        return result;
    }
    return ESP_ERR_INVALID_STATE;
}

static void photo_path(const camera_store_t *store, uint32_t id, char path[32]) {
    const char *root = store->kind == CAMERA_STORE_SD ? SD_PHOTOS "/" :
                                                       INTERNAL_PATH "/" INTERNAL_PREFIX;
    snprintf(path, 32, "%s%08" PRIX32 ".JPG", root, id);
}

static bool photo_id(const char *name, uint32_t *id) {
    if (strlen(name) != 12 || strcmp(name + 8, ".JPG") != 0)
        return false;
    uint32_t value = 0;
    for (size_t i = 0; i < 8; ++i) {
        char digit = name[i];
        if (digit >= '0' && digit <= '9')
            value = value * 16 + digit - '0';
        else if (digit >= 'A' && digit <= 'F')
            value = value * 16 + digit - 'A' + 10;
        else
            return false;
    }
    *id = value;
    return true;
}

esp_err_t camera_store_adjacent(const camera_store_t *store, uint32_t id,
                                 bool newer, uint32_t *match) {
    if (store->kind == CAMERA_STORE_UNAVAILABLE)
        return ESP_ERR_INVALID_STATE;
    DIR *directory = opendir(store->kind == CAMERA_STORE_SD ? SD_PHOTOS : INTERNAL_PATH);
    if (!directory)
        return ESP_FAIL;
    bool found = false;
    uint32_t best = 0;
    struct dirent *entry;
    while ((entry = readdir(directory)) != NULL) {
        const char *name = entry->d_name;
        if (store->kind == CAMERA_STORE_INTERNAL) {
            if (strncmp(name, INTERNAL_PREFIX, sizeof INTERNAL_PREFIX - 1) != 0)
                continue;
            name += sizeof INTERNAL_PREFIX - 1;
        }
        uint32_t candidate;
        if (!photo_id(name, &candidate))
            continue;
        if (newer ? candidate > id && (!found || candidate < best)
                  : candidate < id && (!found || candidate > best)) {
            best = candidate;
            found = true;
        }
    }
    closedir(directory);
    if (!found)
        return ESP_ERR_NOT_FOUND;
    *match = best;
    return ESP_OK;
}

esp_err_t camera_store_save(const camera_store_t *store, uint32_t id,
                             const uint8_t *jpeg, size_t size) {
    if (store->kind == CAMERA_STORE_UNAVAILABLE)
        return ESP_ERR_INVALID_STATE;
    if (!jpeg || size < 4 || jpeg[0] != 0xff || jpeg[1] != 0xd8 ||
        jpeg[size - 2] != 0xff || jpeg[size - 1] != 0xd9)
        return ESP_ERR_INVALID_ARG;
    char path[32], temporary[32];
    photo_path(store, id, path);
    snprintf(temporary, sizeof temporary, "%s", path);
    snprintf(temporary + strlen(temporary) - 3, 4, "TMP");
    struct stat info;
    if (stat(path, &info) == 0)
        return ESP_ERR_INVALID_STATE;
    if (errno != ENOENT)
        return ESP_FAIL;
    FILE *file = fopen(temporary, "wb");
    if (!file)
        return errno == ENOSPC ? ESP_ERR_NO_MEM : ESP_FAIL;
    bool written = fwrite(jpeg, 1, size, file) == size;
    bool closed = fclose(file) == 0;
    if (written && closed && rename(temporary, path) == 0)
        return ESP_OK;
    int error = errno;
    unlink(temporary);
    return error == ENOSPC ? ESP_ERR_NO_MEM : ESP_FAIL;
}

esp_err_t camera_store_read(const camera_store_t *store, uint32_t id,
                             uint8_t *jpeg, size_t capacity, size_t *size) {
    if (store->kind == CAMERA_STORE_UNAVAILABLE)
        return ESP_ERR_INVALID_STATE;
    char path[32];
    photo_path(store, id, path);
    struct stat info;
    if (stat(path, &info) < 0)
        return errno == ENOENT ? ESP_ERR_NOT_FOUND : ESP_FAIL;
    if (info.st_size < 4 || (uint64_t)info.st_size > capacity)
        return ESP_ERR_INVALID_SIZE;
    FILE *file = fopen(path, "rb");
    if (!file)
        return ESP_FAIL;
    size_t actual = fread(jpeg, 1, (size_t)info.st_size, file);
    bool closed = fclose(file) == 0;
    if (!closed || actual != (size_t)info.st_size)
        return ESP_FAIL;
    *size = actual;
    return ESP_OK;
}

esp_err_t camera_store_delete(const camera_store_t *store, uint32_t id) {
    if (store->kind == CAMERA_STORE_UNAVAILABLE)
        return ESP_ERR_INVALID_STATE;
    char path[32];
    photo_path(store, id, path);
    if (unlink(path) == 0)
        return ESP_OK;
    return errno == ENOENT ? ESP_ERR_NOT_FOUND : ESP_FAIL;
}
