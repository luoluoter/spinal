/* ui.c — 设备自述 UI(细节封装,主干见 main.c)。*/

#include "ui.h"
#include "pointer.h"
#include "pointer_ble.h"

#include "board.h"
#include "board_app.h"
#include <string.h>  /* strcmp */
#include "fb.h"
#include "panel.h"

extern body_fb_t *device_fb(void);

void show_glass_error(void) {
    body_fb_t *fb = device_fb();
    body_fb_fill(fb, 0, 0, LOGICAL_W, LOGICAL_H, body_rgb565(52, 14, 14));
    int cx = LOGICAL_W / 2, cy = LOGICAL_H / 2 - 6, r = 46;
    for (int dy = -r; dy <= r; dy++)
        for (int dx = -r; dx <= r; dx++)
            if (dx * dx + dy * dy <= r * r)
                body_fb_fill(fb, cx + dx, cy + dy, 1, 1, body_rgb565(235, 230, 220));
    for (int s = 0; s < 4; s++) { /* X X 眼 */
        body_fb_fill(fb, cx - 22 + s, cy - 18 + s, 1, 1, body_rgb565(40, 30, 30));
        body_fb_fill(fb, cx - 22 + s, cy - 18 - s + 3, 1, 1, body_rgb565(40, 30, 30));
        body_fb_fill(fb, cx + 14 + s, cy - 18 + s, 1, 1, body_rgb565(40, 30, 30));
        body_fb_fill(fb, cx + 14 + s, cy - 18 - s + 3, 1, 1, body_rgb565(40, 30, 30));
    }
    for (int dx = -20; dx <= 20; dx++) { /* 嘴(下弯弧) */
        int dy = (int)(0.06 * dx * dx) + 14;
        body_fb_fill(fb, cx + dx, cy + dy, 1, 1, body_rgb565(120, 40, 40));
    }
    panel_flush_rect(fb, 0, 0, LOGICAL_W, LOGICAL_H);
}

void diag_dot(uint16_t color) {
    body_fb_t *fb = device_fb();
    body_fb_fill(fb, 300, 8, 12, 12, color);
    panel_flush_rect(fb, 300, 8, 12, 12);
}

/* ---- 空闲状态页:无 app 连接时,玻璃自己说明自己(2026-11-25)----
 * 数据全部来自固件已有事实:神经(main)、IP(link_wifi)、电池/IMU/麦克风(sensors)。
 * 有会话时立即让屏(g_session_live),绝不和 app 抢画布。*/

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

extern bool device_host_has_canvas(void);
extern const char *g_nerve;
extern const char *wifi_ip_str(void);
extern bool sensors_imu_ok(void);
extern bool sensors_mic_ok(void);
extern uint32_t sensors_battery_reading(void);

/* 3x5 字模(每行 3bit,自上而下);够状态页用 */
static const uint8_t F35[128][5] = {
    ['A'] = {2, 5, 7, 5, 5}, ['B'] = {6, 5, 6, 5, 6}, ['C'] = {3, 4, 4, 4, 3},
    ['D'] = {6, 5, 5, 5, 6}, ['E'] = {7, 4, 6, 4, 7}, ['F'] = {7, 4, 6, 4, 4},
    ['G'] = {3, 4, 5, 5, 3}, ['H'] = {5, 5, 7, 5, 5}, ['I'] = {7, 2, 2, 2, 7},
    ['J'] = {1, 1, 1, 5, 2}, ['K'] = {5, 5, 6, 5, 5}, ['L'] = {4, 4, 4, 4, 7},
    ['M'] = {5, 7, 7, 5, 5}, ['N'] = {6, 5, 5, 5, 5}, ['O'] = {2, 5, 5, 5, 2},
    ['P'] = {6, 5, 6, 4, 4}, ['Q'] = {7, 5, 5, 7, 1}, ['R'] = {6, 5, 6, 5, 5},
    ['S'] = {3, 4, 2, 1, 6},
    ['T'] = {7, 2, 2, 2, 2}, ['U'] = {5, 5, 5, 5, 2}, ['V'] = {5, 5, 2, 2, 2},
    ['W'] = {5, 5, 7, 7, 5}, ['X'] = {5, 5, 2, 5, 5}, ['Y'] = {5, 5, 2, 2, 2},
    ['Z'] = {7, 1, 2, 4, 7}, ['0'] = {7, 5, 5, 5, 7}, ['1'] = {2, 6, 2, 2, 7},
    ['2'] = {7, 1, 7, 4, 7}, ['3'] = {7, 1, 7, 1, 7}, ['4'] = {5, 5, 7, 1, 1},
    ['5'] = {7, 4, 7, 1, 7}, ['6'] = {7, 4, 7, 5, 7}, ['7'] = {7, 1, 2, 2, 2},
    ['8'] = {7, 5, 7, 5, 7}, ['9'] = {7, 5, 7, 1, 7},
    [':'] = {0, 2, 0, 2, 0}, ['.'] = {0, 0, 0, 0, 2}, ['-'] = {0, 0, 7, 0, 0},
    ['%'] = {5, 1, 2, 4, 5}, ['?'] = {6, 1, 2, 0, 2},
    ['<'] = {1, 2, 4, 2, 1}, ['>'] = {4, 2, 1, 2, 4},
    ['/'] = {1, 1, 2, 4, 4}, [' '] = {0, 0, 0, 0, 0},
};

