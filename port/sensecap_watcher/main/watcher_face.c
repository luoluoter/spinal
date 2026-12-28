#include "watcher_face.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "watcher_display.h"

#define RGB(r,g,b) ((uint16_t)(((r) & 248) << 8 | ((g) & 252) << 3 | (b) >> 3))
#define BG RGB(4, 12, 23)
#define PANEL RGB(11, 26, 40)
#define EDGE RGB(34, 60, 77)
#define INK RGB(233, 249, 246)
#define MUTED RGB(140, 171, 186)
#define MINT RGB(118, 242, 209)
#define CYAN RGB(118, 218, 248)
#define AMBER RGB(255, 207, 143)
#define VIOLET RGB(198, 176, 251)
#define RED RGB(251, 125, 135)

extern const uint8_t glyphs[] asm("_binary_watcher_glyphs_bin_start");

enum { SCREEN = 412, STRIP = 32, CELL = 20, CAPTION_WIDTH = 252, CAPTION_LINES = 3 };
static uint16_t pixels[SCREEN * STRIP];
static int top, rows, left, width;

static int min(int a, int b) { return a < b ? a : b; }
static int max(int a, int b) { return a > b ? a : b; }

static uint16_t mix(uint16_t a, uint16_t b, unsigned weight)
{
    unsigned inverse = 32 - weight;
    unsigned r = (((a >> 11) * inverse + (b >> 11) * weight) + 16) >> 5;
    unsigned g = ((((a >> 5) & 63) * inverse + ((b >> 5) & 63) * weight) + 16) >> 5;
    unsigned blue = (((a & 31) * inverse + (b & 31) * weight) + 16) >> 5;
    return (r << 11) | (g << 5) | blue;
}

static void blend_pixel(int x, int y, uint16_t color, unsigned coverage)
{
    if (x >= left && x < left + width && y >= top && y < top + rows) {
        uint16_t *pixel = &pixels[(y - top) * width + x - left];
        *pixel = mix(*pixel, color, coverage);
    }
}

static void pixel(int x, int y, uint16_t color)
{
    if (x >= left && x < left + width && y >= top && y < top + rows)
        pixels[(y - top) * width + x - left] = color;
}

static void rect(int x, int y, int w, int h, uint16_t color)
{
    int end = min(x + w, left + width);
    for (int yy = max(top, y); yy < min(top + rows, y + h); ++yy) {
        int base = (yy - top) * width - left;
        for (int xx = max(left, x); xx < end; ++xx)
            pixels[base + xx] = color;
    }
}

static void ellipse(int x, int y, int rx, int ry, uint16_t color)
{
    int rx2 = rx * rx, ry2 = ry * ry;
    for (int yy = max(y - ry, top); yy <= min(y + ry, top + rows - 1); ++yy) {
        int dy = yy - y;
        int span = rx;
        while (span * span * ry2 + dy * dy * rx2 > rx2 * ry2)
            --span;
        if (span > 0)
            rect(x - span + 1, yy, span * 2 - 1, 1, color);
        int remainder = (rx2 - dy * dy * rx2 / ry2) - span * span;
        unsigned coverage = 15 + min(17, remainder * 17 / (2 * span + 1));
        blend_pixel(x - span, yy, color, coverage);
        if (span)
            blend_pixel(x + span, yy, color, coverage);
    }
}

static void capsule(int x, int y, int w, int h, uint16_t color)
{
    int r = h / 2;
    rect(x + r, y, w - 2 * r, h, color);
    ellipse(x + r, y + r, r, r, color);
    ellipse(x + w - r - 1, y + r, r, r, color);
}

static uint32_t codepoint(const char **text)
{
    const uint8_t *p = (const uint8_t *)*text;
    uint32_t c = *p++;
    if (c < 0x80) {
        *text = (const char *)p;
        return c;
    }
    unsigned n = c >= 0xf0 && c <= 0xf4 ? 3 : c >= 0xe0 && c <= 0xef ? 2 :
                 c >= 0xc2 && c <= 0xdf ? 1 : 0;
    if (!n) {
        *text = (const char *)p;
        return '?';
    }
    c &= (1u << (6 - n)) - 1;
    for (unsigned i = 0; i < n; ++i) {
        if ((*p & 0xc0) != 0x80) {
            *text = (const char *)p;
            return '?';
        }
        c = (c << 6) | (*p++ & 0x3f);
    }
    *text = (const char *)p;
    return c;
}

