#include "sdcard.h"

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "board.h"
#include "driver/gpio.h"
#include "driver/sdspi_host.h"
#include "esp_log.h"
#include "esp_vfs_fat.h"

#define SD_MOUNT_PATH "/sd"
#define BOOKS_PATH SD_MOUNT_PATH "/books/"

enum {
    SD_STATUS = 16,
    SD_READ = 17,
    COMMAND_HEADER = 15,
    SD_MAX_READ = 512,
    SD_MAX_NAME = 12,
};

enum {
    READ_OK,
    READ_UNMOUNTED,
    READ_INVALID,
    READ_NOT_FOUND,
    READ_IO_ERROR,
};

static esp_err_t mount_result = ESP_ERR_INVALID_STATE;
static sdmmc_card_t *card;

bool board_sd_is_mounted(void) {
    return mount_result == ESP_OK;
}

void board_sd_mount(void) {
    sdmmc_host_t host = SDSPI_HOST_DEFAULT();
    host.slot = LCD_SPI_HOST;
    host.max_freq_khz = 4000;
    sdspi_device_config_t device = SDSPI_DEVICE_CONFIG_DEFAULT();
    device.host_id = LCD_SPI_HOST;
    device.gpio_cs = SD_CS;
    const esp_vfs_fat_mount_config_t config = {
        .format_if_mount_failed = false,
        .max_files = 2,
    };
    mount_result = esp_vfs_fat_sdspi_mount(SD_MOUNT_PATH, &host, &device, &config, &card);
    if (mount_result != ESP_OK) {
        gpio_set_level(SD_CS, 1);
        gpio_set_direction(SD_CS, GPIO_MODE_OUTPUT);
    }
    ESP_LOGI("sdcard", "microSD mount: %s", esp_err_to_name(mount_result));
}

static bool book_name_valid(const uint8_t *name, size_t length) {
    size_t stem = 0;
    while (stem < length && name[stem] != '.')
        stem++;
    if (stem < 1 || stem > 8 || stem + 2 > length || length - stem - 1 > 3)
        return false;
    for (size_t i = 0; i < length; i++) {
        uint8_t c = name[i];
        if (i != stem && !(c >= 'A' && c <= 'Z') && !(c >= '0' && c <= '9') && c != '_')
            return false;
    }
    return true;
}

static uint8_t read_book(const uint8_t *request, size_t length, uint32_t *offset,
                         uint32_t *total, uint8_t *data, size_t *size) {
    if (length <= 6 || length > 6 + SD_MAX_NAME || !book_name_valid(request + 6, length - 6))
        return READ_INVALID;
    *offset = (uint32_t)request[0] | (uint32_t)request[1] << 8 |
              (uint32_t)request[2] << 16 | (uint32_t)request[3] << 24;
    unsigned count = request[4] | (unsigned)request[5] << 8;
    if (*offset > INT32_MAX || !count || count > SD_MAX_READ)
        return READ_INVALID;
    if (mount_result != ESP_OK)
        return READ_UNMOUNTED;

    char path[sizeof(BOOKS_PATH) + SD_MAX_NAME] = BOOKS_PATH;
    memcpy(path + sizeof(BOOKS_PATH) - 1, request + 6, length - 6);
    int file = open(path, O_RDONLY);
    if (file < 0)
        return errno == ENOENT ? READ_NOT_FOUND : READ_IO_ERROR;

    struct stat info;
    uint8_t result = READ_IO_ERROR;
    if (fstat(file, &info) == 0 && info.st_size >= 0) {
        *total = (uint32_t)info.st_size;
        if (*offset > *total) {
            result = READ_INVALID;
        } else if (*offset == *total) {
            result = READ_OK;
        } else if (lseek(file, *offset, SEEK_SET) == (off_t)*offset) {
            ssize_t n = read(file, data, count);
            if (n >= 0) {
                *size = n;
                result = READ_OK;
            }
        }
    }
    close(file);
    return result;
}

static void put_le(uint8_t *p, uint64_t value, size_t width) {
    for (size_t i = 0; i < width; i++) {
        p[i] = (uint8_t)value;
        value >>= 8;
    }
}

bool board_sd_command(const body_session_cfg_t *cfg, const body_frame_t *frame) {
    if (frame->length < COMMAND_HEADER)
        return false;
    const uint8_t *p = frame->payload;
    if (p[1] != SD_STATUS && p[1] != SD_READ)
        return false;

    uint8_t reply[17 + SD_MAX_READ] = {p[0], p[1], p[2], p[3], p[4], p[5], 'S', 'D'};
    if (p[1] == SD_STATUS) {
        if (frame->length != COMMAND_HEADER)
            return true;
        uint64_t capacity = mount_result == ESP_OK ? (uint64_t)card->csd.capacity * card->csd.sector_size : 0;
        put_le(reply + 8, mount_result, 4);
        put_le(reply + 12, capacity, 8);
        body_session_send(cfg, BODY_FTYPE_EVENT, reply, 20);
    } else {
        uint32_t offset = 0, total = 0;
        size_t size = 0;
        reply[8] = read_book(p + COMMAND_HEADER, frame->length - COMMAND_HEADER,
                             &offset, &total, reply + 17, &size);
        put_le(reply + 9, offset, 4);
        put_le(reply + 13, total, 4);
        body_session_send(cfg, BODY_FTYPE_EVENT, reply, 17 + size);
    }
    return true;
}
