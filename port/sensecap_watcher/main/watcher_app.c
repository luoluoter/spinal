#include "watcher_app.h"

#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

#include "app_runtime.h"
#include "body_elf_slot.h"
#include "esp_app_desc.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "watcher_canvas.h"
#include "watcher_display.h"
#include "watcher_message_abi.h"

static esp_elf_t module;
static uint32_t boot, generation;
static atomic_uchar active;
static uint8_t installed_mask;
static uint8_t transferring; /* 正在安装的 App 编号,0 表示没有 */
static bool ready;
/* 会话任务与 App 任务之间只有这一把锁:ELF、代次和屏幕归属的读写都在锁内。*/
static SemaphoreHandle_t app_lock;
static TaskHandle_t worker;
static int64_t next_tick;
static uint32_t switch_started, unload_us, load_us, ready_us, first_flush_us;

static void worker_task(void *arg);

/* heartbeat:不占硬件资源,每 3 秒经 EVENT 0x3f 报一条 app_message。*/
static uint32_t sequence;

static bool load_message(esp_elf_t *elf, uint8_t *image, size_t size)
{
    if (esp_elf_init(elf))
        return false;
    uint32_t abi = 0;
    char *args[] = {(char *)&abi, NULL};
    if (!esp_elf_relocate(elf, image, size) &&
        !esp_elf_request(elf, 0, WATCHER_DESCRIBE, args) && abi == WATCHER_MESSAGE_ABI)
        return true;
    esp_elf_deinit(elf);
    return false;
}

static bool start_message(void)
{
    sequence = 0;
    return true;
}

static int tick_message(const body_session_cfg_t *session)
{
    watcher_message_t message = {.sequence = sequence};
    char *args[] = {(char *)&message, NULL};
    if (esp_elf_request(&module, 0, WATCHER_MESSAGE, args))
        return 1;
    uint8_t event[6 + sizeof message.text] = {0x3f, WATCHER_MESSAGE_APP};
    memcpy(event + 2, &sequence, sizeof sequence);
    size_t length = strnlen(message.text, sizeof message.text);
    memcpy(event + 6, message.text, length);
    ++sequence;
    return body_session_send(session, BODY_FTYPE_EVENT, event, 6 + length) ? -1 : 0;
}

static const watcher_app_host_t message_host = {
    .id = WATCHER_MESSAGE_APP, .resources = 0, .period_us = 3000000,
    .load = load_message, .start = start_message, .tick = tick_message,
};

static const watcher_app_host_t *const hosts[] = {&message_host, &watcher_canvas_host};

static const watcher_app_host_t *host(uint8_t id)
{
    for (size_t i = 0; i < sizeof hosts / sizeof *hosts; i++)
        if (hosts[i]->id == id)
            return hosts[i];
    return NULL;
}

static bool supports(uint8_t id) { return host(id) != NULL; }

static bool installed(uint8_t id)
{
    for (size_t i = 0; i < sizeof hosts / sizeof *hosts; i++)
        if (hosts[i]->id == id)
            return (installed_mask >> i) & 1;
    return false;
}

static void refresh_installed(void)
{
    installed_mask = 0;
    for (size_t i = 0; i < sizeof hosts / sizeof *hosts; i++)
        if (body_elf_slot_present(hosts[i]->id))
            installed_mask |= 1 << i;
}

static bool validate(uint8_t id, uint8_t *image, size_t size)
{
    esp_elf_t candidate;
    const watcher_app_host_t *app = host(id);
    if (!app || !app->load(&candidate, image, size))
        return false;
    esp_elf_deinit(&candidate);
    return true;
}

bool watcher_app_init(void)
{
    /* 每个 App 一个 NVS 键,heartbeat 沿用旧键。上限按 48 KB NVS 同时容纳新旧两份记录估算;
     * 再大的 App 要换文件槽。*/
    static const body_elf_policy_t policy = {
        .supports = supports, .validate = validate, .separate_apps = true,
        .legacy_app = WATCHER_MESSAGE_APP, .limit = 20480,
    };
    app_lock = xSemaphoreCreateMutex();
    /* App 任务与会话任务同优先级,不抢在会话循环前面;LCD147 用同样大小的栈跑这份引擎。*/
    if (nvs_flash_init() != ESP_OK || !app_lock ||
        xTaskCreate(worker_task, "watcher_app", 4096, NULL, 1, &worker) != pdPASS)
        return false;
    body_elf_slot_init(&policy);
    refresh_installed();
    boot = esp_random();
    body_elf_signed_owner_enable(boot, &generation);
    ready = true;
    return true;
}

