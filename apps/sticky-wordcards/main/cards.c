#include "sticky_cards_abi.h"

#include <string.h>

#include "cards_data.h"

#define STRIDE (STICKY_WIDTH / 8)
#define CARDS_PER_DECK 12

static unsigned deck, current[4];
static int revealed;
static sticky_deck_progress_t fallback[4];
static sticky_cards_progress_t progress = {.decks = fallback};
static const sticky_vocab_t *vocab;
static const char *const names[] = {"小学", "初中", "大学四级", "大学六级"};

static void rect(uint8_t *pixels, int x, int y, int w, int h, int white)
{
    for (int row = y; row < y + h && row < STICKY_HEIGHT; ++row)
        for (int col = x; col < x + w && col < STICKY_WIDTH; ++col) {
            if (row < 0 || col < 0)
                continue;
            uint8_t *byte = pixels + row * STRIDE + col / 8;
            uint8_t bit = 0x80u >> (col % 8);
            if (white)
                *byte |= bit;
            else
                *byte &= ~bit;
        }
}

static unsigned next_code(const unsigned char **cursor)
{
    unsigned ch = *(*cursor)++;
    if (ch >= 0xc0 && ch < 0xe0) {
        ch = ((ch & 31u) << 6) | (*(*cursor)++ & 63u);
    } else if (ch >= 0xe0) {
        ch = ((ch & 15u) << 12) | ((unsigned)(**cursor & 63u) << 6) | ((*cursor)[1] & 63u);
        *cursor += 2;
    }
    return ch;
}

static unsigned deck_size(void)
{
    return vocab ? vocab->counts[deck] : CARDS_PER_DECK;
}

static const sticky_glyph_t *find_glyph(unsigned code)
{
    if (vocab) {
        const sticky_glyph_t *bank = (const sticky_glyph_t *)(vocab + 1);
        unsigned lo = 0, hi = vocab->glyph_count;
        while (lo < hi) {
            unsigned mid = lo + (hi - lo) / 2;
            if (bank[mid].code < code)
                lo = mid + 1;
            else
                hi = mid;
        }
        if (lo < vocab->glyph_count && bank[lo].code == code)
            return bank + lo;
    }
    for (unsigned i = 0; i < sizeof glyphs / sizeof *glyphs; ++i)
        if (glyphs[i].code == code)
            return glyphs + i;
    return NULL;
}

static void text(uint8_t *p, int x, int y, const char *value, int scale, int white)
{
    const unsigned char *cursor = (const unsigned char *)value;
    while (*cursor) {
        unsigned code = next_code(&cursor);
        const sticky_glyph_t *glyph = find_glyph(code);
        if (!glyph)
            continue;
        if (x + glyph->advance * scale > 762)
            break;
        for (int r = 0; r < 24; ++r)
            for (int c = 0; c < 24; ++c)
                if (glyph->rows[r] & (1u << c))
                    rect(p, x + c * scale, y + r * scale, scale, scale, white);
        x += glyph->advance * scale;
    }
}

static int stats_open, menu_open, confirm_reset;
static sticky_cards_status_t status = {.battery = -1};

static void line(uint8_t *p, int x, int y, int tx, int ty, int white)
{
    int dx = tx > x ? tx - x : x - tx;
    int dy = ty > y ? ty - y : y - ty;
    int sx = x < tx ? 1 : -1, sy = y < ty ? 1 : -1;
    int error = dx - dy;
    for (;;) {
        rect(p, x, y, 2, 2, white);
        if (x == tx && y == ty)
            return;
        int step = 2 * error;
        if (step > -dy) { error -= dy; x += sx; }
        if (step < dx) { error += dx; y += sy; }
    }
}

static void format_count(char *out, unsigned count, unsigned total)
{
    char digits[4];
    for (int i = 3; i >= 0; --i) {
        digits[i] = '0' + count % 10;
        count /= 10;
    }
    for (unsigned i = 0; i < 4; ++i)
        *out++ = digits[i];
    *out++ = '/';
    for (int i = 3; i >= 0; --i) {
        out[i] = '0' + total % 10;
        total /= 10;
    }
    out[4] = 0;
}

