#ifndef STICKY_CARDS_ABI_H
#define STICKY_CARDS_ABI_H

#include <stdint.h>

#define STICKY_CARDS_APP 48
#define STICKY_CARDS_ABI 0x53544331u
#define STICKY_WIDTH 800
#define STICKY_HEIGHT 480

enum sticky_cards_operation { STICKY_DESCRIBE, STICKY_START, STICKY_INPUT, STICKY_STATUS, STICKY_VOCAB, STICKY_PROGRESS };
enum sticky_cards_input { STICKY_NONE, STICKY_PREVIOUS, STICKY_NEXT, STICKY_REVEAL, STICKY_DECK, STICKY_TOUCH };

#define STICKY_VOCAB_MAGIC 0x31564b53u

typedef struct {
    uint32_t magic, size, glyph_count, entries;
    uint32_t counts[4];
} sticky_vocab_t;

typedef struct {
    uint16_t code;
    uint8_t advance;
    uint32_t rows[24];
} sticky_glyph_t;

typedef struct {
    uint32_t day;
    uint16_t days[7], total;
    uint8_t demo_hidden;
    uint8_t seen[1024], today[1024];
} sticky_deck_progress_t;

typedef struct {
    sticky_deck_progress_t *decks;
    uint32_t day;
    uint8_t *dirty;
} sticky_cards_progress_t;

typedef struct {
    int8_t battery;
    uint8_t wifi, ble;
} sticky_cards_status_t;

typedef struct {
    uint8_t *mono;
    uint16_t x, y;
    uint8_t input, changed;
} sticky_cards_frame_t;

#endif
