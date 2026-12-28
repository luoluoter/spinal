#include "../pointer.h"

#ifdef POINTER_GAME_ELF
static const int default_mode = POINTER_GAME;
#else
static const int default_mode = POINTER_TOUCHPAD;
#endif

static int mode, touching, mode_touch, paused, last_x, last_y;
static int touch_button;
static int ready, bias[3], gravity[3];
static int sliding, speed;
static int remainder_x, remainder_y;
static int raised, pose_samples, missing_samples;
static int touchscreen_enabled;

static void reset_motion(void) {
    ready = paused = 0;
    for (int i = 0; i < 3; i++)
        bias[i] = gravity[i] = 0;
    remainder_x = remainder_y = 0;
}

static int magnitude(int value) {
    return value < 0 ? -value : value;
}

static void update_game_pose(const pointer_sample_t *sample) {
    if (sample->settings) {
        raised = pose_samples = missing_samples = 0;
        return;
    }
    if (!sample->gyro_valid) {
        /* The host skips IMU reads on touch edges. Allow those gaps. */
        if (++missing_samples >= 4) {
            raised = pose_samples = 0;
            missing_samples = 4;
        }
        return;
    }
    missing_samples = 0;
    int x = sample->accel[0] / 16;
    int y = sample->accel[1] / 16;
    int z = sample->accel[2] / 16;
    int norm_sq = x * x + y * y + z * z;
    /* Engage near vertical and disengage near flat, with a dead band
       between them. Ignore acceleration far from 1 g while lifting. */
    int change = raised ? 2 * z * z >= norm_sq
                        : 8 * z * z <= norm_sq;
    if (!change || norm_sq < 720 * 720 || norm_sq > 1330 * 1330) {
        pose_samples = 0;
        return;
    }
    if (++pose_samples >= (raised ? 5 : 8)) {
        raised = !raised;
        pose_samples = 0;
    }
}

static int axis(int value, int *remainder) {
    const int dead_zone = 95;
    if (magnitude(value) <= dead_zone)
        return 0;
    value += value > 0 ? -dead_zone : dead_zone;
    /* At 100 samples/s this gives about 12 pixels per degree. */
    const int units_per_pixel = 950 * POINTER_SPEED_DEFAULT;
    *remainder += value * speed;
    int pixels = *remainder / units_per_pixel;
    *remainder %= units_per_pixel;
    return pixels;
}

static void air_motion(pointer_sample_t *sample) {
    const int still = magnitude(sample->gyro[0]) + magnitude(sample->gyro[1]) +
                      magnitude(sample->gyro[2]) < 260;
    int rate[3];
    for (int i = 0; i < 3; i++) {
        int accel = sample->accel[i] / 16;
        gravity[i] = ready ? (gravity[i] * 7 + accel) / 8 : accel;
        if (still)
            bias[i] += (sample->gyro[i] * 64 - bias[i]) / 32;
        rate[i] = sample->gyro[i] - bias[i] / 64;
    }
    ready = 1;
    if (paused || still)
        return;

    /* Yaw is rotation about gravity. Pitch is rotation about the horizontal
       axis in the screen plane. When lying flat use the screen's X axis. */
    int plane = magnitude(gravity[0]) + magnitude(gravity[1]);
    int norm = plane + magnitude(gravity[2]);
    int yaw = norm > 200 ? (rate[0] * gravity[0] + rate[1] * gravity[1] +
                           rate[2] * gravity[2]) / norm : rate[2];
    int pitch = plane > 320 ? (rate[0] * gravity[1] - rate[1] * gravity[0]) / plane : rate[0];
    sample->dx = axis(-yaw, &remainder_x);
    sample->dy = axis(default_mode == POINTER_GAME ? -pitch : pitch, &remainder_y);
}

int main(int argc, char **argv) {
    if (argc == POINTER_RESET) {
        mode = default_mode;
        touchscreen_enabled = 0;
        touching = mode_touch = sliding = touch_button = 0;
        speed = POINTER_SPEED_DEFAULT;
        raised = pose_samples = missing_samples = 0;
        reset_motion();
        return 0;
    }
    pointer_sample_t *sample = (pointer_sample_t *)argv[0];
    if (argc == POINTER_DESCRIBE) {
        sample->mode = default_mode;
        sample->ready = default_mode == POINTER_TOUCHPAD;
        return 0;
    }
    if (argc == POINTER_ENABLE_TOUCHSCREEN) {
        touchscreen_enabled = sample->ready;
        return 0;
    }
    sample->dx = sample->dy = 0;
    if (default_mode == POINTER_GAME)
        update_game_pose(sample);
    if (sample->phase == 0) {
        touching = 1;
        mode_touch = default_mode != POINTER_GAME && sample->y < POINTER_TITLE_HEIGHT;
        if (mode_touch) {
            if (mode == POINTER_TOUCHPAD)
                mode = (!touchscreen_enabled || sample->gyro_valid) ? POINTER_AIR :
                       touchscreen_enabled ? POINTER_TOUCHSCREEN : POINTER_TOUCHPAD;
            else if (mode == POINTER_AIR && touchscreen_enabled)
                mode = POINTER_TOUCHSCREEN;
            else
                mode = POINTER_TOUCHPAD;
            reset_motion();
        }
        sliding = ((mode == POINTER_AIR && ready) || sample->settings) &&
                  sample->y >= POINTER_SLIDER_TOP && sample->y < POINTER_PAUSE_TOP;
        touch_button = default_mode == POINTER_GAME && raised && !sample->settings;
        paused = mode_touch || sliding || (mode == POINTER_AIR && sample->y >= POINTER_PAUSE_TOP);
    } else if (sample->phase == 2) {
        touching = mode_touch = paused = sliding = touch_button = 0;
    }
    if (sliding && (sample->phase == 0 || sample->phase == 1)) {
        int x = sample->x;
        if (x < POINTER_SLIDER_LEFT)
            x = POINTER_SLIDER_LEFT;
        if (x > POINTER_SLIDER_RIGHT)
            x = POINTER_SLIDER_RIGHT;
        const int span = POINTER_SLIDER_RIGHT - POINTER_SLIDER_LEFT;
        speed = POINTER_SPEED_MIN +
                ((x - POINTER_SLIDER_LEFT) * ((POINTER_SPEED_MAX - POINTER_SPEED_MIN) / 5) + span / 2)
                    / span * 5;
        remainder_x = remainder_y = 0;
    }
    if (mode == POINTER_TOUCHPAD && touching && !mode_touch && sample->phase == 1) {
        sample->dx = (sample->x - last_x) * 2;
        sample->dy = (sample->y - last_y) * 2;
    }
    if (sample->phase >= 0) {
        last_x = sample->x;
        last_y = sample->y;
    }

    if ((mode == POINTER_AIR || mode == POINTER_GAME) && !sample->settings && sample->gyro_valid)
        air_motion(sample);
    if (default_mode == POINTER_GAME && !raised) {
        sample->dx = sample->dy = 0;
        remainder_x = remainder_y = 0;
        touch_button = 0;
    }
    sample->air = mode == POINTER_AIR || mode == POINTER_GAME;
    sample->ready = !sample->air || ready;
    sample->speed = speed;
    sample->mode = mode;
    sample->touch_button = touch_button;
    return 0;
}