static unsigned glyph_index(uint32_t c)
{
    static const uint16_t ranges[][2] = {
        {0x20,0x7f},{0x2000,0x2070},{0x3000,0x3040},{0x4e00,0xa000},{0xff00,0xffef},
    };
    unsigned offset = 0;
    for (unsigned i = 0; i < sizeof ranges / sizeof *ranges; ++i) {
        if (c >= ranges[i][0] && c < ranges[i][1])
            return offset + c - ranges[i][0];
        offset += ranges[i][1] - ranges[i][0];
    }
    return '?' - 0x20;
}

static int advance(uint32_t c) { return c < 0x80 ? 12 : CELL; }

static void glyph(int x, int y, uint32_t c, uint16_t color)
{
    if (y >= top + rows || y + CELL <= top || c == ' ')
        return;
    const uint8_t *mask = glyphs + glyph_index(c) * CELL * 3;
    int w = advance(c);
    for (int yy = 0; yy < CELL; ++yy) {
        for (int xx = 0; xx < w; ++xx)
            if (mask[yy * 3 + xx / 8] & (1u << (xx % 8)))
                pixel(x + xx, y + yy, color);
    }
}

static void text_between(const char *start, const char *end, int center, int y, uint16_t color)
{
    int w = 0;
    for (const char *p = start; p < end;)
        w += advance(codepoint(&p));
    int x = center - w / 2;
    while (start < end) {
        uint32_t c = codepoint(&start);
        glyph(x, y, c, color);
        x += advance(c);
    }
}

static void centered(const char *text, int x, int y, uint16_t color)
{
    text_between(text, text + strlen(text), x, y, color);
}

static void captions(const char *text, unsigned page)
{
    const char *start = text;
    unsigned line = 0;
    while (*start) {
        const char *end = start;
        const char *next = start;
        int w = 0;
        while (*next) {
            const char *ch = next;
            uint32_t c = codepoint(&next);
            if (c == '\n') {
                end = ch;
                break;
            }
            if (w + advance(c) > CAPTION_WIDTH) {
                next = ch;
                break;
            }
            w += advance(c);
            end = next;
        }
        if (line / CAPTION_LINES == page)
            text_between(start, end, 206, 302 + 20 * (line % CAPTION_LINES), INK);
        if (line / CAPTION_LINES > page)
            return;
        ++line;
        start = next;
    }
    if (page && line <= page * CAPTION_LINES)
        captions(text, 0);
}

static void dashboard(const watcher_face_t *v)
{
    capsule(80, 58, 252, 36, EDGE);
    capsule(82, 60, 248, 32, RGB(13, 27, 42));
    rect(171, 68, 1, 17, EDGE);
    rect(240, 68, 1, 17, EDGE);

    capsule(96, 70, 23, 12, MUTED);
    capsule(97, 71, 21, 10, PANEL);
    rect(120, 74, 2, 4, MUTED);
    if (v->battery > 0)
        rect(99, 73, max(1, min(100, v->battery) * 17 / 100), 6,
             v->battery < 20 ? RED : MINT);
    char text[16];
    if (v->battery >= 0)
        snprintf(text, sizeof text, "%d%%", v->battery);
    else
        strcpy(text, "--");
    centered(text, 145, 66, INK);

    for (int i = 0; i < 4; ++i) {
        uint16_t tint = i < v->wifi ? MINT : EDGE;
        int y = 80 - i * 4;
        int x = 190 + i * 9;
        rect(x, y, 5, 84 - y, tint);
        ellipse(x + 2, y, 2, 2, tint);
    }
    if (!v->wifi)
        rect(191, 85, 30, 1, RED);

    rect(250, 73, 5, 7, MUTED);
    for (int i = 0; i < 5; ++i)
        rect(255 + i, 73 - i, 1, 7 + 2 * i, MUTED);
    ellipse(265, 76, 2, 4, v->volume ? CYAN : RED);
    snprintf(text, sizeof text, "%d%%", v->volume);
    centered(text, 289, 66, INK);
    for (int y = 70; y <= 82; y += 6)
        ellipse(317, y, 1, 1, CYAN);
}

static uint16_t expression_color(const watcher_face_t *v)
{
    if (v->phase != 3)
        return AMBER;
    switch (v->stage) {
    case 1: return AMBER;
    case 2: case 3: case 4: return VIOLET;
    case 5: return CYAN;
    case 7: return RED;
    default: return MINT;
    }
}

enum { DOG_SIZE = 196, DOG_X = (SCREEN - DOG_SIZE) / 2, DOG_Y = 96 };
extern const uint16_t dog_frames[] asm("_binary_watcher_dog_frames_bin_start");

enum { DOG_JAW_X = 54, DOG_JAW_Y = 108, DOG_JAW_W = 88, DOG_JAW_H = 58 };