static bool available(void *context, uint8_t id)
{
    (void)context;
    return installed(id);
}

static void prepare(void *context, uint8_t current, uint8_t next)
{
    (void)context;
    (void)current;
    (void)next;
    switch_started = (uint32_t)esp_timer_get_time();
    unload_us = load_us = ready_us = first_flush_us = 0;
}

static void stop(void *context, uint8_t id)
{
    (void)context;
    const watcher_app_host_t *app = host(id);
    if (app->stop)
        app->stop();
    esp_elf_deinit(&module);
    if (app->resources & WATCHER_APP_DISPLAY)
        watcher_display_release();
    unload_us = (uint32_t)esp_timer_get_time() - switch_started;
}

static bool start(void *context, uint8_t id)
{
    (void)context;
    const watcher_app_host_t *app = host(id);
    uint32_t load_started = (uint32_t)esp_timer_get_time();
    uint8_t *image;
    size_t size;
    bool ok = body_elf_slot_read(id, &image, &size);
    if (ok) {
        ok = app->load(&module, image, size);
        free(image);
    }
    if (ok && app->start && !app->start()) {
        esp_elf_deinit(&module);
        ok = false;
    }
    load_us = (uint32_t)esp_timer_get_time() - load_started;
    next_tick = esp_timer_get_time();
    if (ok && (app->resources & WATCHER_APP_DISPLAY))
        watcher_display_claim();
    return ok;
}

static void publish(void *context, uint8_t id)
{
    (void)context;
    atomic_store(&active, id);
    xTaskNotifyGive(worker);
}

static const body_app_lifecycle_t lifecycle = {
    .available = available, .prepare = prepare, .start = start, .stop = stop, .publish = publish,
};

/* 调用方持锁。*/
static enum body_app_result switch_app(uint8_t next)
{
    uint8_t previous = atomic_load(&active);
    enum body_app_result result = body_app_switch(&lifecycle, NULL, previous, next);
    if (previous != atomic_load(&active)) {
        ++generation;
        ready_us = (uint32_t)esp_timer_get_time() - switch_started;
    }
    return result;
}

/* 跑当前 App 的一次 tick。调用方持锁。*/
static int advance(const body_session_cfg_t *session)
{
    const watcher_app_host_t *app = host(atomic_load(&active));
    if (!app)
        return 0;
    int result = app->tick(session);
    if (result < 0)
        return -1;
    if (result) {
        switch_app(0);
        return 0;
    }
    int64_t now = esp_timer_get_time();
    next_tick = now + app->period_us;
    if ((app->resources & WATCHER_APP_DISPLAY) && !first_flush_us)
        first_flush_us = (uint32_t)now - switch_started;
    return 0;
}

/* worker 类 App 的 tick 在这里跑,会话循环照常收发。没有这类 App 时睡在通知上。*/
static void worker_task(void *arg)
{
    (void)arg;
    for (;;) {
        TickType_t started = xTaskGetTickCount();
        xSemaphoreTake(app_lock, portMAX_DELAY);
        const watcher_app_host_t *app = host(atomic_load(&active));
        bool running = app && app->worker;
        if (running)
            advance(NULL);
        xSemaphoreGive(app_lock);
        if (!running) {
            ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        } else {
            TickType_t period = pdMS_TO_TICKS(app->period_us / 1000);
            TickType_t elapsed = xTaskGetTickCount() - started;
            vTaskDelay(elapsed < period ? period - elapsed : 1);
        }
    }
}

void watcher_app_disconnect(void)
{
    if (transferring)
        body_elf_slot_install(BODY_APP_ABORT, transferring, NULL, 0);
    transferring = 0;
}

bool watcher_app_owns(unsigned resources)
{
    const watcher_app_host_t *app = host(atomic_load(&active));
    return app && (app->resources & resources);
}

void watcher_app_touch(int x, int y, int phase)
{
    const watcher_app_host_t *app = host(atomic_load(&active));
    if (app && app->touch)
        app->touch(x, y, phase);
}

int watcher_app_request(int operation, char **args)
{
    return esp_elf_request(&module, 0, operation, args);
}

int watcher_app_pump(const body_session_cfg_t *session)
{
    uint8_t id = atomic_load(&active);
    const watcher_app_host_t *app = host(id);
    /* worker 类 App 不在这里 tick,也就不为它们等锁。*/
    if (!app || app->worker)
        return 0;
    xSemaphoreTake(app_lock, portMAX_DELAY);
    int result = atomic_load(&active) == id && esp_timer_get_time() >= next_tick ? advance(session) : 0;
    xSemaphoreGive(app_lock);
    return result;
}

