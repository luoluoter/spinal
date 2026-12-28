#include "sticky_apps.h"
#include "sticky_board.h"
#include "sticky_cards_abi.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "app_runtime.h"
#include "body_elf_slot.h"
#include "esp_app_desc.h"
#include "esp_elf.h"
#include "esp_heap_caps.h"
#include "esp_random.h"
#include "esp_partition.h"
#include "esp_rom_crc.h"
#include "nvs.h"

static uint8_t *image;
static esp_elf_t module;
static bool running, transfer;
static unsigned updates;
static uint32_t boot, generation;

static sticky_deck_progress_t study[4];
static uint32_t vocabulary_id;
static uint8_t study_dirty;

static void progress_key(char key[16], unsigned deck)
{
    snprintf(key, 16, "p2_%08lx_%u", (unsigned long)vocabulary_id, deck);
}

static void load_progress(void)
{
    memset(study, 0, sizeof study);
    study_dirty = 0;
    nvs_handle_t nvs;
    if (nvs_open("sticky_study", NVS_READONLY, &nvs) != ESP_OK)
        return;
    for (unsigned i = 0; i < 4; ++i) {
        char key[16];
        progress_key(key, i);
        size_t size = sizeof study[i];
        if (nvs_get_blob(nvs, key, &study[i], &size) != ESP_OK || size != sizeof study[i])
            memset(&study[i], 0, sizeof study[i]);
    }
    nvs_close(nvs);
}

static void save_progress(void)
{
    if (!study_dirty)
        return;
    nvs_handle_t nvs;
    if (nvs_open("sticky_study", NVS_READWRITE, &nvs) != ESP_OK)
        return;
    uint8_t written = 0;
    for (unsigned i = 0; i < 4; ++i) {
        if (!(study_dirty & (1u << i)))
            continue;
        char key[16];
        progress_key(key, i);
        if (nvs_set_blob(nvs, key, &study[i], sizeof study[i]) == ESP_OK)
            written |= 1u << i;
    }
    if (nvs_commit(nvs) == ESP_OK)
        study_dirty &= ~written;
    nvs_close(nvs);
}

static void update_progress(void)
{
    sticky_cards_progress_t value = {
        .decks = study, .day = sticky_local_day(), .dirty = &study_dirty,
    };
    char *args[] = {(char *)&value, NULL};
    esp_elf_request(&module, 0, STICKY_PROGRESS, args);
}

static bool supports(uint8_t app) { return app == STICKY_CARDS_APP; }

static bool load(esp_elf_t *target, uint8_t *bytes, size_t size)
{
    uint32_t abi = 0;
    char *args[] = {(char *)&abi, NULL};
    if (esp_elf_init(target))
        return false;
    if (!esp_elf_relocate(target, bytes, size) &&
        !esp_elf_request(target, 0, STICKY_DESCRIBE, args) && abi == STICKY_CARDS_ABI)
        return true;
    esp_elf_deinit(target);
    return false;
}

static bool validate(uint8_t app, uint8_t *bytes, size_t size)
{
    esp_elf_t probe;
    if (!supports(app) || !load(&probe, bytes, size))
        return false;
    esp_elf_deinit(&probe);
    return true;
}