static void portrait(const watcher_face_t *v)
{
    const uint16_t *neutral = dog_frames;
    const uint16_t *alert = neutral + DOG_SIZE * DOG_SIZE;
    const uint16_t *thinking = alert + DOG_SIZE * DOG_SIZE;
    const uint16_t *speaking = thinking + DOG_SIZE * DOG_SIZE;
    int ears = v->ear_motion;
    int jaw = v->mouth;
    unsigned thought = v->thought * 4;
    int x = max(left, DOG_X), end = min(left + width, DOG_X + DOG_SIZE);
    if (x >= end)
        return;

    for (int y = max(top, DOG_Y); y < min(top + rows, DOG_Y + DOG_SIZE); ++y) {
        int sy = y - DOG_Y - v->breathe;
        if (sy < 0)
            continue;
        int col = x - DOG_X;
        int offset = sy * DOG_SIZE + col;
        uint16_t *out = pixels + (y - top) * width + x - left;
        // Reveal the ear lift from the roots toward the tips, feathering the join.
        int weight = ears == 8 ? 32 : min(ears * 4, max(0, sy - (90 - ears * 13)));
        const uint16_t *base = thought == 32 ? thinking : weight == 32 ? alert : neutral;
        memcpy(out, base + offset, (end - x) * sizeof *pixels);
        if (thought < 32 && weight > 0 && weight < 32) {
            for (int i = 0; i < end - x; ++i)
                out[i] = mix(out[i], alert[offset + i], weight);
        }
        if (thought > 0 && thought < 32) {
            for (int i = 0; i < end - x; ++i)
                out[i] = mix(out[i], thinking[offset + i], thought);
        }
        if ((v->gaze || v->petting) && sy >= 74 && sy < 112) {
            int lift = v->petting ? (sy - 93) / 3 : 0;
            for (int eye = 74; eye <= 122; eye += 48) {
                for (int sx = max(col, eye - 13); sx < min(end - DOG_X, eye + 14); ++sx) {
                    int feather = min(8, min(14 - abs(sx - eye), min(sy - 74, 111 - sy)));
                    int shifted_offset = (sy + lift) * DOG_SIZE + sx - v->gaze;
                    uint16_t shifted = base[shifted_offset];
                    if (thought > 0 && thought < 32)
                        shifted = mix(shifted, thinking[shifted_offset], thought);
                    out[sx - col] = mix(out[sx - col], shifted, feather * 4);
                }
            }
        }
        if (v->blink && sy >= 79 && sy <= 108) {
            for (int eye = 74; eye <= 122; eye += 48) {
                int center = eye + v->gaze;
                for (int sx = max(col, center - 10); sx < min(end - DOG_X, center + 11); ++sx) {
                    int dx = sx - center;
                    int offset_y = sy - 94;
                    int sample_y = 94 + offset_y * (v->blink + 1);
                    if (sample_y < 79 || sample_y > 108)
                        sample_y = offset_y < 0 ? 79 : 108;
                    uint16_t lid = base[sample_y * DOG_SIZE + sx - v->gaze];
                    if (v->blink == 3 && abs(offset_y - dx * dx / 32) <= 1)
                        lid = RGB(53, 28, 23);
                    unsigned cover = min(32, (11 - abs(dx)) * 8);
                    out[sx - col] = mix(out[sx - col], lid, cover);
                }
            }
        }
        if (jaw && sy >= DOG_JAW_Y && sy < DOG_JAW_Y + DOG_JAW_H) {
            int edge_y = min(sy - DOG_JAW_Y, DOG_JAW_Y + DOG_JAW_H - 1 - sy);
            for (int sx = max(col, DOG_JAW_X); sx < min(end - DOG_X, DOG_JAW_X + DOG_JAW_W); ++sx) {
                int edge_x = min(sx - DOG_JAW_X, DOG_JAW_X + DOG_JAW_W - 1 - sx);
                int strength = min(8, min(edge_x, edge_y));
                out[sx - col] = mix(out[sx - col], speaking[sy * DOG_SIZE + sx], jaw * strength / 3);
            }
        }
    }
}