static void header(uint8_t *p)
{
    if (stats_open || menu_open) {
        line(p, 50, 18, 42, 26, 0);
        line(p, 42, 26, 50, 34, 0);
        text(p, 62, 15, "返回", 1, 0);
    } else {
        for (int y = 18; y <= 34; y += 8)
            rect(p, 38, y, 22, 2, 0);
        text(p, 75, 15, names[deck], 1, 0);
        rect(p, 218, 29, 3, 7, 0);
        rect(p, 225, 23, 3, 13, 0);
        rect(p, 232, 17, 3, 19, 0);
    }
    rect(p, 629, 17, 24, 14, 0);
    rect(p, 653, 21, 3, 6, 0);
    rect(p, 631, 19, 20, 10, 1);
    if (status.battery >= 0) {
        unsigned charge = (unsigned)status.battery;
        rect(p, 631, 19, charge / 5, 10, 0);
        char percent[] = "000%";
        percent[0] = '0' + charge / 100;
        percent[1] = '0' + charge / 10 % 10;
        percent[2] = '0' + charge % 10;
        text(p, 663, 13, percent + (charge < 100), 1, 0);
    } else {
        text(p, 663, 13, "--", 1, 0);
    }
    line(p, 721, 20, 730, 15, 0);
    line(p, 730, 15, 739, 20, 0);
    line(p, 725, 24, 730, 21, 0);
    line(p, 730, 21, 735, 24, 0);
    rect(p, 729, 27, 3, 3, 0);
    if (!status.wifi)
        line(p, 720, 31, 740, 13, 0);
    line(p, 754, 14, 754, 31, 0);
    line(p, 754, 14, 760, 19, 0);
    line(p, 760, 19, 749, 28, 0);
    line(p, 749, 17, 760, 26, 0);
    line(p, 760, 26, 754, 31, 0);
    if (!status.ble)
        line(p, 746, 32, 763, 12, 0);
    rect(p, 38, 52, 724, 2, 0);
}

static unsigned count_on(const sticky_deck_progress_t *record, uint32_t day)
{
    if (!day || day > record->day || record->day - day >= 7)
        return 0;
    return record->days[day % 7];
}

static void record_review(void)
{
    sticky_deck_progress_t *record = &progress.decks[deck];
    unsigned index = current[deck] / 8;
    unsigned bit = 1u << (current[deck] % 8);
    unsigned dirty = 0;
    if (!(record->seen[index] & bit)) {
        record->seen[index] |= bit;
        ++record->total;
        dirty = 1;
    }
    if (progress.day && progress.day >= record->day) {
        if (progress.day != record->day) {
            uint32_t first = progress.day - record->day < 7 ? record->day + 1 : progress.day - 6;
            for (uint32_t day = first; day <= progress.day; ++day)
                record->days[day % 7] = 0;
            memset(record->today, 0, sizeof record->today);
            record->day = progress.day;
            dirty = 1;
        }
        if (!(record->today[index] & bit)) {
            record->today[index] |= bit;
            ++record->days[progress.day % 7];
            dirty = 1;
        }
    }
    if (dirty && progress.dirty)
        *progress.dirty |= (uint8_t)(1u << deck);
}

