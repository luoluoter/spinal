#ifndef EE05_READER_STORE_H
#define EE05_READER_STORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

void reader_store_init(void);
uint8_t reader_store_pages(void);
uint32_t reader_store_revision(void);
uint32_t reader_store_crc(void);
const uint8_t *reader_store_read(uint8_t page);
uint32_t reader_store_begin(uint8_t pages, uint32_t crc);
bool reader_store_append(uint32_t token, uint8_t page, uint16_t offset, const uint8_t *data, size_t size);
bool reader_store_commit(uint32_t token);
bool reader_store_cancel(uint32_t token);
void reader_store_abort(void);
uint8_t reader_store_next_page(void);

#endif
