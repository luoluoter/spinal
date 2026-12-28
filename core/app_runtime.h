#ifndef BODY_APP_RUNTIME_H
#define BODY_APP_RUNTIME_H

#include <stdbool.h>
#include <stdint.h>

#define BODY_APP_COMMAND 0x31

enum body_app_operation {
    BODY_APP_LIST, BODY_APP_STATUS, BODY_APP_ACTIVATE, BODY_APP_RELEASE,
    BODY_APP_BEGIN, BODY_APP_APPEND, BODY_APP_COMMIT, BODY_APP_ABORT,
    BODY_APP_TRUST_STATUS = 11, BODY_APP_TRUST_UPDATE,
    BODY_APP_REMOVE = 19, BODY_APP_RELEASES = 20,
    BODY_APP_OWNER_STATUS = 21, BODY_APP_OWNER_REQUEST, BODY_APP_OWNER_COMMIT,
};

enum body_app_result {
    BODY_APP_APPLIED, BODY_APP_BUSY, BODY_APP_STALE, BODY_APP_UNSUPPORTED,
    BODY_APP_DENIED, BODY_APP_FAILED, BODY_APP_LOCKED,
    BODY_APP_ALREADY_INSTALLED, BODY_APP_OLDER_RELEASE, BODY_APP_BAD_SIGNATURE,
};

typedef struct {
    bool (*available)(void *ctx, uint8_t app);
    void (*prepare)(void *ctx, uint8_t current, uint8_t next);
    void (*stop)(void *ctx, uint8_t app);
    bool (*start)(void *ctx, uint8_t app);
    void (*publish)(void *ctx, uint8_t app);
} body_app_lifecycle_t;

/* Caller serializes lifecycle operations with local resource use. Zero is idle. */
enum body_app_result body_app_switch(const body_app_lifecycle_t *hooks, void *ctx,
                                    uint8_t current, uint8_t next);

typedef enum {
    BODY_APP_BOOT_MAINTENANCE, BODY_APP_BOOT_MENU,
    BODY_APP_BOOT_STATUS, BODY_APP_BOOT_STARTED,
} body_app_boot_result_t;

/* An unconfigured, unavailable or failed startup falls back to the local menu. */
body_app_boot_result_t body_app_boot(bool maintenance, bool configured, uint8_t app,
                                    enum body_app_result (*launch)(void *ctx, uint8_t app),
                                    void *ctx);

enum { BODY_APP_EXIT_HOLD_MS = 2000 };

typedef enum {
    BODY_APP_EXIT_IDLE, BODY_APP_EXIT_HOLD, BODY_APP_EXIT_RELEASE,
    BODY_APP_EXIT_CONFIRM, BODY_APP_EXIT_CLEAR,
} body_app_exit_phase_t;

typedef struct {
    body_app_exit_phase_t phase;
    uint32_t since_ms;
} body_app_exit_t;

/* Call with debounced keys. While phase is non-idle, reserve inputs for the system. */
bool body_app_exit_step(body_app_exit_t *state, uint32_t now_ms, bool cancel,
                        bool confirm, bool blocked);

#endif
