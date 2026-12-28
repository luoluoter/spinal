#ifndef BODY_CAMERA_PAIR_MARKER_H
#define BODY_CAMERA_PAIR_MARKER_H

#include <stdbool.h>
#include <stdint.h>

/* An asymmetric marker with three luminance levels, 0 through 2.
 * This identifies the pairing screen and carries no credentials. */
#define BODY_CAMERA_MARKER_CELLS {2, 2, 1, 2, 0, 0, 1, 0, 2}

bool body_camera_marker_find(const uint8_t *gray, int width, int height);

#endif
