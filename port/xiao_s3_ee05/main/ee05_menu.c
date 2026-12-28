#include "ee05_menu.h"

#include <stddef.h>
#include <stdio.h>

enum { BLACK = 0, WHITE = 0xffff };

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
    ['%'] = {5, 1, 2, 4, 5},
    ['<'] = {1, 2, 4, 2, 1}, ['>'] = {4, 2, 1, 2, 4},
    ['/'] = {1, 1, 2, 4, 4}, [' '] = {0, 0, 0, 0, 0},
};

#include "ee05_menu_glyphs.h"

static void text(body_fb_t *fb, int x, int y, const char *label, uint16_t color, int scale) {
    const unsigned char *p = (const unsigned char *)label;
    while (p && *p) {
        if (*p < 0x80) {
            const uint8_t *glyph = F35[*p++];
            for (int row = 0; row < 5; row++)
                for (int col = 0; col < 3; col++)
                    if (glyph[row] & (1 << (2 - col)))
                        body_fb_fill(fb, x + col * scale, y + row * scale, scale, scale, color);
            x += 4 * scale;
            continue;
        }
        if ((*p & 0xf0) != 0xe0 || !p[1] || !p[2])
            return;
        uint16_t code = (uint16_t)((p[0] & 15) << 12 | (p[1] & 63) << 6 | (p[2] & 63));
        p += 3;
        int zoom = scale >= 5 ? 2 : 1;
        int top = y + (scale * 5 - 16 * zoom) / 2;
        for (unsigned i = 0; i < sizeof ee05_glyphs / sizeof *ee05_glyphs; i++) {
            if (ee05_glyphs[i].code != code)
                continue;
            for (int row = 0; row < 16; row++)
                for (int col = 0; col < 16; col++)
                    if (ee05_glyphs[i].rows[row] & (1u << col))
                        body_fb_fill(fb, x + col * zoom, top + row * zoom, zoom, zoom, color);
            break;
        }
        x += 17 * zoom;
    }
}

void ee05_menu_draw(body_fb_t *fb, const ee05_menu_view_t *view) {
    body_fb_fill(fb, 0, 0, fb->w, fb->h, WHITE);
    text(fb, 48, 25, view->title, BLACK, 7);
    text(fb, 48, 71, view->subtitle, BLACK, 3);
    body_fb_fill(fb, 48, 94, 704, 3, BLACK);
    if (view->update_view) {
        char percent[6];
        unsigned value = view->update_percent <= 100 ? view->update_percent : 100;
        snprintf(percent, sizeof percent, "%u%%", value);
        text(fb, 48, 155, view->notice, BLACK, 6);
        text(fb, 48, 230, percent, BLACK, 11);
        body_fb_fill(fb, 48, 315, 704, 22, BLACK);
        body_fb_fill(fb, 50, 317, 700, 18, WHITE);
        if (value)
            body_fb_fill(fb, 50, 317, 700 * value / 100, 18, BLACK);
        text(fb, 48, 382, view->hint, BLACK, 4);
        return;
    }
    for (unsigned i = 0; i < view->count; i++) {
        int y = EE05_MENU_TOP + i * EE05_MENU_ROW_PITCH;
        bool focused = i == view->selected;
        if (focused)
            body_fb_fill(fb, EE05_MENU_LEFT, y, EE05_MENU_WIDTH, EE05_MENU_ROW_HEIGHT, BLACK);
        uint16_t color = focused ? WHITE : BLACK;
        text(fb, 69, y + 11, view->items[i], color, 5);
        if ((int)i == view->startup)
            text(fb, 645, y + 13, view->chinese ? "开机" : "BOOT", color, 4);
    }
    bool dense = view->count == EE05_MENU_ROWS;
    text(fb, 48, dense ? 420 : 381, view->notice, BLACK, 3);
    body_fb_fill(fb, 48, dense ? 443 : 410, 704, 2, BLACK);
    text(fb, 48, dense ? 455 : 432, view->hint, BLACK, 3);
}
