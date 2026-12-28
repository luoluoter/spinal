#include "pointer_app.h"

#include "esp_elf.h"
#include "esp_log.h"
#include "esp_timer.h"
#include <stdlib.h>
#include "board.h"
#include "button_route.h"
#include "panel.h"
#include "pointer.h"
#include "pointer_ble.h"
#include "sensors.h"
#include "touch.h"
#include "ui.h"

#include "pointer_slot.h"

static esp_elf_t module;
static bool air, calibrated, connected, buttons_armed, block_touch, touch_down;
static uint8_t last_buttons;
static bool touch_sent, touch_contact;
static uint16_t touch_x, touch_y;
static int touch_marker_x, touch_marker_y;
static bool touch_marker_dirty, touch_screen_ready;
static int mode;
static bool sent_touch_button, settings;
static uint8_t game_keys;
static int64_t exit_key_started;
static unsigned trigger_edges;
static int last_page, speed, painted_speed;
static unsigned air_frames, motion_samples, sent_moves;

static void run(int command, pointer_sample_t *sample) {
    char *args[] = {(char *)sample, NULL};
    esp_elf_request(&module, 0, command, args);
}

static enum pointer_start_stage start_stage;
static int start_code;

enum pointer_start_stage pointer_app_start_diagnostic(int *code) {
    *code = start_code;
    return start_stage;
}

static bool start(body_fb_t *fb, bool game) {
    (void)fb;
    uint8_t *image;
    size_t size;
    uint8_t app = game ? POINTER_GAME_APP : POINTER_APP;
    start_code = 0;
    start_stage = POINTER_START_SLOT_READ;
    if (!pointer_slot_read(app, &image, &size))
        return false;
    start_stage = POINTER_START_ELF_INIT;
    start_code = esp_elf_init(&module);
    if (start_code) {
        free(image);
        return false;
    }
    start_stage = POINTER_START_RELOCATE;
    start_code = esp_elf_relocate(&module, image, size);
    free(image);
    if (!start_code) {
        start_stage = POINTER_START_RESET;
        start_code = esp_elf_request(&module, 0, POINTER_RESET, NULL);
    }
    if (start_code) {
        esp_elf_deinit(&module);
        return false;
    }
    start_stage = POINTER_START_BLE;
    if (!pointer_ble_start()) {
        esp_elf_deinit(&module);
        return false;
    }
    if (!game) {
        pointer_sample_t capability = {0};
        run(POINTER_DESCRIBE, &capability);
        if (capability.ready)
            run(POINTER_ENABLE_TOUCHSCREEN, &capability);
    }
    start_stage = POINTER_START_READY;
    last_page = -1;
    speed = painted_speed = POINTER_SPEED_DEFAULT;
    air_frames = motion_samples = sent_moves = 0;
    last_buttons = 0;
    mode = game ? POINTER_GAME : POINTER_TOUCHPAD;
    settings = sent_touch_button = false;
    game_keys = 0;
    exit_key_started = 0;
    trigger_edges = 0;
    air = game;
    calibrated = connected = buttons_armed = false;
    block_touch = true;
    touch_down = touch_sent = touch_contact = false;
    touch_marker_x = touch_marker_y = -1;
    touch_marker_dirty = touch_screen_ready = false;
    return true;
}

bool pointer_app_start(body_fb_t *fb) { return start(fb, false); }
bool pointer_app_start_game(body_fb_t *fb) { return start(fb, true); }

void pointer_app_stop(void) {
    if (touch_sent)
        pointer_ble_send_touch(false, touch_x, touch_y);
    pointer_ble_stop();
    esp_elf_deinit(&module);
}

static int clip_delta(int delta) {
    if (delta > 127)
        return 127;
    if (delta < -127)
        return -127;
    return delta;
}

