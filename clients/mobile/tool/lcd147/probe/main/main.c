#include "esp_elf.h"
#include "time_stop_abi.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern const unsigned char program[] asm("_binary_sample_elf_start");
extern const unsigned char end[] asm("_binary_sample_elf_end");
static int count;
static const int expected[][5] = {
    {0, 0, 320, 172, 0x08c4}, {34, 26, 252, 120, 0x5777}, {38, 30, 244, 112, 0x08c4},
    {96, 56, 28, 32, 0x5777}, {196, 56, 28, 32, 0x5777}, {126, 110, 68, 8, 0xfdcc},
};

static void fill(void *canvas, int x, int y, int w, int h, uint16_t color) {
    assert(canvas == &count && count < 6);
    const int *tile = expected[count++];
    assert(tile[0] == x && tile[1] == y && tile[2] == w && tile[3] == h && tile[4] == color);
}

static void flush(void *canvas) {
    assert(canvas == &count && count == 6);
    count++;
}

void app_main(void) {
    esp_elf_t elf;
    assert(!esp_elf_init(&elf));
    unsigned char *image = malloc(end - program);
    assert(image);
    memcpy(image, program, end - program);
    assert(!esp_elf_relocate(&elf, image, end - program));
    uint32_t abi = 0;
    char *args[] = {(char *)&abi, NULL};
    assert(!esp_elf_request(&elf, 0, TIME_STOP_DESCRIBE, args));
    assert(abi == TIME_STOP_ABI);
    time_stop_io_t io = {.canvas = &count, .fill = fill, .flush = flush};
    args[0] = (char *)&io;
    for (int op = TIME_STOP_START; op <= TIME_STOP_REFRESH; ++op) {
        count = 0;
        assert(!esp_elf_request(&elf, 0, op, args));
        assert(count == 7);
    }
    esp_elf_deinit(&elf);
    free(image);
    puts("LCD147 PANEL PASS");
}