static void face(const watcher_face_t *v)
{
    uint16_t accent = expression_color(v);
    portrait(v);
    if (v->petting) {
        int y = DOG_Y + v->breathe + 112;
        for (int side = -1; side <= 1; side += 2) {
            int x = SCREEN / 2 + side * 64;
            rect(x - 3, y, 7, 2, AMBER);
            rect(x, y - 3, 2, 8, AMBER);
        }
    }
    if (v->sleeping) {
        centered("睡着了", 206, 276, MUTED);
        centered("按滚轮唤醒", 206, 306, MUTED);
        for (unsigned i = 0; i < v->sleep_frame; ++i)
            glyph(273 + i * 14, 139 - i * 14, 'z', MUTED);
        return;
    }
    if (v->volume_overlay) {
        char text[24];
        snprintf(text, sizeof text, "音量 %d%%", v->volume);
        capsule(132, 263, 148, 28, PANEL);
        centered(text, 206, 269, INK);
        return;
    }
    const char *state = v->phase == 1 ? "等待配网" : v->phase != 3 ? "正在连接 Wi-Fi" :
                        v->stage == 1 ? "在听" : v->stage >= 2 && v->stage <= 4 ? "在想" :
                        v->stage == 5 ? "在说" : v->stage == 7 ? "这次没能回答" :
                        v->ears_up ? "听到声音了" : "按住滚轮说话";
    centered(state, 206, 272, v->stage == 0 || v->stage == 6 ? INK : accent);
}

static void menu_row(int y, const char *label, int value, bool selected)
{
    capsule(78, y, 256, 44, selected ? CYAN : EDGE);
    capsule(79, y + 1, 254, 42, PANEL);
    centered(label, 129, y + 12, INK);
    if (value >= 0) {
        char text[12];
        snprintf(text, sizeof text, "%d%%", value);
        centered(text, 209, y + 12, INK);
        centered("-", 267, y + 12, CYAN);
        centered("+", 310, y + 12, CYAN);
    }
}

static void firmware(const watcher_face_t *v)
{
    const body_cloud_ota_snapshot_t *ota = &v->ota;
    centered("固件更新", 206, 104, INK);
    char text[72];
    snprintf(text, sizeof text, "当前版本 %s", v->firmware_version);
    centered(text, 206, 143, MUTED);
    const char *notice = "";
    switch (ota->state) {
    case BODY_CLOUD_CHECKING: notice = "正在检查版本"; break;
    case BODY_CLOUD_NO_UPDATE: notice = "暂无可用更新"; break;
    case BODY_CLOUD_DOWNLOADING: notice = "正在下载"; break;
    case BODY_CLOUD_VERIFYING: notice = "正在校验固件"; break;
    case BODY_CLOUD_RESTARTING: notice = "正在重启"; break;
    case BODY_CLOUD_OFFLINE: notice = "请先连接 Wi-Fi"; break;
    case BODY_CLOUD_BUSY: notice = "设备忙，请重试"; break;
    case BODY_CLOUD_FAILED: notice = "更新未完成，请重试"; break;
    case BODY_CLOUD_ROLLED_BACK: notice = "已恢复旧版本"; break;
    case BODY_CLOUD_CONFIRMED: notice = "已确认新版本"; break;
    case BODY_CLOUD_TRIAL: notice = "正在验证新版本"; break;
    default: break;
    }
    bool updating = ota->state == BODY_CLOUD_DOWNLOADING || ota->state == BODY_CLOUD_VERIFYING ||
                    ota->state == BODY_CLOUD_RESTARTING;
    if (ota->state == BODY_CLOUD_AVAILABLE || updating) {
        snprintf(text, sizeof text, "新版本 %s", ota->version);
        centered(text, 206, 176, CYAN);
    }
    centered(notice, 206, 202, INK);
    if (updating) {
        capsule(103, 238, 206, 12, EDGE);
        int fill = 202 * ota->percent / 100;
        if (fill)
            rect(105, 240, fill, 8, MINT);
        snprintf(text, sizeof text, "%u%%", (unsigned)ota->percent);
        centered(text, 206, 262, INK);
        centered("请保持供电", 206, 301, MUTED);
    } else if (ota->state != BODY_CLOUD_CHECKING) {
        capsule(103, 226, 206, 40, v->firmware_back ? PANEL : EDGE);
        centered(ota->state == BODY_CLOUD_AVAILABLE ? "立即更新" : "检查版本", 206, 236, CYAN);
        capsule(153, 310, 106, 36, v->firmware_back ? EDGE : PANEL);
        centered("返回", 206, 318, INK);
    }
}