bool pointer_app_sample(uint8_t buttons, bool paused) {
    pointer_sample_t sample = {.phase = -1};
    int x, y, phase;
    int64_t poll_start = esp_timer_get_time();
    int64_t detected = 0;
    if (touch_poll(&x, &y, &phase)) {
        detected = esp_timer_get_time();
        touch_down = phase != 2;
        if (!block_touch || phase == 0 || phase == 2) {
            block_touch = false;
            sample.x = x;
            sample.y = y;
            sample.phase = phase;
        }
    }
    if (mode != POINTER_GAME && !paused && sample.phase == 0 && sample.y < POINTER_TITLE_HEIGHT && sample.x >= 246)
        return true;

    static bool leader;
    static uint8_t zone;
    if (mode != POINTER_GAME && pointer_ble_leader_active()) {
        if (!leader) {
            leader = true;
            pointer_ble_send(0, 0, 0);
            if (touch_sent)
                pointer_ble_send_touch(false, 0, 0);
            touch_sent = false;
            last_buttons = 0;
            zone = 0;
        }
        if (paused || !touch_down)
            zone = 0;
        else if (sample.phase == 0 && sample.y >= POINTER_TITLE_HEIGHT)
            zone = sample.x < LOGICAL_W / 2 ? 1 : 2;
        pointer_ble_leader_sample(paused ? 0 : buttons, zone);
        return false;
    }
    if (leader) {
        leader = false;
        block_touch = touch_down;
        buttons_armed = false;
        connected = false;
    }
    if (mode == POINTER_GAME) {
        if (paused) {
            game_keys = 0;
            exit_key_started = 0;
        } else {
            uint8_t pressed = buttons & ~game_keys;
            uint8_t released = game_keys & ~buttons;
            game_keys = buttons;
            if (pressed & LCD_BUTTON_USR1)
                exit_key_started = poll_start;
            if (released & LCD_BUTTON_USR1) {
                bool exit_held = exit_key_started && poll_start - exit_key_started >= 1000000;
                exit_key_started = 0;
                if (exit_held)
                    return true;
            }
            if (released & LCD_BUTTON_USR2) {
                settings = !settings;
                block_touch = touch_down;
                sample.phase = 2;
            }
        }
        buttons = 0;
        sample.settings = settings;
    }
    bool mouse_ready = pointer_ble_ready();
    bool screen_ready = pointer_ble_touch_ready();
    bool ready = mouse_ready || screen_ready;
    if (paused || ((!ready || !connected) && !settings)) {
        if (last_buttons && ready && pointer_ble_send(0, 0, 0))
            last_buttons = 0;
        if (!ready) {
            last_buttons = 0;
            sent_touch_button = false;
        }
        buttons_armed = false;
        buttons = 0;
        block_touch = touch_down;
        sample.phase = 2;
    } else {
        if (!buttons)
            buttons_armed = true;
        if (!buttons_armed)
            buttons = 0;
        bool game_edge = mode == POINTER_GAME && (sample.phase == 0 || sample.phase == 2);
        if (air && !settings && !block_touch && !game_edge)
            sample.gyro_valid = sensors_read_motion(sample.gyro, sample.accel);
    }
    connected = ready;
    if (mode != POINTER_GAME && sample.phase == 0 && sample.y < POINTER_TITLE_HEIGHT)
        sample.gyro_valid = sensors_imu_ok();
    run(POINTER_STEP, &sample);
    if (mode != sample.mode) {
        air_frames = motion_samples = sent_moves = 0;
        static const char *const names[] = {"touchpad", "air", "game", "touchscreen"};
        ESP_LOGI("lcd_pointer", "mode=%s", names[sample.mode]);
    }
    mode = sample.mode;
    air = sample.air;
    if (sample.touch_button)
        buttons |= 1;
    calibrated = sample.ready;
    speed = sample.speed;
    if (air && ready) {
        if (sample.gyro_valid)
            motion_samples++;
        if (++air_frames == 100)
            ESP_LOGI("lcd_pointer", "air first second: IMU=%u HID=%u", motion_samples, sent_moves);
    }

    if (mode == POINTER_TOUCHSCREEN || touch_sent) {
        if (last_buttons && mouse_ready && pointer_ble_send(0, 0, 0))
            last_buttons = 0;
        if (!screen_ready)
            touch_sent = false;
        if (paused || !screen_ready || mode != POINTER_TOUCHSCREEN || sample.phase == 2)
            touch_contact = false;
        else if (sample.phase == 0)
            touch_contact = sample.y >= POINTER_TITLE_HEIGHT;
        if (touch_contact && (sample.phase == 0 || sample.phase == 1)) {
            const int x = sample.x < LOGICAL_W ? sample.x : LOGICAL_W - 1;
            const int top = POINTER_TITLE_HEIGHT;
            const int y = sample.y < top ? top : sample.y < LOGICAL_H ? sample.y : LOGICAL_H - 1;
            /* With the LCD turned left, logical Y increases to the right. */
            touch_x = (y - top) * 32767 / (LOGICAL_H - 1 - top);
            touch_y = (LOGICAL_W - 1 - x) * 32767 / (LOGICAL_W - 1);
        }
        if (screen_ready && (touch_contact != touch_sent ||
                            (touch_contact && sample.phase == 1)) &&
            pointer_ble_send_touch(touch_contact, touch_x, touch_y)) {
            if (touch_contact && !touch_sent) {
                const int top = POINTER_TITLE_HEIGHT;
                touch_marker_x = LOGICAL_W - 1 - (touch_y * (LOGICAL_W - 1) + 16383) / 32767;
                touch_marker_y = top + (touch_x * (LOGICAL_H - 1 - top) + 16383) / 32767;
                touch_marker_dirty = true;
            }
            touch_sent = touch_contact;
        }
        return false;
    }

    if (!paused && mouse_ready && (buttons != last_buttons || sample.dx || sample.dy) &&
        pointer_ble_send(buttons, clip_delta(sample.dx), clip_delta(sample.dy))) {
        last_buttons = buttons;
        if (sent_touch_button != !!sample.touch_button && detected && trigger_edges < 40) {
            int64_t sent = esp_timer_get_time();
            ESP_LOGI("lcd_pointer", "touch_trigger %s poll_us=%lld detect_to_enqueue_us=%lld",
                     sample.touch_button ? "down" : "up", (long long)(detected - poll_start),
                     (long long)(sent - detected));
            trigger_edges++;
        }
        sent_touch_button = sample.touch_button;
        if (air && (sample.dx || sample.dy))
            sent_moves++;
    }
    return false;
}

