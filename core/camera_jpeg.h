#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Read the dimensions in a baseline JPEG before handing it to a decoder. */
static inline bool body_camera_jpeg_size(const uint8_t *data, size_t size,
                                         unsigned *width, unsigned *height) {
    if (!data || size < 4 || data[0] != 0xff || data[1] != 0xd8 ||
        data[size - 2] != 0xff || data[size - 1] != 0xd9)
        return false;
    for (size_t offset = 2; size - offset >= 4;) {
        const uint8_t *segment = data + offset;
        if (segment[0] != 0xff || segment[1] == 0xda || segment[1] == 0xd9)
            return false;
        size_t length = (size_t)segment[2] << 8 | segment[3];
        if (length < 2 || length > size - offset - 2)
            return false;
        if (segment[1] == 0xc0) {
            if (length < 8)
                return false;
            *height = (unsigned)segment[5] << 8 | segment[6];
            *width = (unsigned)segment[7] << 8 | segment[8];
            return *width != 0 && *height != 0;
        }
        offset += 2 + length;
    }
    return false;
}
