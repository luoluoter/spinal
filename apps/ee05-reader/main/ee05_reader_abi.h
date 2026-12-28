#ifndef EE05_READER_ABI_H
#define EE05_READER_ABI_H

#include "ee05_canvas_abi.h"

#define EE05_READER_ABI 0x4545303bu
enum { EE05_READER_WIDTH = 800, EE05_READER_HEIGHT = 480, EE05_READER_MAX_PAGES = 64,
       EE05_READER_PAGE_BYTES = EE05_READER_WIDTH * EE05_READER_HEIGHT / 8 };
enum { EE05_READER_RESUME, EE05_READER_PREVIOUS, EE05_READER_NEXT, EE05_READER_GOTO };

typedef struct {
    ee05_canvas_t canvas;
    const uint8_t *(*read_page)(uint8_t page);
    uint8_t page_count, current_page, action, requested_page;
    uint8_t result;
} ee05_reader_frame_t;

#endif