void pointer_app_tick(body_fb_t *fb) {
    pointer_ble_poll();
    if (mode != POINTER_GAME && pointer_ble_leader_active()) {
        if (last_page != 8)
            ui_pointer_show(fb, "TCP LEADER", "HOLD: XY  /  Z", 0);
        last_page = 8;
        return;
    }
    int page = mode == POINTER_GAME ? settings ? 5 : connected ? 4 : 6
                                    : connected ? mode == POINTER_TOUCHSCREEN ? 7 : !air ? 1 : calibrated ? 3 : 2 : 0;
    if (page == 7) {
        const bool ready = pointer_ble_touch_ready();
        if (page != last_page || touch_marker_dirty || ready != touch_screen_ready) {
            last_page = page;
            touch_marker_dirty = false;
            touch_screen_ready = ready;
            ui_pointer_touchscreen(fb, ready, touch_marker_x, touch_marker_y);
        }
        return;
    }
    if (page == last_page) {
        if ((page == 3 || page == 5) && painted_speed != speed) {
            ui_pointer_speed(fb, speed);
            painted_speed = speed;
        }
        return;
    }
    last_page = page;
    painted_speed = speed;
    static const char *const titles[] = {
        "BLUETOOTH MOUSE", "TOUCHPAD", "AIR MOUSE", "AIR MOUSE",
        "TOUCH TRIGGER", "SENSITIVITY", "TOUCH TRIGGER",
    };
    const char *hint = !sensors_imu_ok() ? "IMU UNAVAILABLE" : "TAP TOP TO SWITCH";
    const char *lines[] = {
        "PAIR LCD147 MOUSE", hint, "WAITING FOR IMU", "HOLD HERE TO PAUSE",
        "TOUCH ANYWHERE", "", "PAIR LCD147 MOUSE",
    };
    ui_pointer_show(fb, titles[page], lines[page], page == 3 || page == 5 ? speed : 0);
}