int watcher_app_command(const body_session_cfg_t *session, const body_frame_t *frame)
{
    if (!ready || frame->length < 15)
        return 0;
    const uint8_t *p = frame->payload;
    uint8_t op = p[1], id = p[14];
    uint32_t expected_boot, expected_generation;
    memcpy(&expected_boot, p + 6, 4);
    memcpy(&expected_generation, p + 10, 4);
    size_t size = frame->length - 15;
    enum body_app_result result = BODY_APP_UNSUPPORTED;
    if (op == BODY_APP_TRUST_STATUS && !size) {
        uint8_t reply[47];
        memcpy(reply, p, 6);
        xSemaphoreTake(app_lock, portMAX_DELAY);
        body_elf_slot_trust_status(reply + 6);
        reply[46] = body_elf_owned();
        xSemaphoreGive(app_lock);
        return body_session_send(session, BODY_FTYPE_EVENT, reply, p[14] == 0xfe ? 47 : 46);
    }
    if (op == 9 && !size) {
        uint8_t reply[42];
        memcpy(reply, p, 6);
        memcpy(reply + 6, &boot, 4);
        memcpy(reply + 10, esp_app_get_description()->app_elf_sha256, 32);
        return body_session_send(session, BODY_FTYPE_EVENT, reply, sizeof reply);
    }
    if (op == 8 && !size) {
        uint8_t reply[26];
        memcpy(reply, p, 6);
        xSemaphoreTake(app_lock, portMAX_DELAY);
        uint32_t values[] = {generation, unload_us, load_us, ready_us, first_flush_us};
        xSemaphoreGive(app_lock);
        memcpy(reply + 6, values, sizeof values);
        return body_session_send(session, BODY_FTYPE_EVENT, reply, sizeof reply);
    }
    xSemaphoreTake(app_lock, portMAX_DELAY);
    if (size && op != BODY_APP_BEGIN && op != BODY_APP_APPEND && op != BODY_APP_TRUST_UPDATE)
        result = BODY_APP_FAILED;
    else if (op == BODY_APP_LIST || op == BODY_APP_STATUS)
        result = BODY_APP_APPLIED;
    else if (expected_boot != boot || expected_generation != generation)
        result = BODY_APP_STALE;
    else if (op == BODY_APP_TRUST_UPDATE) {
        if (transferring)
            result = BODY_APP_BUSY;
        else if (body_elf_slot_trust_update(boot, generation, p + 15, size)) {
            refresh_installed();
            if (atomic_load(&active) && !available(NULL, atomic_load(&active)))
                switch_app(0);
            ++generation;
            result = BODY_APP_APPLIED;
        } else
            result = BODY_APP_DENIED;
    } else if (supports(id) && (op == BODY_APP_ACTIVATE || op == BODY_APP_RELEASE)) {
        if (transferring)
            result = BODY_APP_BUSY;
        else if (op == BODY_APP_ACTIVATE || id == atomic_load(&active))
            result = switch_app(op == BODY_APP_RELEASE ? 0 : id);
    } else if (supports(id) && op >= BODY_APP_BEGIN && op <= BODY_APP_ABORT) {
        if (op == BODY_APP_BEGIN && transferring)
            result = BODY_APP_BUSY;
        else if (op != BODY_APP_BEGIN && id != transferring)
            result = BODY_APP_STALE;
        else {
            result = body_elf_slot_command(op, id, p + 15, size, atomic_load(&active));
            bool ok = result == BODY_APP_APPLIED;
            transferring = ok && (op == BODY_APP_BEGIN || op == BODY_APP_APPEND) ? id : 0;
            if (!ok)
                body_elf_slot_install(BODY_APP_ABORT, id, NULL, 0);
            if (ok && op == BODY_APP_COMMIT) {
                refresh_installed();
                ++generation;
            }
        }
    }
    uint8_t reply[19];
    memcpy(reply, p, 6);
    reply[6] = result;
    memcpy(reply + 7, &boot, 4);
    memcpy(reply + 11, &generation, 4);
    reply[15] = atomic_load(&active);
    reply[16] = 1 | (installed_mask << 3);
    reply[17] = __builtin_popcount(installed_mask);
    reply[18] = 7;
    xSemaphoreGive(app_lock);
    return body_session_send(session, BODY_FTYPE_EVENT, reply, sizeof reply);
}