static void settings(const watcher_face_t *v)
{
    if (v->menu == WATCHER_MENU_FIRMWARE) {
        firmware(v);
        return;
    }
    centered(v->menu_editing ? "转动调节，按下完成" : "系统设置", 206, 98, INK);
    menu_row(122, "音量", v->volume, v->menu == WATCHER_MENU_VOLUME);
    menu_row(174, "亮度", v->brightness, v->menu == WATCHER_MENU_BRIGHTNESS);
    menu_row(226, "网络", -1, v->menu == WATCHER_MENU_NETWORK);
    const char *status = v->wifi ? "已连接" : v->phase == 1 && v->saved_wifi
                         ? "点此重连" : v->phase == 1 ? "等待配网" : "正在连接";
    centered(status, 248, 238, v->wifi ? MINT : AMBER);
    menu_row(278, "看向我", -1, v->menu == WATCHER_MENU_CAMERA);
    centered(v->camera_enabled ? "已开启" : "已关闭", 248, 290, v->camera_enabled ? MINT : MUTED);
    if (v->firmware_enabled) {
        capsule(93, 326, 226, 34, v->menu == WATCHER_MENU_FIRMWARE_ENTRY ? EDGE : PANEL);
        centered("固件更新", 206, 333, CYAN);
    }
    int back = v->firmware_enabled ? 365 : 324;
    capsule(153, back, 106, 32, v->menu == WATCHER_MENU_BACK ? CYAN : EDGE);
    capsule(154, back + 1, 104, 30, PANEL);
    centered("返回", 206, back + 7, INK);
}

static void compose(const watcher_face_t *v)
{
    dashboard(v);
    if (v->menu) {
        settings(v);
        return;
    }
    face(v);
    if (v->phase == 1 && v->setup_code[0]) {
        centered("连接 Watcher-Setup", 206, 292, INK);
        centered(v->setup_code, 206, 316, AMBER);
        centered("192.168.4.1", 206, 340, MUTED);
    } else if (!v->sleeping && v->caption[0] && v->phase == 3) {
        rect(119, 292, 174, 1, EDGE);
        captions(v->caption, v->page);
    }
}

static bool refresh_rows(const watcher_face_t *v, int y, int h)
{
    // Use the same full-width panel window for boot and incremental draws.
    left = 0;
    width = SCREEN;
    for (top = y; top < y + h; top += STRIP) {
        rows = min(STRIP, y + h - top);
        for (int i = 0; i < rows * width; ++i)
            pixels[i] = BG;
        compose(v);
        if (watcher_display_push_home(pixels, left, top, width, rows) != 0)
            return false;
    }
    return true;
}

bool watcher_face_draw(const watcher_face_t *view)
{
    static watcher_face_t prior;
    static bool drawn;
    static unsigned prior_epoch;
    unsigned epoch = watcher_display_redraw_epoch();
    bool ok;
    if (!drawn || prior_epoch != epoch || prior.phase != view->phase || prior.sleeping != view->sleeping ||
        (prior.menu == WATCHER_MENU_CLOSED) != (view->menu == WATCHER_MENU_CLOSED)) {
        ok = refresh_rows(view, 0, SCREEN);
    } else {
        ok = true;
        if (prior.volume != view->volume || prior.battery != view->battery || prior.wifi != view->wifi)
            ok = refresh_rows(view, 56, 40);
        if (view->menu) {
            if (ok && (prior.menu != view->menu || prior.menu_editing != view->menu_editing ||
                       prior.firmware_back != view->firmware_back || prior.ota.state != view->ota.state ||
                       prior.ota.percent != view->ota.percent || strcmp(prior.ota.version, view->ota.version) ||
                       prior.volume != view->volume ||
                       prior.brightness != view->brightness || prior.wifi != view->wifi ||
                       prior.saved_wifi != view->saved_wifi ||
                       prior.camera_enabled != view->camera_enabled))
                ok = refresh_rows(view, 98, 300);
        } else if (ok && (prior.stage != view->stage || prior.ears_up != view->ears_up ||
                          prior.sleep_frame != view->sleep_frame || prior.volume_overlay != view->volume_overlay ||
                          (view->volume_overlay && prior.volume != view->volume) ||
                          prior.ear_motion != view->ear_motion || prior.thought != view->thought ||
                          prior.breathe != view->breathe)) {
            ok = refresh_rows(view, DOG_Y, DOG_SIZE);
        } else if (ok) {
            if (prior.gaze != view->gaze || prior.petting != view->petting || prior.blink != view->blink)
                ok = refresh_rows(view, DOG_Y + view->breathe + 74, 44);
            if (ok && prior.mouth != view->mouth)
                ok = refresh_rows(view, DOG_Y + DOG_JAW_Y + view->breathe, DOG_JAW_H);
        }
        if (ok && !view->menu && (prior.caption_revision != view->caption_revision || prior.page != view->page))
            ok = refresh_rows(view, 288, 80);
    }
    if (ok) {
        prior = *view;
        prior_epoch = epoch;
    }
    drawn = ok;
    return ok;
}
