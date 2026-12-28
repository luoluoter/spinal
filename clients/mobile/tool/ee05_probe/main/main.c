#include "esp_elf.h"
#include "esp_heap_caps.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
extern const unsigned char program[] asm("_binary_sample_elf_start");
extern const unsigned char end[] asm("_binary_sample_elf_end");
extern int linked(int operation, char **args);
void app_main(void) {
    esp_elf_t elf;
    printf("TEST START\n");
    assert(!esp_elf_init(&elf));
    unsigned char *buf = malloc(end - program);
    assert(buf);
    memcpy(buf, program, end - program);
    assert(!esp_elf_relocate(&elf, buf, end - program));
    uint32_t abi = 0;
    char *args[] = {(char *)&abi, NULL};
    assert(!esp_elf_request(&elf, 0, 0, args));
    printf("ABI %lx\n", (unsigned long)abi);
    assert(abi == 0x45453036);
    uint16_t *p = heap_caps_calloc(384002, 2, MALLOC_CAP_SPIRAM);
    assert(p);
    struct {
        uint16_t *pixels;
        uint32_t w, h;
    } canvas = {p + 1, 800, 480};
    args[0] = (char *)&canvas;
    assert(!esp_elf_request(&elf, 0, 1, args));
    assert(!p[0] && !p[384001]);
    uint32_t hash = 2166136261;
    for (int i = 1; i <= 384000; i++)
        hash = (hash ^ p[i]) * 16777619;
    printf("PIXEL HASH %08lx\n", (unsigned long)hash);
#ifdef INK_COMPANION
    assert(hash == 0x4c223b45);
#else
    assert(hash == 0x8c362785);
#endif
    memset(p + 1, 0, 384000 * sizeof(*p));
    assert(!linked(1, args));
    assert(!p[0] && !p[384001]);
    uint32_t other = 2166136261;
    for (int i = 1; i <= 384000; i++)
        other = (other ^ p[i]) * 16777619;
    printf("IROM HASH %08lx\n", (unsigned long)other);
    assert(other == hash);
    args[0] = NULL;
    assert(!esp_elf_request(&elf, 0, 2, args));
    esp_elf_deinit(&elf);
    free(buf);
    free(p);
    puts("TEST PASS");
}