static void st_text(body_fb_t *fb, int x, int y, const char *s, uint16_t color, int scale) {
    int cx = x;
    for (const char *p = s; *p; p++) {
        const uint8_t *g = F35[(unsigned char)*p];
        for (int ry = 0; ry < 5; ry++)
            for (int rx = 0; rx < 3; rx++)
                if (g[ry] & (1 << (2 - rx)))
                    body_fb_fill(fb, cx + rx * scale, y + ry * scale, scale, scale, color);
        cx += 4 * scale;
    }
}

void ui_recovery_show(body_fb_t *fb, const char *title, const char *line) {
    if (!fb)
        return;
    body_fb_fill(fb, 0, 0, LOGICAL_W, LOGICAL_H, body_rgb565(10, 22, 33));
    st_text(fb, 16, 32, title, body_rgb565(116, 227, 209), 3);
    st_text(fb, 16, 84, line, body_rgb565(238, 244, 250), 3);
    panel_flush_overlay(fb);
}

/* In landscape with the keys on the right, USR2 is above USR1. */
enum { UPPER_KEY_Y = 36, LOWER_KEY_Y = 126, KEY_HINT_EDGE = 308 };

static void system_text(body_fb_t *fb, int x, int y, const char *label, uint16_t color);
static void system_key_hint(body_fb_t *fb, int y, const char *label, uint16_t color);
static void system_dual_key_hint(body_fb_t *fb, int y, const char *short_label,
                                 const char *long_label, bool pressed, bool held);

static void key_hint(body_fb_t *fb, int y, const char *label, uint16_t color) {
    if (!label)
        return;
    st_text(fb, KEY_HINT_EDGE - 8 * ((int)strlen(label) + 1), y, label, color, 2);
    st_text(fb, KEY_HINT_EDGE, y, ">", color, 2);
}

void ui_key_prompt(body_fb_t *fb, const char *title, const char *upper, const char *lower) {
    uint16_t accent = body_rgb565(116, 227, 209);
    uint16_t muted = body_rgb565(188, 205, 215);
    body_fb_fill(fb, 0, 0, LOGICAL_W, LOGICAL_H, body_rgb565(10, 22, 33));
    st_text(fb, 16, 76, title, accent, 3);
    key_hint(fb, UPPER_KEY_Y, upper, accent);
    key_hint(fb, LOWER_KEY_Y, lower, muted);
    panel_flush_overlay(fb);
}

static void draw_pointer_speed(body_fb_t *fb, int speed) {
    uint16_t surface = body_rgb565(20, 45, 60);
    uint16_t accent = body_rgb565(116, 227, 209);
    int knob = POINTER_SLIDER_LEFT + (speed - POINTER_SPEED_MIN) *
               (POINTER_SLIDER_RIGHT - POINTER_SLIDER_LEFT) /
               (POINTER_SPEED_MAX - POINTER_SPEED_MIN);
    body_fb_fill(fb, 0, POINTER_SLIDER_TOP, LOGICAL_W, POINTER_PAUSE_TOP - POINTER_SLIDER_TOP,
                 body_rgb565(10, 22, 33));
    char value[8];
    snprintf(value, sizeof value, "%d%%", speed);
    st_text(fb, 16, 108, "SPEED", accent, 2);
    st_text(fb, 16, 123, value, body_rgb565(238, 244, 250), 2);
    body_fb_fill(fb, POINTER_SLIDER_LEFT, 118, POINTER_SLIDER_RIGHT - POINTER_SLIDER_LEFT, 5, surface);
    body_fb_fill(fb, POINTER_SLIDER_LEFT, 118, knob - POINTER_SLIDER_LEFT, 5, accent);
    body_fb_fill(fb, knob - 5, 112, 11, 17, accent);
}

void ui_pointer_speed(body_fb_t *fb, int speed) {
    draw_pointer_speed(fb, speed);
    panel_flush_rect(fb, 0, POINTER_SLIDER_TOP, LOGICAL_W, POINTER_PAUSE_TOP - POINTER_SLIDER_TOP);
}