static void draw_stats(uint8_t *p)
{
    const sticky_deck_progress_t *record = &progress.decks[deck];
    text(p, 38, 132, "近七天翻看", 1, 0);
    text(p, 512, 132, "完成比例", 1, 0);
    int demo = !record->total && !record->demo_hidden;
    if (demo)
        text(p, 355, 132, "示例", 1, 0);
    if (demo || (progress.day >= 7 && progress.day >= record->day)) {
        static const unsigned example[] = {8, 15, 6, 28, 19, 31, 14};
        unsigned counts[7], peak = 1;
        for (unsigned i = 0; i < 7; ++i) {
            counts[i] = demo ? example[i] : count_on(record, progress.day - 6 + i);
            if (counts[i] > peak)
                peak = counts[i];
        }
        line(p, 40, 350, 445, 350, 0);
        line(p, 40, 172, 40, 350, 0);
        int previous_y = 350;
        for (unsigned i = 0; i < 7; ++i) {
            int x = 58 + 62 * i, y = 350 - counts[i] * 150 / peak;
            if (i)
                line(p, x - 62, previous_y, x, y, 0);
            rect(p, x - 3, y - 3, 7, 7, 0);
            previous_y = y;
        }
        text(p, 392, 365, "今日", 1, 0);
        char today[10];
        format_count(today, counts[6], deck_size());
        today[4] = 0;
        text(p, 375, 389, today, 1, 0);
    } else {
        text(p, 40, 230, "等待校时", 1, 0);
    }

    static const int vx[] = {0, 50, 87, 100, 87, 50, 0, -50, -87, -100, -87, -50, 0};
    static const int vy[] = {-100, -87, -50, 0, 50, 87, 100, 87, 50, 0, -50, -87, -100};
    unsigned completed = demo ? deck_size() / 5 : record->total;
    unsigned fraction = completed * 1200 / deck_size();
    unsigned sectors = fraction / 100, tail = fraction % 100;
    for (int py = -75; py <= 75; ++py) {
        for (int px = -75; px <= 75; ++px) {
            int distance = px * px + py * py;
            if (distance > 5625)
                continue;
            int fill = distance >= 5329;
            for (unsigned sector = 0; !fill && sector < 12; ++sector) {
                if (sector > sectors || (sector == sectors && !tail))
                    break;
                int ex = vx[sector + 1], ey = vy[sector + 1];
                if (sector == sectors) {
                    ex = vx[sector] * (100 - (int)tail) + ex * (int)tail;
                    ey = vy[sector] * (100 - (int)tail) + ey * (int)tail;
                }
                fill = vx[sector] * py - vy[sector] * px >= 0 && px * ey - py * ex >= 0;
            }
            if (fill)
                rect(p, 622 + px, 255 + py, 1, 1, 0);
        }
    }
    unsigned tenths = completed * 1000 / deck_size();
    char percent[] = "000.0%";
    percent[0] += tenths / 1000;
    percent[1] += tenths / 100 % 10;
    percent[2] += tenths / 10 % 10;
    percent[4] += tenths % 10;
    rect(p, 573, 239, 101, 30, 1);
    text(p, 582, 242, percent + (tenths < 1000) + (tenths < 100), 1, 0);
    char total[10];
    format_count(total, completed, deck_size());
    text(p, 560, 345, total, 1, 0);
    if (demo)
        text(p, 601, 371, "示例", 1, 0);
    text(p, 520, 429, "清除学习进度", 1, 0);
}

static unsigned text_width(const char *value)
{
    const unsigned char *cursor = (const unsigned char *)value;
    unsigned width = 0;
    while (*cursor) {
        const sticky_glyph_t *glyph = find_glyph(next_code(&cursor));
        if (glyph)
            width += glyph->advance;
    }
    return width;
}

static void centered(uint8_t *p, int y, const char *value, unsigned max_scale)
{
    unsigned width = text_width(value);
    unsigned scale = width ? 716 / width : 1;
    if (scale > max_scale)
        scale = max_scale;
    if (!scale)
        scale = 1;
    int x = width * scale < 716 ? (800 - (int)(width * scale)) / 2 : 42;
    text(p, x, y, value, scale, 0);
}

static void card_controls(uint8_t *p)
{
    rect(p, 38, 398, 724, 1, 0);
    line(p, 145, 422, 133, 435, 0);
    line(p, 133, 435, 145, 448, 0);
    line(p, 655, 422, 667, 435, 0);
    line(p, 667, 435, 655, 448, 0);
    rect(p, 355, 411, 90, 49, 0);
    line(p, 383, 435, 392, 427, 1);
    line(p, 392, 427, 408, 427, 1);
    line(p, 408, 427, 417, 435, 1);
    line(p, 417, 435, 408, 443, 1);
    line(p, 408, 443, 392, 443, 1);
    line(p, 392, 443, 383, 435, 1);
    rect(p, 398, 433, 5, 5, 1);
    if (revealed)
        line(p, 385, 449, 415, 421, 1);
}

static void render(uint8_t *p)
{
    const char *const *card = cards[deck * CARDS_PER_DECK + (vocab ? 0 : current[deck])];
    const char *loaded[4];
    if (vocab) {
        unsigned index = current[deck];
        for (unsigned i = 0; i < deck; ++i)
            index += vocab->counts[i];
        const uint8_t *base = (const uint8_t *)vocab;
        const uint32_t *entry = (const uint32_t *)(base + vocab->entries) + 4 * index;
        for (unsigned i = 0; i < 4; ++i)
            loaded[i] = (const char *)base + entry[i];
        card = loaded;
    }
    memset(p, 0xff, STRIDE * STICKY_HEIGHT);
    header(p);
    if (menu_open) {
        for (unsigned i = 0; i < 4; ++i) {
            int y = 74 + 89 * i;
            if (i == deck)
                rect(p, 38, y, 724, 68, 0);
            text(p, 62, y + 13, names[i], 2, i == deck);
            line(p, 722, y + 24, 733, y + 34, i == deck);
            line(p, 733, y + 34, 722, y + 44, i == deck);
        }
        return;
    }
    if (stats_open) {
        text(p, 38, 76, names[deck], 1, 0);
        if (confirm_reset) {
            text(p, 90, 165, "清除此词库的学习进度？", 2, 0);
            text(p, 130, 368, "取消", 2, 0);
            rect(p, 490, 352, 220, 70, 0);
            text(p, 540, 368, "确认清除", 1, 1);
        } else {
            draw_stats(p);
        }
        return;
    }
    char index[10];
    format_count(index, current[deck] + 1, deck_size());
    text(p, 638, 68, index, 1, 0);
    centered(p, revealed ? 86 : 100, card[0], revealed ? 7 : 10);
    centered(p, revealed ? 251 : 322, card[3], 2);
    if (revealed) {
        centered(p, 304, card[1], 2);
        centered(p, 360, card[2], 1);
    }
    card_controls(p);
}

