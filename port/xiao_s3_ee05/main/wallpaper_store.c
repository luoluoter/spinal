#include "wallpaper_store.h"

#include <stdlib.h>
#include <string.h>
#include "esp_partition.h"
#include "esp_rom_crc.h"

enum { MAGIC = 0x31505745, BANK_BYTES = 12 * 4096 };
typedef struct { uint32_t magic, revision, crc, bytes; } header_t;
typedef struct { uint32_t revision, crc; unsigned bank; bool present; } record_t;
_Static_assert(BANK_BYTES >= EE05_WALLPAPER_BYTES + sizeof(header_t), "wallpaper bank too small");

static const esp_partition_t *storage;
static record_t table[EE05_WALLPAPER_SLOTS];
static uint8_t *bitmap;
static uint8_t *upload;
static unsigned upload_slot;
static size_t received;
static uint32_t expected_crc;

static size_t offset(unsigned slot, unsigned bank) {
    return ((slot - 1) * 2 + bank) * BANK_BYTES;
}

static bool read_bank(unsigned slot, unsigned bank, header_t *header) {
    const size_t address = offset(slot, bank);
    if (esp_partition_read(storage, address, header, sizeof *header) != ESP_OK ||
        header->magic != MAGIC || !header->revision)
        return false;
    if (!header->bytes)
        return header->crc == 0;
    return header->bytes == EE05_WALLPAPER_BYTES &&
           esp_partition_read(storage, address + sizeof *header, bitmap, EE05_WALLPAPER_BYTES) == ESP_OK &&
           esp_rom_crc32_le(0, bitmap, EE05_WALLPAPER_BYTES) == header->crc;
}

void wallpaper_store_init(void) {
    storage = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_SPIFFS, "storage");
    if (!storage || storage->size < EE05_WALLPAPER_SLOTS * 2 * BANK_BYTES)
        return;
    bitmap = malloc(EE05_WALLPAPER_BYTES);
    if (!bitmap)
        return;

    for (unsigned slot = 1; slot <= EE05_WALLPAPER_SLOTS; slot++) {
        record_t *record = &table[slot - 1];
        for (unsigned bank = 0; bank < 2; bank++) {
            header_t header;
            if (read_bank(slot, bank, &header) && header.revision > record->revision)
                *record = (record_t){header.revision, header.crc, bank, header.bytes != 0};
        }
    }
}

uint8_t wallpaper_store_mask(void) {
    uint8_t mask = 0;
    for (unsigned i = 0; i < EE05_WALLPAPER_SLOTS; i++)
        if (table[i].present)
            mask |= 1u << i;
    return mask;
}

uint32_t wallpaper_store_crc(uint8_t slot) {
    return slot >= 1 && slot <= EE05_WALLPAPER_SLOTS ? table[slot - 1].crc : 0;
}

const uint8_t *wallpaper_store_read(void *context, uint8_t slot) {
    (void)context;
    if (slot < 1 || slot > EE05_WALLPAPER_SLOTS || !table[slot - 1].present)
        return NULL;
    header_t header;
    return read_bank(slot, table[slot - 1].bank, &header) && header.bytes ? bitmap : NULL;
}

bool wallpaper_store_read_chunk(uint8_t slot, size_t start, uint8_t *data, size_t size) {
    if (slot < 1 || slot > EE05_WALLPAPER_SLOTS || !table[slot - 1].present ||
        start >= EE05_WALLPAPER_BYTES || !size || size > EE05_WALLPAPER_BYTES - start)
        return false;
    const record_t *record = &table[slot - 1];
    size_t address = offset(slot, record->bank) + sizeof(header_t) + start;
    return esp_partition_read(storage, address, data, size) == ESP_OK;
}

bool wallpaper_store_clear(uint8_t slot) {
    if (!bitmap || slot < 1 || slot > EE05_WALLPAPER_SLOTS || upload)
        return false;
    record_t *record = &table[slot - 1];
    if (!record->present)
        return true;

    /* Keep the previous bank until the empty revision commits. */
    unsigned bank = record->bank ^ 1;
    size_t address = offset(slot, bank);
    header_t header = {MAGIC, record->revision + 1, 0, 0};
    if (!header.revision || esp_partition_erase_range(storage, address, BANK_BYTES) != ESP_OK ||
        esp_partition_write(storage, address, &header, sizeof header) != ESP_OK)
        return false;
    *record = (record_t){header.revision, 0, bank, false};
    return true;
}

void wallpaper_store_abort(void) {
    free(upload);
    upload = NULL;
    upload_slot = received = 0;
}

bool wallpaper_store_begin(uint8_t slot, uint32_t crc) {
    if (!bitmap || slot < 1 || slot > EE05_WALLPAPER_SLOTS)
        return false;
    wallpaper_store_abort();
    upload = malloc(EE05_WALLPAPER_BYTES);
    upload_slot = upload ? slot : 0;
    expected_crc = crc;
    return upload != NULL;
}

bool wallpaper_store_append(uint8_t slot, const uint8_t *data, size_t size) {
    if (!upload || slot != upload_slot || !size || size > EE05_WALLPAPER_BYTES - received)
        return false;
    memcpy(upload + received, data, size);
    received += size;
    return true;
}

bool wallpaper_store_commit(uint8_t slot) {
    if (!upload || slot != upload_slot || received != EE05_WALLPAPER_BYTES ||
        esp_rom_crc32_le(0, upload, received) != expected_crc)
        return false;
    record_t *record = &table[slot - 1];
    if (record->present && record->crc == expected_crc && wallpaper_store_read(NULL, slot) &&
        memcmp(bitmap, upload, received) == 0)
        return true;
    unsigned bank = record->revision ? record->bank ^ 1 : 0;
    size_t address = offset(slot, bank);
    header_t header = {MAGIC, record->revision + 1, expected_crc, received};
    bool ok = header.revision &&
        esp_partition_erase_range(storage, address, BANK_BYTES) == ESP_OK &&
        esp_partition_write(storage, address + sizeof header, upload, received) == ESP_OK &&
        esp_partition_read(storage, address + sizeof header, bitmap, received) == ESP_OK &&
        esp_rom_crc32_le(0, bitmap, received) == expected_crc &&
        esp_partition_write(storage, address, &header, sizeof header) == ESP_OK;
    if (ok)
        *record = (record_t){header.revision, header.crc, bank, true};
    return ok;
}