void ui_pointer_touchscreen(body_fb_t *fb, bool ready, int target_x, int target_y) {
    const int top = POINTER_TITLE_HEIGHT;
    const int height = LOGICAL_H - top;
    const uint16_t background = body_rgb565(10, 22, 33);
    const uint16_t header = body_rgb565(20, 45, 60);
    const uint16_t guide = body_rgb565(48, 80, 97);
    const uint16_t accent = body_rgb565(116, 227, 209);
    body_fb_fill(fb, 0, 0, LOGICAL_W, LOGICAL_H, background);
    body_fb_fill(fb, 0, 0, LOGICAL_W, top, header);
    st_text(fb, 12, 7, "TOUCHSCREEN", accent, 2);
    st_text(fb, 255, 7, "EXIT", accent, 2);
    st_text(fb, 12, 25, ready ? "ROTATE LEFT 90  /  TAP TITLE TO SWITCH" : "HOST TOUCH INPUT NOT READY", accent, 1);
    for (int i = 0; i <= 3; ++i) {
        const int x = i * (LOGICAL_W - 1) / 3;
        const int y = top + i * (height - 1) / 3;
        body_fb_fill(fb, x, top, 1, height, guide);
        body_fb_fill(fb, 0, y, LOGICAL_W, 1, guide);
    }
    st_text(fb, 8, top + 8, "PHONE BOTTOM", accent, 1);
    st_text(fb, 245, top + 8, "PHONE TOP", accent, 1);
    st_text(fb, 121, top + height - 15, "SWIPE UP >", accent, 1);
    if (target_x >= 0) {
        const uint16_t dot = body_rgb565(255, 198, 100);
        const int left = target_x < 6 ? 0 : target_x - 6;
        const int right = target_x + 7 < LOGICAL_W ? target_x + 7 : LOGICAL_W;
        const int above = target_y - 6 < top ? top : target_y - 6;
        const int below = target_y + 7 < LOGICAL_H ? target_y + 7 : LOGICAL_H;
        body_fb_fill(fb, left, target_y, right - left, 1, dot);
        body_fb_fill(fb, target_x, above, 1, below - above, dot);
    }
    panel_flush_rect(fb, 0, 0, LOGICAL_W, LOGICAL_H);
}

void ui_pointer_show(body_fb_t *fb, const char *title, const char *line, int air_speed) {
    if (strcmp(title, "TCP LEADER") == 0) {
        // ArUco DICT_4X4_50 id 8. Center the 120 px square on the panel.
        static const char cells[6][7] = {"000000","011110","011100","011010","010100","000000"};
        uint16_t paper = body_rgb565(195, 195, 195);
        body_fb_fill(fb, 0, 0, LOGICAL_W, LOGICAL_H, paper);
        for (int row = 0; row < 6; ++row)
            for (int col = 0; col < 6; ++col)
                if (cells[row][col] == '0')
                    body_fb_fill(fb, 100 + col * 20, 26 + row * 20, 20, 20, 0);
        panel_flush_rect(fb, 0, 0, LOGICAL_W, LOGICAL_H);
        return;
    }
    uint16_t accent = body_rgb565(116, 227, 209);
    body_fb_fill(fb, 0, 0, LOGICAL_W, LOGICAL_H, body_rgb565(10, 22, 33));
    body_fb_fill(fb, 0, 0, LOGICAL_W, 38, body_rgb565(20, 45, 60));
    st_text(fb, 16, 9, title, accent, 2);
    bool trigger = strcmp(title, "TOUCH TRIGGER") == 0;
    bool settings = strcmp(title, "SENSITIVITY") == 0;
    if (!trigger && !settings)
        st_text(fb, 255, 9, "EXIT", accent, 2);
    uint16_t ink = body_rgb565(238, 244, 250);
    if (trigger || settings) {
        if (line[0])
            st_text(fb, 16, 56, line, ink, 2);
        if (settings)
            draw_pointer_speed(fb, air_speed);
        key_hint(fb, UPPER_KEY_Y, settings ? "RESUME" : "SPEED", accent);
        key_hint(fb, LOWER_KEY_Y, "HOLD EXIT", accent);
    } else if (air_speed) {
        uint16_t surface = body_rgb565(20, 45, 60);
        /* Front view of the device in landscape. The arrows show the wrist motion. */
        body_fb_fill(fb, 25, 50, 88, 44, accent);
        body_fb_fill(fb, 27, 52, 84, 40, surface);
        body_fb_fill(fb, 32, 57, 74, 30, body_rgb565(10, 22, 33));
        body_fb_fill(fb, 45, 71, 48, 2, ink);
        body_fb_fill(fb, 68, 61, 2, 22, ink);
        st_text(fb, 35, 69, "<", ink, 1);
        st_text(fb, 98, 69, ">", ink, 1);
        st_text(fb, 129, 46, "SCREEN TOWARD YOU", ink, 2);
        st_text(fb, 129, 63, "HOLD IT SIDEWAYS", ink, 2);
        st_text(fb, 129, 82, "TURN L/R  TILT U/D", accent, 2);
        draw_pointer_speed(fb, air_speed);
        body_fb_fill(fb, 0, POINTER_PAUSE_TOP, LOGICAL_W, LOGICAL_H - POINTER_PAUSE_TOP, surface);
        st_text(fb, 16, 149, line, accent, 2);
    } else {
        st_text(fb, 16, 76, line, ink, 2);
    }
    panel_flush_rect(fb, 0, 0, LOGICAL_W, LOGICAL_H);
}


