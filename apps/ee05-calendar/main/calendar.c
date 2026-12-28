#include "ee05_canvas_abi.h"
#include <stdbool.h>

#define LEAP(y) ((y) % 4 == 0 && ((y) % 100 != 0 || (y) % 400 == 0))
#define DAYS(m, y) ((m) == 2 ? 28 + LEAP(y) : 30 + (((m) + ((m) > 7)) % 2))
static uint32_t last_date;
static uint16_t last_status;
static bool last_synced;

enum { BLACK = 0, WHITE = 0xffff };
/* 3 × 5 digits, dash, weekday initials, clock warning, and TODAY. */
static const uint16_t glyphs[] = {
    0x7b6f, 0x2c97, 0x73e7, 0x73cf, 0x5bc9, 0x79cf, 0x79ef, 0x7249,
    0x7bef, 0x7bcf, 0x01c0, 0x5fed, 0x7492, 0x5bfd, 0x79e4, 0x79cf,
    0x5b6f, 0x5fed, 0x5a92, 0x7927, 0x79e7, 0x6b6e, 0x7b6f, 0x2bed,
};

static void rect(ee05_canvas_t *c, unsigned x, unsigned y, unsigned w, unsigned h, uint16_t color) {
    for (unsigned row = y; row < y + h; row++)
        for (unsigned col = x; col < x + w; col++)
            c->pixels[row * c->width + col] = color;
}

static void glyph(ee05_canvas_t *c, unsigned x, unsigned y, unsigned index, unsigned scale, uint16_t color) {
    uint16_t bits = glyphs[index];
    for (unsigned row = 0; row < 5; row++)
        for (unsigned col = 0; col < 3; col++)
            if (bits & (1u << (14 - row * 3 - col)))
                rect(c, x + col * scale, y + row * scale, scale, scale, color);
}

static void status_header(ee05_canvas_t *c, uint8_t mode, bool usb, unsigned level) {
    static const uint16_t icon_rows[][10] = {
    {0x60, 0x60, 0x168, 0x264, 0x168, 0x60, 0x60, 0x3fc, 0x204, 0x3fc},
    {0x1f8, 0x30c, 0x402, 0xf0, 0x108, 0x0, 0x60, 0x90, 0x60, 0x0},
    {0x60, 0x50, 0x248, 0x150, 0xe0, 0xe0, 0x150, 0x248, 0x50, 0x60},
    {0x0, 0x3fc, 0x402, 0x5fa, 0x402, 0x3fc, 0x60, 0x60, 0xf0, 0x0}
    };
    rect(c, EE05_HEADER_X, EE05_HEADER_Y, EE05_HEADER_W, EE05_HEADER_H, WHITE);
    const bool selected[] = {usb, mode == EE05_MODE_WIFI || mode == EE05_MODE_AP,
                             mode == EE05_MODE_BLE, mode == EE05_MODE_SERIAL};
    const unsigned positions[] = {497, 571, 632, 693};
    for (unsigned icon = 0; icon < 4; icon++) {
        unsigned x = positions[icon];
        rect(c, x, 28, 54, 45, BLACK);
        if (!selected[icon])
            rect(c, x + 1, 29, 52, 43, WHITE);
        for (unsigned row = 0; row < 10; row++)
            for (unsigned col = 0; col < 12; col++)
                if (icon_rows[icon][row] & (1u << (11 - col)))
                    rect(c, x + 9 + col * 3, 35 + row * 3, 3, 3, selected[icon] ? WHITE : BLACK);
    }

    rect(c, 431, 39, 51, 24, BLACK);
    rect(c, 433, 41, 47, 20, WHITE);
    rect(c, 482, 46, 4, 10, BLACK);
    if (level == 5)
        glyph(c, 451, 44, 10, 3, BLACK);
    else
        for (unsigned bar = 0; bar < level; bar++)
            rect(c, 436 + bar * 10, 44, 8, 14, BLACK);
}

static unsigned first_weekday(unsigned year, unsigned month) {
    unsigned previous = year - 1;
    unsigned days = previous * 365 + previous / 4 - previous / 100 + previous / 400;
    for (unsigned prior = 1; prior < month; prior++)
        days += DAYS(prior, year);
    return days % 7; /* Monday = 0. */
}