int main(int operation, char **args)
{
    if (operation == STICKY_DESCRIBE) {
        *(uint32_t *)args[0] = STICKY_CARDS_ABI;
        return 0;
    }
    if (operation == STICKY_VOCAB) {
        vocab = (const sticky_vocab_t *)args[0];
        return 0;
    }
    if (operation == STICKY_PROGRESS) {
        progress = *(sticky_cards_progress_t *)args[0];
        return 0;
    }
    if (operation == STICKY_STATUS) {
        status = *(sticky_cards_status_t *)args[0];
        return 0;
    }
    sticky_cards_frame_t *frame = (sticky_cards_frame_t *)args[0];
    if (operation == STICKY_START) {
        render(frame->mono);
        frame->changed = 1;
        return 0;
    }
    if (operation != STICKY_INPUT)
        return -1;
    unsigned action = frame->input;
    if (action == STICKY_TOUCH) {
        if (stats_open && confirm_reset) {
            if (frame->y >= 352 && frame->y < 422 && frame->x >= 490 && frame->x < 710) {
                sticky_deck_progress_t *record = &progress.decks[deck];
                memset(record, 0, sizeof *record);
                record->demo_hidden = 1;
                if (progress.dirty)
                    *progress.dirty |= (uint8_t)(1u << deck);
            } else if (!(frame->y < 52 && frame->x < 190) &&
                       !(frame->y >= 352 && frame->y < 422 && frame->x >= 90 && frame->x < 270)) {
                return 1;
            }
            confirm_reset = 0;
            render(frame->mono);
            frame->changed = 1;
            return 0;
        }
        if (stats_open && frame->x >= 500 && frame->y >= 416 && frame->y < 471) {
            confirm_reset = 1;
            render(frame->mono);
            frame->changed = 1;
            return 0;
        }
        if (frame->y < 52 && frame->x < 190) {
            if (stats_open)
                stats_open = 0;
            else
                menu_open = !menu_open;
            render(frame->mono);
            frame->changed = 1;
            return 0;
        }
        if (!menu_open && !stats_open && frame->y < 52 &&
            frame->x >= 196 && frame->x <= 260) {
            stats_open = 1;
            render(frame->mono);
            frame->changed = 1;
            return 0;
        }
        if (menu_open && frame->x >= 38 && frame->x < 762 &&
            frame->y >= 74 && frame->y < 430 && (frame->y - 74) % 89 < 68) {
            deck = (frame->y - 74) / 89;
            menu_open = 0;
            revealed = 0;
            render(frame->mono);
            frame->changed = 1;
            return 0;
        }
        if (frame->y >= 395)
            action = frame->x < 240 ? STICKY_PREVIOUS : frame->x > 560 ? STICKY_NEXT : STICKY_REVEAL;
        else if (frame->y > 117)
            action = STICKY_REVEAL;
    }
    if (stats_open || menu_open)
        return 1;
    switch (action) {
    case STICKY_PREVIOUS: current[deck] = (current[deck] + deck_size() - 1) % deck_size(); revealed = 0; break;
    case STICKY_NEXT: current[deck] = (current[deck] + 1) % deck_size(); revealed = 0; break;
    case STICKY_REVEAL:
        revealed = !revealed;
        if (revealed)
            record_review();
        break;
    case STICKY_DECK: deck = (deck + 1) % 4; revealed = 0; break;
    default: return 1;
    }
    render(frame->mono);
    frame->changed = 1;
    return 0;
}