#define AUTH_BANNER_HEIGHT 40
static uint16_t auth_pixels[LOGICAL_W * AUTH_BANNER_HEIGHT];
static body_fb_t auth_banner = {.w = LOGICAL_W, .h = AUTH_BANNER_HEIGHT, .px = auth_pixels};

static void ui_notice(const char *title, const char *line, bool positive, bool hold_key, bool chinese) {
    panel_show_banner(NULL);
    uint16_t accent = positive ? body_rgb565(105, 240, 152) : body_rgb565(255, 193, 108);
    body_fb_fill(&auth_banner, 0, 0, LOGICAL_W, AUTH_BANNER_HEIGHT, body_rgb565(10, 22, 33));
    body_fb_fill(&auth_banner, 0, 0, 4, AUTH_BANNER_HEIGHT, accent);
    uint16_t ink = body_rgb565(240, 244, 248);
    if (chinese) {
        system_text(&auth_banner, 13, 4, title, accent);
        system_text(&auth_banner, 13, 23, line, ink);
    } else {
        st_text(&auth_banner, 13, 5, title, accent, 3);
        st_text(&auth_banner, 13, 25, line, ink, 2);
    }
    if (hold_key)
        st_text(&auth_banner, KEY_HINT_EDGE - 8, 27, ">>", accent, 2);
    panel_show_banner(&auth_banner);
}

void ui_authorization_show(bool chinese, bool granted) {
    ui_notice(chinese ? (granted ? "已授权安装" : "主机未连接") :
                         (granted ? "INSTALL AUTHORIZED" : "NO HOST CONNECTED"),
              chinese ? (granted ? "请在主机重试安装" : "连接主机后重试") :
                         (granted ? "RETRY INSTALL ON HOST" : "CONNECT AND TRY AGAIN"),
              granted, false, chinese);
}

void ui_install_authorization_prompt(bool chinese, bool ready) {
    ui_notice(chinese ? "允许安装应用？" : "ALLOW APP INSTALL?",
              chinese ? (ready ? "松手授权" : "按住上键 0.8 秒") :
                         (ready ? "RELEASE TO ALLOW" : "HOLD TOP KEY 0.8 SEC"),
              ready, true, chinese);
}

void ui_child_lock_show(bool locked, bool has_app) {
    ui_notice(!has_app ? "START AN APP FIRST" : locked ? "CHILD LOCK ON" : "CHILD LOCK OFF",
              !has_app ? "LOCK NEEDS AN ACTIVE APP" : locked ? "CURRENT APP IS LOCKED" : "APP SWITCHING ENABLED",
              has_app && !locked, false, false);
}

void ui_transfer_show(const char *phase, unsigned bytes, unsigned total) {
    char detail[40];
    if (total)
        snprintf(detail, sizeof detail, "%u / %u BYTES", bytes, total);
    else
        snprintf(detail, sizeof detail, "%u BYTES", bytes);
    panel_show_banner(NULL);
    uint16_t fg = body_rgb565(105, 240, 152);
    body_fb_fill(&auth_banner, 0, 0, LOGICAL_W, AUTH_BANNER_HEIGHT, body_rgb565(10, 22, 33));
    system_text(&auth_banner, 10, 1, phase, fg);
    st_text(&auth_banner, 10, 17, detail, body_rgb565(240, 244, 248), 2);
    body_fb_fill(&auth_banner, 10, 33, 300, 4, body_rgb565(43, 61, 75));
    unsigned width = total && bytes <= total ? bytes * 300 / total : 0;
    if (width)
        body_fb_fill(&auth_banner, 10, 33, width, 4, fg);
    panel_show_banner(&auth_banner);
}

void ui_authorization_hide(const body_fb_t *background) {
    panel_show_banner(NULL);
    panel_flush_rect(background, 0, 0, LOGICAL_W, AUTH_BANNER_HEIGHT);
}