void sticky_apps_init(void)
{
    static const body_elf_policy_t policy = {
        .supports = supports, .validate = validate, .limit = 65536,
    };
    boot = esp_random();
    image = heap_caps_malloc(48000, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    body_elf_slot_init(&policy);
    body_elf_signed_owner_enable(boot, &generation);
}

bool sticky_app_active(void) { return running; }

static bool available(void *ctx, uint8_t id)
{
    (void)ctx;
    return image && body_elf_slot_present(id);
}

static void publish_hardware_status(void)
{
    // Sticky currently has one USB control link. Neither radio is connected.
    sticky_cards_status_t status = {.battery = sticky_battery_percent()};
    char *args[] = {(char *)&status, NULL};
    esp_elf_request(&module, 0, STICKY_STATUS, args);
}

static const sticky_vocab_t *map_vocabulary(void)
{
    static const sticky_vocab_t *mapped;
    if (mapped)
        return mapped;
    const esp_partition_t *partition =
        esp_partition_find_first(ESP_PARTITION_TYPE_DATA, 0x40, "vocabulary");
    sticky_vocab_t header;
    if (!partition || esp_partition_read(partition, 0, &header, sizeof header) != ESP_OK ||
        header.magic != STICKY_VOCAB_MAGIC || header.size > partition->size ||
        header.glyph_count > 65536 ||
        header.entries != sizeof header + header.glyph_count * sizeof(sticky_glyph_t))
        return NULL;
    unsigned total = 0;
    for (unsigned i = 0; i < 4; ++i) {
        if (!header.counts[i] || header.counts[i] > 8192)
            return NULL;
        total += header.counts[i];
    }
    size_t strings = header.entries + total * 4 * sizeof(uint32_t);
    if (strings >= header.size)
        return NULL;
    const void *data;
    esp_partition_mmap_handle_t handle;
    if (esp_partition_mmap(partition, 0, header.size, ESP_PARTITION_MMAP_DATA, &data, &handle) != ESP_OK)
        return NULL;
    const uint32_t *entries = (const uint32_t *)((const uint8_t *)data + header.entries);
    for (unsigned i = 0; i < total * 4; ++i) {
        uint32_t offset = entries[i];
        if (offset < strings || offset >= header.size ||
            !memchr((const uint8_t *)data + offset, 0, header.size - offset)) {
            esp_partition_munmap(handle);
            return NULL;
        }
    }
    vocabulary_id = esp_rom_crc32_le(0, data, header.size);
    mapped = data;
    return mapped;
}

bool sticky_vocabulary_counts(uint32_t counts[4])
{
    const sticky_vocab_t *vocabulary = map_vocabulary();
    if (!vocabulary)
        return false;
    memcpy(counts, vocabulary->counts, sizeof vocabulary->counts);
    return true;
}

static bool start(void *ctx, uint8_t id)
{
    (void)ctx;
    uint8_t *bytes;
    size_t size;
    if (!body_elf_slot_read(id, &bytes, &size))
        return false;
    bool ok = load(&module, bytes, size);
    free(bytes);
    if (!ok)
        return false;
    const sticky_vocab_t *vocabulary = map_vocabulary();
    char *data_args[] = {(char *)vocabulary, NULL};
    esp_elf_request(&module, 0, STICKY_VOCAB, data_args);
    load_progress();
    update_progress();
    publish_hardware_status();
    sticky_cards_frame_t view = {.mono = image};
    char *args[] = {(char *)&view, NULL};
    if (esp_elf_request(&module, 0, STICKY_START, args)) {
        esp_elf_deinit(&module);
        return false;
    }
    updates = 0;
    sticky_submit(image, true, 0);
    return true;
}

static void stop(void *ctx, uint8_t app)
{
    (void)ctx;
    (void)app;
    save_progress();
    esp_elf_deinit(&module);
    sticky_restore_host();
}

static void publish(void *ctx, uint8_t id)
{
    (void)ctx;
    running = id != 0;
    generation++;
}

static enum body_app_result activate(uint8_t next)
{
    static const body_app_lifecycle_t lifecycle = {
        .available = available, .start = start, .stop = stop, .publish = publish,
    };
    return body_app_switch(&lifecycle, NULL, running ? STICKY_CARDS_APP : 0, next);
}

bool sticky_app_autostart(void)
{
    return activate(STICKY_CARDS_APP) == BODY_APP_APPLIED;
}

void sticky_app_input(uint8_t input, uint16_t x, uint16_t y)
{
    if (!running)
        return;
    publish_hardware_status();
    update_progress();
    sticky_cards_frame_t view = {.mono = image, .input = input, .x = x, .y = y};
    char *args[] = {(char *)&view, NULL};
    int result = esp_elf_request(&module, 0, STICKY_INPUT, args);
    save_progress();
    if (result < 0)
        activate(0);
    else if (view.changed)
        sticky_submit(image, (++updates % 12) == 0, 0);
}

void sticky_app_disconnect(void)
{
    if (transfer)
        body_elf_slot_install(BODY_APP_ABORT, STICKY_CARDS_APP, NULL, 0);
    transfer = false;
}

int sticky_app_command(const body_session_cfg_t *session, const body_frame_t *frame)
{
    if (frame->length < 15)
        return 0;
    const uint8_t *p = frame->payload;
    unsigned op = p[1], id = p[14], size = frame->length - 15;
    uint32_t expected_boot, expected_generation;
    memcpy(&expected_boot, p + 6, 4);
    memcpy(&expected_generation, p + 10, 4);
    if (op == 9 && !size) {
        uint8_t out[42];
        memcpy(out, p, 6);
        memcpy(out + 6, &boot, 4);
        memcpy(out + 10, esp_app_get_description()->app_elf_sha256, 32);
        return body_session_send(session, BODY_FTYPE_EVENT, out, sizeof out);
    }
    if (op == BODY_APP_TRUST_STATUS && !size) {
        uint8_t out[47];
        memcpy(out, p, 6);
        body_elf_slot_trust_status(out + 6);
        out[46] = body_elf_owned();
        return body_session_send(session, BODY_FTYPE_EVENT, out, p[14] == 0xfe ? 47 : 46);
    }
    enum body_app_result result = BODY_APP_UNSUPPORTED;
    if ((op == BODY_APP_LIST || op == BODY_APP_STATUS) && !size) {
        result = BODY_APP_APPLIED;
    } else if (expected_boot != boot || expected_generation != generation) {
        result = BODY_APP_STALE;
    } else if (op == BODY_APP_TRUST_UPDATE) {
        if (transfer) {
            result = BODY_APP_BUSY;
        } else if (body_elf_slot_trust_update(boot, generation, p + 15, size)) {
            if (running && !body_elf_slot_present(STICKY_CARDS_APP))
                activate(0);
            generation++;
            result = BODY_APP_APPLIED;
        } else {
            result = BODY_APP_DENIED;
        }
    } else if (supports(id) && (op == BODY_APP_ACTIVATE || op == BODY_APP_RELEASE) && !size) {
        result = transfer ? BODY_APP_BUSY : activate(op == BODY_APP_ACTIVATE ? id : 0);
    } else if (supports(id) && op >= BODY_APP_BEGIN && op <= BODY_APP_ABORT &&
               (op <= BODY_APP_APPEND || !size)) {
        if (op == BODY_APP_BEGIN && transfer) {
            result = BODY_APP_BUSY;
        } else if (op != BODY_APP_BEGIN && !transfer) {
            result = BODY_APP_STALE;
        } else {
            result = body_elf_slot_command(op, id, p + 15, size, running ? STICKY_CARDS_APP : 0);
            bool ok = result == BODY_APP_APPLIED;
            if (ok && op == BODY_APP_BEGIN)
                transfer = true;
            if (!ok || op == BODY_APP_COMMIT || op == BODY_APP_ABORT)
                sticky_app_disconnect();
            if (ok && op == BODY_APP_COMMIT)
                generation++;
        }
    }
    uint8_t out[19];
    memcpy(out, p, 6);
    out[6] = result;
    memcpy(out + 7, &boot, 4);
    memcpy(out + 11, &generation, 4);
    out[15] = running ? STICKY_CARDS_APP : 0;
    out[17] = body_elf_slot_present(STICKY_CARDS_APP) ? 1 : 0;
    out[16] = 1 | (out[17] << 3);
    out[18] = 7;
    return body_session_send(session, BODY_FTYPE_EVENT, out, sizeof out);
}
