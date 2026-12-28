static bool supported(uint8_t a) {
    return a > 0;
}
static bool valid(uint8_t a, uint8_t *d, size_t n) {
    return n > 52;
}
static void check_board(uint8_t app, uint8_t *own, size_t own_size, uint8_t *once,
                        size_t once_size) {
    body_elf_policy_t cfg = {.supports = supported, .validate = valid, .separate_apps = app != 48};
    memset(sizes, 0, sizeof sizes);
    body_elf_slot_init(&cfg);
    uint32_t generation = 7;
    // Physical-only firmware must reject remote enrollment even with an admin signature.
    assert(!body_elf_slot_trust_update(42, generation, bind_data, sizeof bind_data));
    body_elf_signed_owner_enable(42, &generation);
    assert(!body_elf_slot_trust_update(43, generation, bind_data, sizeof bind_data));
    bind_data[sizeof bind_data - 1] ^= 1;
    assert(!body_elf_slot_trust_update(42, generation, bind_data, sizeof bind_data));
    bind_data[sizeof bind_data - 1] ^= 1;
    assert(body_elf_slot_trust_update(42, generation, bind_data, sizeof bind_data));
    assert(!body_elf_slot_trust_update(42, generation, bind_data, sizeof bind_data));
    generation++;
    assert(body_elf_owned());
    assert(body_elf_slot_command(BODY_APP_BEGIN, app, own, own_size, app) == BODY_APP_BUSY);
    assert(body_elf_slot_command(BODY_APP_BEGIN, app, own, own_size, 0) == BODY_APP_APPLIED);
    assert(body_elf_slot_command(BODY_APP_BEGIN, app, own, own_size, 0) == BODY_APP_BUSY);
    assert(body_elf_slot_command(BODY_APP_ABORT, app + 1, NULL, 0, 0) == BODY_APP_STALE);
    assert(body_elf_slot_command(BODY_APP_APPEND, app, elf1, sizeof elf1, 0) == BODY_APP_APPLIED);
    assert(body_elf_slot_command(BODY_APP_COMMIT, app, NULL, 0, 0) == BODY_APP_APPLIED);
    assert(body_elf_slot_command(BODY_APP_COMMIT, app, NULL, 0, 0) == BODY_APP_STALE);
    assert(body_elf_slot_command(BODY_APP_BEGIN, app, own, own_size, 0) == BODY_APP_ALREADY_INSTALLED);
    assert(body_elf_slot_command(BODY_APP_BEGIN, app, once, once_size, 0) == BODY_APP_BAD_SIGNATURE);
    generation++;
    assert(body_elf_slot_begin(app + 1, once, once_size) == BODY_APP_BAD_SIGNATURE);
    once[8] ^= 1;
    assert(body_elf_slot_begin(app, once, once_size) == BODY_APP_BAD_SIGNATURE);
    once[8] ^= 1;
    assert(body_elf_slot_begin(app, once, once_size) == BODY_APP_APPLIED);
    assert(body_elf_slot_install(BODY_APP_APPEND, app, elf2, sizeof elf2));
    assert(body_elf_slot_install(BODY_APP_COMMIT, app, NULL, 0));
    generation++;
    assert(body_elf_slot_present(app));
    assert(body_elf_slot_command(BODY_APP_BEGIN, app, own, own_size, 0) == BODY_APP_OLDER_RELEASE);
    assert(body_elf_slot_begin(app, once, once_size) != BODY_APP_APPLIED);
    assert(body_elf_slot_trust_update(42, generation, unbind_data, sizeof unbind_data));
    body_elf_slot_init(&cfg);
    body_elf_signed_owner_enable(42, &generation);
    assert(!body_elf_owned() && !body_elf_slot_present(app));
    generation = 7;
    assert(!body_elf_slot_trust_update(42, generation, bind_data, sizeof bind_data));
}

int main() {
    body_elf_policy_t cfg = {.supports = supported, .validate = valid, .separate_apps = true};
    body_elf_slot_init(&cfg);
    assert(!body_elf_owned());
    assert(body_elf_owner_check(34, publisher1, manifest1, sizeof manifest1));
    assert(!body_elf_owner_check(34, publisher2, manifest1, sizeof manifest1));
    assert(body_elf_owner_change(publisher1));
    assert(!body_elf_owner_change(publisher2));
    body_elf_slot_init(&cfg);
    assert(body_elf_owned());
    assert(body_elf_slot_begin(34, manifest1, sizeof manifest1) == BODY_APP_APPLIED);
    assert(body_elf_slot_install(BODY_APP_APPEND, 34, elf1, sizeof elf1));
    assert(body_elf_slot_install(BODY_APP_COMMIT, 34, NULL, 0));
    assert(body_elf_slot_matches_manifest(34, manifest1, sizeof manifest1));
    assert(body_elf_slot_begin(34, manifest2, sizeof manifest2) == BODY_APP_BAD_SIGNATURE);
    assert(body_elf_guest_begin(34, publisher2, manifest2, sizeof manifest2) == BODY_APP_APPLIED);
    assert(body_elf_slot_install(BODY_APP_APPEND, 34, elf2, sizeof elf2));
    assert(body_elf_slot_install(BODY_APP_COMMIT, 34, NULL, 0));
    assert(body_elf_slot_present(34));
    assert(body_elf_owner_change(NULL));
    body_elf_slot_init(&cfg);
    assert(!body_elf_owned() && !body_elf_slot_present(34));
    assert(body_elf_owner_change(publisher2));
    assert(!body_elf_slot_present(34));
    assert(body_elf_slot_begin(34, manifest1, sizeof manifest1) == BODY_APP_BAD_SIGNATURE);
#include "boards.h"
    puts("PASS owned, guest, persisted revoke, rebind, old signer rejected");
}