static void status_loop(void *arg) {
    (void)arg;
    for (;;) {
        board_app_lock();
        if (device_host_has_canvas() || board_app_owns(BOARD_APP_DISPLAY)) { /* app 在画:让屏 */
            board_app_unlock();
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }
        body_fb_t *fb = device_fb();
        body_fb_fill(fb, 0, 0, LOGICAL_W, LOGICAL_H, body_rgb565(6, 10, 14));
        st_text(fb, 10, 10, "XIAO147 - BODY RELAY", body_rgb565(0, 230, 90), 2);
        st_text(fb, 10, 24, __DATE__, body_rgb565(40, 210, 255), 1);

        char line[48];
        if (strcmp(g_nerve, "serial") == 0)
            snprintf(line, sizeof line, "NERVE: SERIAL / USB-CDC");
        else if (strcmp(g_nerve, "ap") == 0)
            snprintf(line, sizeof line, "NERVE: SOFTAP 192.168.4.1");
        else
            snprintf(line, sizeof line, "NERVE: WIFI %s", wifi_ip_str()[0] ? wifi_ip_str() : "CONNECTING");
        st_text(fb, 10, 44, line, body_rgb565(235, 240, 248), 2);

        uint32_t up_s = xTaskGetTickCount() / configTICK_RATE_HZ;
        snprintf(line, sizeof line, "UP: %02u:%02u:%02u",
                 (unsigned)(up_s / 3600), (unsigned)(up_s / 60 % 60), (unsigned)(up_s % 60));
        st_text(fb, 10, 64, line, body_rgb565(235, 240, 248), 2);

        uint32_t battery = sensors_battery_reading();
        unsigned mv = battery & 0xffff;
        if (mv >= 3000 && mv <= 4500)
            snprintf(line, sizeof line, "BATT: %u.%02uV ~%u%%", mv / 1000, mv % 1000 / 10,
                     (unsigned)(battery >> 16));
        else
            snprintf(line, sizeof line, "BATT: UNAVAILABLE");
        st_text(fb, 10, 84, line, body_rgb565(255, 200, 60), 2);

        st_text(fb, 10, 104, sensors_imu_ok() ? "IMU OK" : "IMU --",
                sensors_imu_ok() ? body_rgb565(235, 240, 248) : body_rgb565(120, 60, 60), 1);
        st_text(fb, 70, 104, sensors_mic_ok() ? "MIC OK" : "MIC --",
                sensors_mic_ok() ? body_rgb565(235, 240, 248) : body_rgb565(120, 60, 60), 1);
        st_text(fb, 130, 104, "TOUCH OK", body_rgb565(235, 240, 248), 1);

        snprintf(line, sizeof line, "BLE: %s", pointer_ble_status());
        st_text(fb, 10, 119, line, body_rgb565(116, 227, 209), 2);
        system_dual_key_hint(fb, UPPER_KEY_Y, "APPS", "ALLOW", false, false);
        system_dual_key_hint(fb, LOWER_KEY_Y, "SETUP", "USB HELP", false, false);
        panel_flush_rect(fb, 0, 0, LOGICAL_W, LOGICAL_H);
        board_app_unlock();
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

void ui_status_start(void) {
    xTaskCreatePinnedToCore(status_loop, "status", 3072, NULL, 2, NULL, 0);
}

void ui_hwcheck_text(void *canvas, int x, int y, const char *text) {
    st_text(canvas, x, y, text, body_rgb565(235, 240, 248), 3);
}

void ui_hwcheck_label(void *canvas, int x, int y, const char *text, uint16_t color) {
    st_text(canvas, x, y, text, color, 2);
}

enum { HOLD_WIDTH = 88, HOLD_HEIGHT = 24 };
static int hold_y;

void ui_app_hold_hide(const body_fb_t *background) {
    panel_show_banner(NULL);
    panel_flush_rect(background, LOGICAL_W - HOLD_WIDTH, hold_y, HOLD_WIDTH, HOLD_HEIGHT);
}

void ui_app_hold(const body_fb_t *background, ui_key_t key, unsigned elapsed_ms, unsigned target_ms) {
    static uint16_t pixels[HOLD_WIDTH * HOLD_HEIGHT];
    static body_fb_t badge = {.w = HOLD_WIDTH, .h = HOLD_HEIGHT, .px = pixels};
    int y = key == UI_KEY_LOWER ? LOWER_KEY_Y - 5 : key == UI_KEY_UPPER ? UPPER_KEY_Y - 5 : 0;
    if (y != hold_y)
        ui_app_hold_hide(background);
    hold_y = y;
    unsigned remaining = elapsed_ms < target_ms ? target_ms - elapsed_ms : 0;
    char line[16];
    snprintf(line, sizeof line, "%s %u.%u", key == UI_KEY_BOTH ? "BOTH" : "HOLD",
             remaining / 1000, remaining / 100 % 10);
    uint16_t accent = body_rgb565(105, 240, 152);
    body_fb_fill(&badge, 0, 0, HOLD_WIDTH, HOLD_HEIGHT, body_rgb565(10, 22, 33));
    st_text(&badge, 4, 5, remaining ? line : "RELEASE", accent, 2);
    if (key != UI_KEY_BOTH)
        st_text(&badge, HOLD_WIDTH - 16, 5, ">>", accent, 2);
    unsigned width = (target_ms - remaining) * (HOLD_WIDTH - 8) / target_ms;
    if (width)
        body_fb_fill(&badge, 4, 19, width, 3, accent);
    panel_show_banner_on(&badge, background, y);
}

#include "system_glyphs.h"

static void system_text(body_fb_t *fb, int x, int y, const char *label, uint16_t color) {
    const unsigned char *p = (const unsigned char *)label;
    while (*p) {
        if (*p < 0x80) {
            char letter[] = {(char)*p++, 0};
            st_text(fb, x, y + 2, letter, color, 2);
            x += 8;
            continue;
        }
        uint16_t code = (uint16_t)((p[0] & 15) << 12 | (p[1] & 63) << 6 | (p[2] & 63));
        p += 3;
        for (unsigned i = 0; i < sizeof system_glyphs / sizeof *system_glyphs; i++) {
            if (system_glyphs[i].code != code)
                continue;
            for (unsigned row = 0; row < 14; row++)
                for (unsigned col = 0; col < 14; col++)
                    if (system_glyphs[i].rows[row] & (1u << col))
                        body_fb_fill(fb, x + col, y + row, 1, 1, color);
            break;
        }
        x += 14;
    }
}

static void system_bar(body_fb_t *fb, int x, int y, int w, unsigned percent, uint16_t color) {
    body_fb_fill(fb, x, y, w, 6, body_rgb565(43, 58, 71));
    unsigned length = w * (percent > 100 ? 100 : percent) / 100;
    if (length)
        body_fb_fill(fb, x, y, length, 6, color);
}

static void system_card(body_fb_t *fb, int x, int y, const char *title, uint16_t accent) {
    body_fb_fill(fb, x, y, 148, 48, body_rgb565(21, 33, 46));
    body_fb_fill(fb, x, y, 3, 48, accent);
    system_text(fb, x + 10, y + 5, title, accent);
}

static const char *system_ble_label(const ui_system_view_t *v) {
    if (v->bluetooth_error)
        return v->chinese ? "切换失败" : "CHANGE FAILED";
    if (!v->chinese)
        return v->bluetooth_status;
    const char *status = v->bluetooth_status;
    if (!strcmp(status, "CONNECTED"))
        return "已连接";
    if (!strcmp(status, "ADVERTISING"))
        return "广播中";
    if (!strcmp(status, "STARTING"))
        return "启动中";
    return v->bluetooth_allowed ? "待机" : "关闭";
}

void ui_system_page(body_fb_t *fb, const ui_system_view_t *v) {
    const bool zh = v->chinese;
    const uint16_t ink = body_rgb565(237, 246, 250), dim = body_rgb565(150, 169, 185);
    const uint16_t green = body_rgb565(105, 240, 152), cyan = body_rgb565(95, 196, 254);
    const uint16_t amber = body_rgb565(255, 199, 92), purple = body_rgb565(183, 154, 255);
    const uint16_t button = body_rgb565(25, 58, 60);
    body_fb_fill(fb, 0, 0, fb->w, fb->h, body_rgb565(10, 20, 30));
    system_text(fb, 10, 7, v->details ? (zh ? "设备详情" : "DEVICE DETAILS") : (zh ? "系统" : "SYSTEM"), ink);

    char line[24];

    if (v->details) {
        system_card(fb, 8, 29, zh ? "设备编号" : "HARDWARE ID", cyan);
        system_text(fb, 17, 55, v->id, ink);
        system_card(fb, 164, 29, zh ? "固件" : "FIRMWARE", purple);
        system_text(fb, 175, 55, v->build, ink);
        system_card(fb, 8, 82, zh ? "运行时间" : "UPTIME", green);
        snprintf(line, sizeof line, "%02u:%02u:%02u",
                 v->uptime / 3600, v->uptime / 60 % 60, v->uptime % 60);
        system_text(fb, 18, 108, line, ink);
        system_card(fb, 164, 82, zh ? "开机应用" : "STARTUP APP", amber);
        system_text(fb, 175, 108, zh && !strcmp(v->startup, "SYSTEM") ? "系统" : v->startup, ink);
    } else {
        system_card(fb, 8, 29, zh ? "电量" : "BATTERY", green);
        if (v->battery_mv >= 3000 && v->battery_mv <= 4500 && v->battery_pct <= 100) {
            snprintf(line, sizeof line, "%u%%  %u.%02uV",
                     v->battery_pct, v->battery_mv / 1000, v->battery_mv % 1000 / 10);
            system_text(fb, 18, 49, line, ink);
            system_bar(fb, 18, 67, 127, v->battery_pct, v->battery_pct <= 20 ? amber : green);
        } else {
            system_text(fb, 18, 52, zh ? "无有效数据" : "UNAVAILABLE", dim);
        }

        system_card(fb, 164, 29, zh ? "蓝牙" : "BLUETOOTH", cyan);
        system_text(fb, 175, 54, system_ble_label(v), ink);

        system_card(fb, 8, 82, zh ? "连接" : "CONNECTION", cyan);
        system_text(fb, 18, 103, v->mode, ink);
        if (v->ip[0])
            system_text(fb, 18, 116, v->ip, dim);

        system_card(fb, 164, 82, zh ? "存储" : "STORAGE", purple);
        if (v->storage_total) {
            snprintf(line, sizeof line, "%u/%u KIB", (unsigned)(v->storage_used / 1024),
                     (unsigned)(v->storage_total / 1024));
            system_text(fb, 175, 103, line, ink);
            system_bar(fb, 175, 119, 78, v->storage_used * 100 / v->storage_total, purple);
        } else {
            system_text(fb, 175, 108, zh ? "无有效数据" : "UNAVAILABLE", dim);
        }
        system_dual_key_hint(fb, UPPER_KEY_Y, zh ? "应用" : "APPS",
                             zh ? "授权" : "AUTH", false, false);
        system_dual_key_hint(fb, LOWER_KEY_Y, zh ? "设置" : "SETUP", "USB",
                             v->pressed == UI_KEY_LOWER, v->held);
    }

    body_fb_fill(fb, 30, 141, 117, 24, button);
    system_text(fb, 51, 146, v->details ? (zh ? "返回" : "BACK") :
                                        (zh ? "应用" : "APPS"), green);
    if (!v->details) {
        body_fb_fill(fb, 173, 141, 117, 24, button);
        system_text(fb, 193, 146, zh ? "设置" : "SETTINGS", green);
    }
    panel_flush_rect(fb, 0, 0, fb->w, fb->h);
}

static int system_text_width(const char *label) {
    int width = 0;
    for (const unsigned char *p = (const unsigned char *)label; *p;) {
        if (*p < 0x80) {
            width += 8;
            p++;
        } else {
            width += 14;
            p += 3;
        }
    }
    return width;
}

static void system_center(body_fb_t *fb, int y, const char *label, uint16_t color) {
    if (label)
        system_text(fb, (LOGICAL_W - system_text_width(label)) / 2, y, label, color);
}

static void system_key_hint(body_fb_t *fb, int y, const char *label, uint16_t color) {
    system_text(fb, KEY_HINT_EDGE - 6 - system_text_width(label), y, label, color);
    st_text(fb, KEY_HINT_EDGE, y + 2, ">", color, 2);
}

static void system_dual_key_hint(body_fb_t *fb, int y, const char *short_label,
                                 const char *long_label, bool pressed, bool held) {
    uint16_t neutral = body_rgb565(188, 205, 215), active_color = body_rgb565(105, 240, 152);
    if (short_label)
        system_key_hint(fb, y - 12, short_label, pressed && !held ? active_color : neutral);
    uint16_t color = pressed && held ? active_color : neutral;
    const int x = KEY_HINT_EDGE - 8;
    system_text(fb, x - 6 - system_text_width(long_label), y + 3, long_label, color);
    st_text(fb, x, y + 5, ">>", color, 2);
}

void ui_app_label(void *canvas, int x, int y, const char *label, uint16_t color) {
    system_text(canvas, x, y, label, color);
}

void ui_app_key_hint(void *canvas, bool upper, const char *short_label, const char *long_label,
                     bool pressed, bool held) {
    system_dual_key_hint(canvas, upper ? UPPER_KEY_Y : LOWER_KEY_Y, short_label, long_label,
                         pressed, held);
}

void ui_app_menu(body_fb_t *fb, const char *const *items, unsigned count,
                 unsigned selected, int startup, bool error, unsigned page, unsigned pages,
                 bool chinese, bool editing, bool save_boot, ui_key_t pressed, bool held) {
    uint16_t bg = body_rgb565(10, 20, 30), ink = body_rgb565(237, 246, 250);
    uint16_t accent = body_rgb565(105, 240, 152), dim = body_rgb565(125, 154, 170);
    body_fb_fill(fb, 0, 0, fb->w, fb->h, bg);
    st_text(fb, 12, 10, "BOARD APPS", ink, 3);
    if (pages > 1) {
        char label[20];
        snprintf(label, sizeof label, "PAGE %u/%u >", page, pages);
        body_fb_fill(fb, 160, 4, 120, 20, body_rgb565(25, 58, 60));
        st_text(fb, 169, 9, label, accent, 2);
    }
    for (unsigned i = 0; i < count; i++) {
        int y = 33 + 28 * i;
        if (i == selected)
            body_fb_fill(fb, 8, y, 188, 25, body_rgb565(25, 58, 60));
        st_text(fb, 16, y + 7, items[i], i == selected ? accent : ink, 2);
        if ((int)i == startup)
            st_text(fb, 158, y + 7, "BOOT", accent, 2);
    }
    if (error)
        st_text(fb, 12, 122, "APP OR BOOT SAVE FAILED", dim, 2);
    system_dual_key_hint(fb, UPPER_KEY_Y,
                         editing ? (chinese ? "左移" : "LEFT") : (chinese ? "上移" : "UP"),
                         editing ? (chinese ? "确认" : "OK") : (chinese ? "选中" : "SELECT"),
                         pressed == UI_KEY_UPPER, held);
    system_dual_key_hint(fb, LOWER_KEY_Y,
                         editing ? (chinese ? "右移" : "RIGHT") : (chinese ? "下移" : "DOWN"),
                         editing ? (chinese ? "取消" : "CANCEL") : (chinese ? "返回" : "BACK"),
                         pressed == UI_KEY_LOWER, held);
    uint16_t button = body_rgb565(25, 58, 60);
    bool open_focused = editing && !save_boot, boot_focused = editing && save_boot;
    body_fb_fill(fb, 8, 143, 148, 22, open_focused ? accent : button);
    body_fb_fill(fb, 164, 143, 148, 22, boot_focused ? accent : button);
    system_text(fb, 22, 147, chinese ? "打开" : "OPEN", open_focused ? bg : ink);
    system_text(fb, 178, 147, chinese ? "设为开机项" : "SET BOOT", boot_focused ? bg : ink);
    panel_flush_rect(fb, 0, 0, fb->w, fb->h);
}

static void system_settings_base(body_fb_t *fb, bool chinese, bool cancel) {
    body_fb_fill(fb, 0, 0, fb->w, fb->h, body_rgb565(10, 20, 30));
    body_fb_fill(fb, 30, 141, 117, 24, body_rgb565(25, 58, 60));
    system_text(fb, 51, 146, cancel ? (chinese ? "取消" : "CANCEL") :
                                  (chinese ? "返回" : "BACK"), body_rgb565(105, 240, 152));
}

void ui_system_settings(body_fb_t *fb, bool chinese, const char *previous, const char *label,
                        const char *value, const char *next, bool editing, const char *message,
                        ui_key_t pressed, bool held) {
    uint16_t green = body_rgb565(105, 240, 152), dim = body_rgb565(150, 169, 185);
    system_settings_base(fb, chinese, false);
    system_center(fb, 6, chinese ? "系统设置" : "SYSTEM SETTINGS", green);
    system_center(fb, 35, previous, dim);
    body_fb_fill(fb, 48, 56, 224, 52, body_rgb565(25, 58, 60));
    system_center(fb, 63, label, dim);
    system_center(fb, 85, value, green);
    if (editing) {
        st_text(fb, 57, 87, "<", green, 2);
        st_text(fb, 255, 87, ">", green, 2);
    }
    system_center(fb, 117, message ? message : next, message ? green : dim);
    system_text(fb, 170, 147,
                chinese ? (editing ? "点中间确认" : "点中间选中") : "TAP CENTER", dim);
    const char *up = editing ? (chinese ? "左移" : "LEFT") :
                     previous ? (chinese ? "上移" : "UP") : NULL;
    const char *down = editing ? (chinese ? "右移" : "RIGHT") :
                       next ? (chinese ? "下移" : "DOWN") : NULL;
    system_dual_key_hint(fb, UPPER_KEY_Y, up,
                         editing ? (chinese ? "确认" : "OK") : (chinese ? "选中" : "SELECT"), pressed == UI_KEY_UPPER, held);
    system_dual_key_hint(fb, LOWER_KEY_Y, down,
                         editing ? (chinese ? "取消" : "CANCEL") : (chinese ? "返回" : "BACK"), pressed == UI_KEY_LOWER, held);
    panel_flush_rect(fb, 0, 0, fb->w, fb->h);
}

void ui_system_confirm(body_fb_t *fb, bool chinese, const char *title,
                       const char *value, const char *message) {
    uint16_t amber = body_rgb565(255, 199, 92);
    system_settings_base(fb, chinese, true);
    system_center(fb, 26, title, amber);
    body_fb_fill(fb, 48, 56, 224, 52, body_rgb565(57, 47, 31));
    system_center(fb, 65, value, amber);
    system_center(fb, 86, chinese ? "确认" : "CONFIRM", amber);
    uint16_t dim = body_rgb565(150, 169, 185);
    system_center(fb, 117, message, dim);
    system_key_hint(fb, UPPER_KEY_Y, chinese ? "确认" : "OK", amber);
    system_key_hint(fb, LOWER_KEY_Y, chinese ? "取消" : "CANCEL", dim);
    panel_flush_rect(fb, 0, 0, fb->w, fb->h);
}