static void draw(ee05_canvas_t *c, unsigned year, unsigned month, unsigned today, bool synced) {
    rect(c, 0, 0, 800, 480, WHITE);
    const unsigned title[] = {year / 1000, year / 100 % 10, year / 10 % 10, year % 10,
                              10, month / 10, month % 10};
    for (unsigned i = 0; i < 7; i++)
        glyph(c, 52 + i * 34, 30, title[i], 8, BLACK);
    if (!synced) {
        const unsigned warning[] = {16, 17, 15, 18, 17, 19, 20, 21}; /* UNSYNCED */
        rect(c, 300, 28, 112, 45, BLACK);
        for (unsigned i = 0; i < sizeof warning / sizeof warning[0]; i++)
            glyph(c, 309 + i * 12, 43, warning[i], 3, WHITE);
    }
    rect(c, 50, 91, 700, 2, BLACK);
#ifdef EE05_DAILY_LAYOUT
    rect(c, 50, 115, 390, 315, BLACK);
    glyph(c, 96, 145, today / 10, 43, WHITE);
    glyph(c, 265, 145, today % 10, 43, WHITE);
    rect(c, 96, 389, 298, 2, WHITE);

    const unsigned label[] = {12, 22, 21, 23, 18}; /* TODAY */
    for (unsigned i = 0; i < sizeof label / sizeof label[0]; i++)
        glyph(c, 482 + i * 52, 164, label[i], 12, BLACK);
    rect(c, 482, 258, 268, 2, BLACK);

    const unsigned weekdays[] = {11, 12, 13, 12, 14, 15, 15};
    unsigned weekday = (first_weekday(year, month) + today - 1) % 7;
    for (unsigned i = 0; i < 7; i++) {
        unsigned x = 482 + i * 38;
        rect(c, x, 288, 34, 46, BLACK);
        bool selected = i == weekday && synced;
        if (!selected)
            rect(c, x + 2, 290, 30, 42, WHITE);
        glyph(c, x + 11, 301, weekdays[i], 4, selected ? WHITE : BLACK);
        if (i == weekday)
            rect(c, x, 343, 34, 4, BLACK);
    }
#else
    const unsigned weekdays[] = {11, 12, 13, 12, 14, 15, 15};
    for (unsigned i = 0; i < 7; i++)
        glyph(c, 93 + i * 100, 108, weekdays[i], 4, BLACK);
    for (unsigned row = 0; row <= 6; row++)
        rect(c, 50, 143 + row * 49, 700, 1, BLACK);
    for (unsigned col = 0; col <= 7; col++)
        rect(c, 50 + col * 100, 143, 1, 295, BLACK);

    unsigned first = first_weekday(year, month);
    for (unsigned day = 1; day <= DAYS(month, year); day++) {
        unsigned cell = first + day - 1;
        unsigned x = 50 + cell % 7 * 100, y = 143 + cell / 7 * 49;
        uint16_t color = BLACK;
        if (day == today) {
            rect(c, x + 3, y + 3, 95, 44, BLACK);
            if (synced)
                color = WHITE;
            else
                rect(c, x + 7, y + 7, 87, 36, WHITE);
        }
        if (day >= 10)
            glyph(c, x + 34, y + 12, day / 10, 5, color);
        glyph(c, x + (day >= 10 ? 54 : 43), y + 12, day % 10, 5, color);
    }
#endif
}

int main(int operation, char **args) {
    if (operation == EE05_DESCRIBE) {
        *(uint32_t *)args[0] = EE05_CALENDAR_SYNC_ABI;
    } else if (operation == EE05_START || operation == EE05_TICK) {
        ee05_calendar_frame_t *frame = (ee05_calendar_frame_t *)args[0];
        unsigned year = frame->year, month = frame->month, day = frame->day;
        if (frame->canvas.width != 800 || frame->canvas.height != 480 ||
            year < 1900 || year > 9999 || !month || month > 12 || !day || day > DAYS(month, year))
            return -1;
        uint32_t date = (year << 9) | (month << 5) | day;
        unsigned level = frame->battery_pct == UINT8_MAX ? 5 :
                         frame->battery_pct == 0 ? 0 : (frame->battery_pct + 24) / 25;
        uint16_t status = (level << 4) | ((frame->usb_host != 0) << 3) | frame->mode;
        bool synced = frame->clock_synced != 0;
        bool full = operation == EE05_START || date != last_date || synced != last_synced;
        if (!full && status == last_status) {
            frame->result = EE05_FRAME_UNCHANGED;
            return 0;
        }
        if (full)
            draw(&frame->canvas, year, month, day, synced);
        status_header(&frame->canvas, frame->mode, frame->usb_host, level);
        frame->result = full ? EE05_FRAME_DRAWN : EE05_FRAME_HEADER;
        last_date = date;
        last_status = status;
        last_synced = synced;
    }
    return 0;
}
