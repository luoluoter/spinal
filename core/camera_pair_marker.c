#include "camera_pair_marker.h"

#include <limits.h>

static const uint8_t marker[9] = BODY_CAMERA_MARKER_CELLS;

typedef struct {
    int x, y, cell, cosine, sine;
} marker_pose_t;

static int sample(const uint8_t *gray, int width, const marker_pose_t *pose, int i) {
    int col = i % 3 - 1, row = i / 3 - 1;
    int sx = pose->x + pose->cell * (col * pose->cosine - row * pose->sine) / 256;
    int sy = pose->y + pose->cell * (col * pose->sine + row * pose->cosine) / 256;
    int d = pose->cell / 7;
    int center = sy * width + sx;
    return (gray[center] + gray[center - d] + gray[center + d] +
            gray[center - d * width] + gray[center + d * width]) / 5;
}

static bool matches(const uint8_t *gray, int width, int x, int y, int cell,
                    int cosine, int sine) {
    marker_pose_t pose = {x, y, cell, cosine, sine};
    int values[9];
    int minimum = 255, maximum = 0;
    for (int i = 0; i < 9; ++i) {
        values[i] = sample(gray, width, &pose, i);
        if (values[i] < minimum)
            minimum = values[i];
        if (values[i] > maximum)
            maximum = values[i];
    }
    if (maximum - minimum < 40)
        return false;
    uint8_t border[12];
    unsigned border_count = 0;
    for (int side = 0; side < 4; ++side) {
        for (int along = -1; along <= 1; ++along) {
            int u = side < 2 ? (side ? 7 : -7) : along * 4;
            int v = side < 2 ? along * 4 : (side == 2 ? 7 : -7);
            int sx = x + cell * (u * cosine - v * sine) / 1024;
            int sy = y + cell * (u * sine + v * cosine) / 1024;
            border[border_count++] = gray[sy * width + sx];
        }
    }
    for (int rotation = 0; rotation < 4; ++rotation) {
        int low[] = {INT_MAX, INT_MAX, INT_MAX}, high[] = {0, 0, 0};
        for (int i = 0; i < 9; ++i) {
            int row = i / 3, col = i % 3;
            for (int turn = 0; turn < rotation; ++turn) {
                int next = col;
                col = 2 - row;
                row = next;
            }
            int level = marker[row * 3 + col];
            if (values[i] < low[level])
                low[level] = values[i];
            if (values[i] > high[level])
                high[level] = values[i];
        }
        if (low[1] >= high[0] + 20 && low[2] >= high[1] + 20 &&
            high[0] - low[0] <= 24 && high[1] - low[1] <= 24 && high[2] - low[2] <= 24) {
            /* Glare from the neighboring QR can spill across one edge. */
            unsigned dark_border = 0;
            for (unsigned i = 0; i < border_count; ++i)
                dark_border += border[i] <= high[0] + 25;
            if (dark_border >= 7)
                return true;
        }
    }
    return false;
}

bool body_camera_marker_find(const uint8_t *gray, int width, int height) {
    static const int angles[][2] = {{256, 0}, {244, 79}, {244, -79},
                                      {207, 150}, {207, -150}, {181, 181}};
    if (!gray || width <= 0 || height <= 0)
        return false;
    int shorter = width < height ? width : height;
    for (int cell = 9; cell * 4 <= shorter; cell += 1 + cell / 12) {
        int margin = (9 * cell + 3) / 4, step = cell / 5;
        for (int y = margin; y < height - margin; y += step)
            for (int x = margin; x < width - margin; x += step)
                for (unsigned angle = 0; angle < sizeof angles / sizeof angles[0]; ++angle) {
                    if (matches(gray, width, x, y, cell, angles[angle][0], angles[angle][1]))
                        return true;
                }
    }
    return false;
}
