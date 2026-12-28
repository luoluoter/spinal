#include "ee05_reader_abi.h"

int main(int operation, char **args) {
    if (operation == EE05_DESCRIBE) {
        *(uint32_t *)args[0] = EE05_READER_ABI;
        return 0;
    }
    if (operation == EE05_STOP)
        return 0;
    if (operation != EE05_START && operation != EE05_TICK)
        return -1;

    ee05_reader_frame_t *frame = (ee05_reader_frame_t *)args[0];
    frame->result = EE05_FRAME_INVALID;
    if (!frame->canvas.pixels || !frame->read_page || frame->canvas.width != EE05_READER_WIDTH ||
        frame->canvas.height != EE05_READER_HEIGHT || !frame->page_count ||
        frame->page_count > EE05_READER_MAX_PAGES || frame->action > EE05_READER_GOTO)
        return 0;

    uint8_t page = frame->current_page;
    if (!page || page > frame->page_count)
        page = 1;
    if (frame->action == EE05_READER_PREVIOUS && page > 1)
        page--;
    else if (frame->action == EE05_READER_NEXT && page < frame->page_count)
        page++;
    else if (frame->action == EE05_READER_GOTO)
        page = frame->requested_page;
    if (!page || page > frame->page_count)
        return 0;
    if (operation == EE05_TICK && page == frame->current_page && frame->action != EE05_READER_GOTO) {
        frame->result = EE05_FRAME_UNCHANGED;
        return 0;
    }

    const uint8_t *bitmap = frame->read_page(page);
    if (!bitmap)
        return 0;
    uint16_t *pixel = frame->canvas.pixels;
    for (unsigned i = 0; i < EE05_READER_PAGE_BYTES; i++)
        for (unsigned bit = 0x80; bit; bit >>= 1)
            *pixel++ = bitmap[i] & bit ? 0xffff : 0;
    frame->current_page = page;
    frame->result = EE05_FRAME_DRAWN;
    return 0;
}
