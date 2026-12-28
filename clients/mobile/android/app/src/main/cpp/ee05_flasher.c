#include <errno.h>
#include <jni.h>
#include <linux/usbdevice_fs.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

#include "esp_loader.h"

enum { SECTOR_SIZE = 4096, PARTITION_TABLE = 0x8000 };

typedef struct {
    esp_loader_port_t base;
    int fd, control, input, output;
    uint64_t deadline;
    bool control_failed;
    uint8_t rx[64];
    size_t first, last;
} android_usb_port_t;

static uint64_t now_ms(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static void start_timer(esp_loader_port_t *base, uint32_t timeout) {
    container_of(base, android_usb_port_t, base)->deadline = now_ms() + timeout;
}

static uint32_t remaining_time(esp_loader_port_t *base) {
    uint64_t now = now_ms();
    uint64_t deadline = container_of(base, android_usb_port_t, base)->deadline;
    return deadline > now ? (uint32_t)(deadline - now) : 0;
}

static void delay_ms(esp_loader_port_t *base, uint32_t ms) {
    (void)base;
    usleep(ms * 1000);
}

static void control_lines(android_usb_port_t *port, unsigned mask) {
    struct usbdevfs_ctrltransfer command = {
        .bRequestType = 0x21, .bRequest = 0x22, .wValue = mask,
        .wIndex = port->control, .timeout = 500
    };
    if (ioctl(port->fd, USBDEVFS_CONTROL, &command) < 0)
        port->control_failed = true;
}

static void enter_bootloader(esp_loader_port_t *base) {
    android_usb_port_t *port = container_of(base, android_usb_port_t, base);
    control_lines(port, 0);
    delay_ms(base, 100);
    control_lines(port, 1);
    delay_ms(base, 100);
    control_lines(port, 3);
    control_lines(port, 2);
    delay_ms(base, 100);
    control_lines(port, 0);
    delay_ms(base, 200);
}

static void reset_target(esp_loader_port_t *base) {
    android_usb_port_t *port = container_of(base, android_usb_port_t, base);
    control_lines(port, 2);
    delay_ms(base, 200);
    control_lines(port, 0);
    delay_ms(base, 200);
}

static esp_loader_error_t usb_write(esp_loader_port_t *base, const uint8_t *data,
                                    uint16_t size, uint32_t timeout) {
    android_usb_port_t *port = container_of(base, android_usb_port_t, base);
    if (port->control_failed)
        return ESP_LOADER_ERROR_FAIL;
    if (!timeout)
        return ESP_LOADER_ERROR_TIMEOUT;
    struct usbdevfs_bulktransfer request = {
        .ep = port->output, .len = size, .timeout = timeout, .data = (void *)data
    };
    int written = ioctl(port->fd, USBDEVFS_BULK, &request);
    return written == size ? ESP_LOADER_SUCCESS :
           written < 0 && errno == ETIMEDOUT ? ESP_LOADER_ERROR_TIMEOUT : ESP_LOADER_ERROR_FAIL;
}

static esp_loader_error_t usb_read(esp_loader_port_t *base, uint8_t *data,
                                   uint16_t size, uint32_t timeout) {
    android_usb_port_t *port = container_of(base, android_usb_port_t, base);
    uint64_t until = now_ms() + timeout;
    while (size) {
        if (port->first == port->last) {
            uint64_t now = now_ms();
            if (now >= until)
                return ESP_LOADER_ERROR_TIMEOUT;
            struct usbdevfs_bulktransfer request = {
                .ep = port->input, .len = sizeof(port->rx), .data = port->rx,
                .timeout = (uint32_t)(until - now)
            };
            int received = ioctl(port->fd, USBDEVFS_BULK, &request);
            if (received < 0)
                return errno == ETIMEDOUT ? ESP_LOADER_ERROR_TIMEOUT : ESP_LOADER_ERROR_FAIL;
            port->first = 0;
            port->last = (size_t)received;
        }
        size_t count = port->last - port->first;
        if (count > size)
            count = size;
        memcpy(data, port->rx + port->first, count);
        port->first += count;
        data += count;
        size -= count;
    }
    return ESP_LOADER_SUCCESS;
}

static const esp_loader_port_ops_t port_ops = {
    .start_timer = start_timer, .remaining_time = remaining_time, .delay_ms = delay_ms,
    .read = usb_read, .write = usb_write,
    .enter_bootloader = enter_bootloader, .reset_target = reset_target,
};

static uint32_t le32(const uint8_t *value) {
    return value[0] | (uint32_t)value[1] << 8 | (uint32_t)value[2] << 16 |
           (uint32_t)value[3] << 24;
}

static bool supported_partitions(const uint8_t *table) {
    static const struct {
        uint8_t type, subtype;
        uint32_t offset, size;
        char name[16];
    } layout[] = {
        {1, 2, 0x9000, 0x6000, "nvs"}, {1, 0, 0xf000, 0x2000, "otadata"},
        {1, 1, 0x11000, 0x1000, "phy_init"}, {0, 0, 0x20000, 0x2e0000, "factory"},
        {0, 16, 0x300000, 0x320000, "ota_0"}, {0, 17, 0x620000, 0x320000, "ota_1"},
        {1, 0x82, 0x940000, 0x690000, "storage"}
    };
    for (size_t i = 0; i < sizeof(layout) / sizeof(layout[0]); i++, table += 32) {
        if (table[0] != 0xaa || table[1] != 0x50 || table[2] != layout[i].type ||
            table[3] != layout[i].subtype || le32(table + 4) != layout[i].offset ||
            le32(table + 8) != layout[i].size || memcmp(table + 12, layout[i].name, 16) ||
            le32(table + 28))
            return false;
    }
    return (table[0] == 0xeb && table[1] == 0xeb) || (table[0] == 0xff && table[1] == 0xff);
}

static int confirmed_slot(const uint8_t *metadata, bool require_valid) {
    uint32_t newest = 0, state = 0;
    for (unsigned i = 0; i < 2; i++) {
        const uint8_t *record = metadata + i * SECTOR_SIZE;
        uint32_t sequence = le32(record);
        uint32_t candidate_state = le32(record + 24);
        if (sequence == UINT32_MAX || sequence <= newest ||
            candidate_state == 3 || candidate_state == 4 ||
            le32(record + 28) != crc32(UINT32_MAX, record, 4))
            continue;
        newest = sequence;
        state = candidate_state;
    }
    if (!newest || (state != 2 && (require_valid || state != UINT32_MAX)))
        return -1;
    return (int)((newest - 1) % 2);
}

static bool is_ee05(const uint8_t *header, const char *version) {
    static const char project[32] = "body_xiao_s3_ee05";
    return header[0] == 0xe9 && header[12] == 9 && header[13] == 0 &&
           le32(header + 32) == 0xabcd5432 && !memcmp(header + 80, project, sizeof(project)) &&
           strnlen(version, 32) < 32 && !strncmp((const char *)header + 48, version, 32);
}

static void fail(JNIEnv *env, const char *stage, esp_loader_error_t error) {
    char message[120];
    snprintf(message, sizeof(message), "EE05 upgrade: %s (%d)", stage, error);
    (*env)->ThrowNew(env, (*env)->FindClass(env, "java/io/IOException"), message);
}

static esp_loader_error_t write_slot(esp_loader_t *loader, uint32_t address,
                                    const uint8_t *image, size_t length) {
    esp_loader_flash_cfg_t config = {
        .offset = address, .image_size = (uint32_t)length, .block_size = 4096,
    };
    esp_loader_error_t result = esp_loader_flash_start(loader, &config);
    for (size_t offset = 0; result == ESP_LOADER_SUCCESS && offset < length; offset += config.block_size) {
        size_t count = length - offset;
        if (count > config.block_size)
            count = config.block_size;
        result = esp_loader_flash_write(loader, &config, image + offset, (uint32_t)count);
    }
    if (result == ESP_LOADER_SUCCESS)
        result = esp_loader_flash_finish(loader, &config);
    return result;
}

JNIEXPORT jint JNICALL
Java_org_body_body_1mobile_Ee05FirmwareUpgrade_writeInactive(
    JNIEnv *env, jobject self, jint fd, jint control, jint input, jint output,
    jstring serial, jstring previous_version, jstring next_version,
    jbyteArray image, jbyteArray backup) {
    const uint32_t locations[] = {0x300000, 0x620000};
    jsize length = (*env)->GetArrayLength(env, image);
    if (length < 112 || length > 0x320000 || (length % 4) ||
        (*env)->GetArrayLength(env, backup) != 2 * SECTOR_SIZE) {
        fail(env, "invalid image or backup size", ESP_LOADER_ERROR_INVALID_PARAM);
        return -1;
    }

    jbyte *bytes = (*env)->GetByteArrayElements(env, image, NULL);
    const char *target = (*env)->GetStringUTFChars(env, next_version, NULL);
    const char *previous = (*env)->GetStringUTFChars(env, previous_version, NULL);
    const char *usb_serial = (*env)->GetStringUTFChars(env, serial, NULL);
    if (!bytes || !target || !previous || !usb_serial)
        goto release;

    const char *error_stage = "image header does not match EE05";
    int slot = -1;
    esp_loader_error_t error = ESP_LOADER_ERROR_INVALID_PARAM;
    if (!is_ee05((const uint8_t *)bytes, target))
        goto report;
    android_usb_port_t port = {.base = {.ops = &port_ops}, .fd = fd, .control = control,
                              .input = input, .output = output};
    esp_loader_t loader;
    esp_loader_connect_args_t args = {.sync_timeout = 700, .trials = 4};
    uint8_t block[2 * SECTOR_SIZE];
    uint8_t mac[6];
    char detected[18];

    error_stage = "enter ROM and load ESP32-S3 flasher";
    error = esp_loader_init_serial(&loader, &port.base);
    if (error != ESP_LOADER_SUCCESS)
        goto report;
    error = esp_loader_connect_with_stub(&loader, &args);
    if (error != ESP_LOADER_SUCCESS)
        goto reset;

    error_stage = "ROM hardware identity";
    error = esp_loader_read_mac(&loader, mac);
    if (error != ESP_LOADER_SUCCESS)
        goto reset;
    snprintf(detected, sizeof(detected), "%02X:%02X:%02X:%02X:%02X:%02X",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    if (esp_loader_get_target(&loader) != ESP32S3_CHIP || strcmp(detected, usb_serial)) {
        error = ESP_LOADER_ERROR_INVALID_TARGET;
        goto reset;
    }

    error_stage = "read and validate the EE05 partition table";
    error = esp_loader_flash_read(&loader, block, PARTITION_TABLE, SECTOR_SIZE);
    if (error != ESP_LOADER_SUCCESS)
        goto reset;
    if (!supported_partitions(block)) {
        error = ESP_LOADER_ERROR_INVALID_PARAM;
        goto reset;
    }
    error_stage = "read the confirmed A/B boot record";
    error = esp_loader_flash_read(&loader, block, 0xf000, sizeof(block));
    if (error != ESP_LOADER_SUCCESS)
        goto reset;
    slot = confirmed_slot(block, !strncmp(target, "0.5.36-l", 8));
    if (slot < 0) {
        error = ESP_LOADER_ERROR_INVALID_PARAM;
        goto reset;
    }
    (*env)->SetByteArrayRegion(env, backup, 0, sizeof(block), (const jbyte *)block);

    error_stage = "save the previous boot record on Android";
    jmethodID save = (*env)->GetMethodID(env, (*env)->GetObjectClass(env, self),
                                         "saveBackup", "(Ljava/lang/String;[B)V");
    if (save)
        (*env)->CallVoidMethod(env, self, save, serial, backup);
    if (!save || (*env)->ExceptionCheck(env)) {
        error = ESP_LOADER_ERROR_FAIL;
        goto reset;
    }

    error_stage = "active partition does not match the running firmware";
    error = esp_loader_flash_read(&loader, block, locations[slot], SECTOR_SIZE);
    if (error != ESP_LOADER_SUCCESS)
        goto reset;
    if (!is_ee05(block, previous)) {
        error = ESP_LOADER_ERROR_INVALID_PARAM;
        goto reset;
    }

    error_stage = "write and verify inactive partition";
    slot = 1 - slot;
    error = write_slot(&loader, locations[slot], (const uint8_t *)bytes, (size_t)length);

reset:
    reset_target(&port.base);
    if (error == ESP_LOADER_SUCCESS && port.control_failed) {
        error_stage = "reset to the original firmware before switching";
        error = ESP_LOADER_ERROR_FAIL;
    }
report:
    if (error != ESP_LOADER_SUCCESS) {
        if (!(*env)->ExceptionCheck(env))
            fail(env, error_stage, error);
        slot = -1;
    }
    (*env)->ReleaseByteArrayElements(env, image, bytes, JNI_ABORT);
    (*env)->ReleaseStringUTFChars(env, next_version, target);
    (*env)->ReleaseStringUTFChars(env, previous_version, previous);
    (*env)->ReleaseStringUTFChars(env, serial, usb_serial);
    return slot;
release:
    if (bytes) (*env)->ReleaseByteArrayElements(env, image, bytes, JNI_ABORT);
    if (target) (*env)->ReleaseStringUTFChars(env, next_version, target);
    if (previous) (*env)->ReleaseStringUTFChars(env, previous_version, previous);
    if (usb_serial) (*env)->ReleaseStringUTFChars(env, serial, usb_serial);
    return -1;
}
