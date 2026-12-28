#ifndef BODY_ELF_SLOT_H
#define BODY_ELF_SLOT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "app_runtime.h"

typedef struct {
    bool (*supports)(uint8_t app);
    bool separate_apps;
    uint8_t legacy_app;
    bool (*validate)(uint8_t app, uint8_t *image, size_t size);
    size_t limit; /* 单个 ELF 的字节上限;0 沿用旧值 */
    const char *directory; /* Optional filesystem for independent applications. */
    bool (*storage_space)(size_t *total, size_t *used, bool initialize);
} body_elf_policy_t;

/* Zero is the device status page. Missing storage means no preference yet. */
bool body_elf_boot_app_read(uint8_t *app);
bool body_elf_boot_app_write(uint8_t app);

void body_elf_slot_init(const body_elf_policy_t *configuration);
uint8_t body_elf_slot_current(void);
uint32_t body_elf_slot_release(void);
uint32_t body_elf_slot_app_release(uint8_t app);
bool body_elf_slot_present(uint8_t app);
bool body_elf_slot_remove(uint8_t app);
size_t body_elf_slot_size(uint8_t app);
bool body_elf_slot_read(uint8_t app, uint8_t **image, size_t *size);
/* Independent slots only. Keep the release floor after freeing the ELF bytes. */
bool body_elf_slot_remove_independent(uint8_t app);
bool body_elf_slot_matches_manifest(uint8_t app, const uint8_t *data, size_t size);
enum body_app_result body_elf_slot_begin(uint8_t app, const uint8_t *data, size_t size);
/* Board checks session, revision and hardware locks first. Only APPLIED
 * opens a transfer. ALREADY_INSTALLED reports content, never a new grant. */
enum body_app_result body_elf_slot_command(unsigned op, uint8_t app, const uint8_t *data,
                                           size_t size, uint8_t active);
bool body_elf_slot_install(unsigned op, uint8_t app, const uint8_t *data, size_t size);

/* Trust applies only to signed ELF, never to base firmware updates. */
void body_elf_slot_trust_status(uint8_t out[40]);
bool body_elf_slot_trust_update(uint32_t boot, uint32_t generation, const uint8_t *data, size_t size);

/* Opt in once after initialization. The counter lives for the lifetime of the app manager. */
void body_elf_signed_owner_enable(uint32_t boot, const uint32_t *generation);
/* Local board handlers must require physical consent before calling owner_change. */
bool body_elf_owned(void);
bool body_elf_owner_change(const uint8_t *key);
bool body_elf_owner_check(uint8_t app, const uint8_t *key, const uint8_t *manifest, size_t size);
enum body_app_result body_elf_guest_begin(uint8_t app, const uint8_t *key,
                                          const uint8_t *manifest, size_t size);
#endif
