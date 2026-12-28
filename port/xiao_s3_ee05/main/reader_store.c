#include "reader_store.h"
#include "ee05_reader_abi.h"

#include <stdlib.h>

#include "esp_partition.h"
#include "esp_random.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"

enum { STORAGE_START = 0x80000, BANK_BYTES = 0x300000, SECTOR_BYTES = 4096,
       MAGIC = 0x314b4f42, UPLOAD_IDLE_US = 180 * 1000000 };
typedef struct {
    uint32_t magic, revision, pages, crc;
    uint32_t page_crc[EE05_READER_MAX_PAGES];
    uint32_t header_crc;
} book_t;

_Static_assert(SECTOR_BYTES + EE05_READER_MAX_PAGES * EE05_READER_PAGE_BYTES <= BANK_BYTES, "Reader bank too small");
_Static_assert(sizeof(book_t) <= SECTOR_BYTES, "Reader header too large");

static const esp_partition_t *storage;
static book_t book;
static uint8_t bank;
static uint8_t *bitmap;
static struct {
    uint32_t token, expected_crc;
    size_t received, erased_until;
    int64_t expires_at;
    uint8_t bank, pages;
} upload;

static size_t start_of(unsigned index) { return STORAGE_START + index * BANK_BYTES; }
static size_t page_offset(unsigned index, unsigned page) {
    return start_of(index) + SECTOR_BYTES + (page - 1) * EE05_READER_PAGE_BYTES;
}

static uint32_t header_crc(const book_t *header) {
    return esp_rom_crc32_le(0, (const uint8_t *)header, offsetof(book_t, header_crc));
}

void reader_store_init(void) {
    const esp_partition_t *partition = esp_partition_find_first(
        ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_SPIFFS, "storage");
    if (!partition || partition->size < STORAGE_START + 2 * BANK_BYTES)
        return;
    storage = partition;
    for (uint8_t index = 0; index < 2; index++) {
        book_t candidate;
        if (esp_partition_read(storage, start_of(index), &candidate, sizeof candidate) == ESP_OK &&
            candidate.magic == MAGIC && candidate.revision > book.revision &&
            candidate.pages && candidate.pages <= EE05_READER_MAX_PAGES && header_crc(&candidate) == candidate.header_crc) {
            book = candidate;
            bank = index;
        }
    }
}

uint8_t reader_store_pages(void) { return book.pages; }
uint32_t reader_store_revision(void) { return book.revision; }
uint32_t reader_store_crc(void) { return book.crc; }

static bool read_page(uint8_t index, uint8_t page) {
    if (!bitmap)
        bitmap = malloc(EE05_READER_PAGE_BYTES);
    return bitmap && esp_partition_read(storage, page_offset(index, page), bitmap, EE05_READER_PAGE_BYTES) == ESP_OK;
}

const uint8_t *reader_store_read(uint8_t page) {
    if (!page || page > book.pages || !read_page(bank, page) ||
        esp_rom_crc32_le(0, bitmap, EE05_READER_PAGE_BYTES) != book.page_crc[page - 1])
        return NULL;
    return bitmap;
}

void reader_store_abort(void) { upload.token = 0; }

static bool owns_upload(uint32_t token) {
    if (upload.token && esp_timer_get_time() >= upload.expires_at)
        reader_store_abort();
    return token && upload.token == token;
}

uint32_t reader_store_begin(uint8_t pages, uint32_t crc) {
    if (!storage || !pages || pages > EE05_READER_MAX_PAGES || owns_upload(upload.token) ||
        book.revision == UINT32_MAX)
        return 0;
    upload.bank = book.revision ? bank ^ 1 : 0;
    if (esp_partition_erase_range(storage, start_of(upload.bank), SECTOR_BYTES) != ESP_OK)
        return 0;
    upload.token = esp_random();
    if (!upload.token)
        upload.token = 1;
    upload.pages = pages;
    upload.received = 0;
    upload.erased_until = start_of(upload.bank) + SECTOR_BYTES;
    upload.expected_crc = crc;
    upload.expires_at = esp_timer_get_time() + UPLOAD_IDLE_US;
    return upload.token;
}

uint8_t reader_store_next_page(void) {
    return upload.token ? upload.received / EE05_READER_PAGE_BYTES + 1 : 0;
}

bool reader_store_append(uint32_t token, uint8_t page, uint16_t offset, const uint8_t *data, size_t size) {
    if (!owns_upload(token) || !size || page != reader_store_next_page() || page > upload.pages ||
        offset != upload.received % EE05_READER_PAGE_BYTES || size > EE05_READER_PAGE_BYTES - offset)
        return false;
    size_t address = page_offset(upload.bank, page) + offset;
    if (address + size > upload.erased_until) {
        if (esp_partition_erase_range(storage, upload.erased_until, SECTOR_BYTES) != ESP_OK)
            return false;
        upload.erased_until += SECTOR_BYTES;
    }
    if (esp_partition_write(storage, address, data, size) != ESP_OK)
        return false;
    upload.received += size;
    upload.expires_at = esp_timer_get_time() + UPLOAD_IDLE_US;
    return true;
}

bool reader_store_commit(uint32_t token) {
    if (!owns_upload(token) || upload.received != upload.pages * EE05_READER_PAGE_BYTES)
        return false;

    book_t next = {.magic = MAGIC, .revision = book.revision + 1, .pages = upload.pages};
    uint8_t target = upload.bank;
    reader_store_abort();
    for (uint8_t page = 1; page <= next.pages; page++) {
        if (!read_page(target, page))
            return false;
        next.page_crc[page - 1] = esp_rom_crc32_le(0, bitmap, EE05_READER_PAGE_BYTES);
        next.crc = esp_rom_crc32_le(next.crc, bitmap, EE05_READER_PAGE_BYTES);
    }
    if (next.crc != upload.expected_crc)
        return false;
    next.header_crc = header_crc(&next);
    if (esp_partition_write(storage, start_of(target), &next, sizeof next) != ESP_OK)
        return false;
    book = next;
    bank = target;
    return true;
}

bool reader_store_cancel(uint32_t token) {
    if (!owns_upload(token))
        return false;
    reader_store_abort();
    return true;
}
