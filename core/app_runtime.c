#include "app_runtime.h"

enum body_app_result body_app_switch(const body_app_lifecycle_t *hooks, void *ctx,
                                    uint8_t current, uint8_t next)
{
    if (current == next)
        return BODY_APP_APPLIED;
    if (next && !hooks->available(ctx, next))
        return BODY_APP_UNSUPPORTED;
    if (hooks->prepare)
        hooks->prepare(ctx, current, next);
    if (current) {
        hooks->stop(ctx, current);
        hooks->publish(ctx, 0);
    }
    if (next && !hooks->start(ctx, next))
        return BODY_APP_FAILED;
    if (next)
        hooks->publish(ctx, next);
    return BODY_APP_APPLIED;
}

body_app_boot_result_t body_app_boot(bool maintenance, bool configured, uint8_t app,
                                    enum body_app_result (*launch)(void *ctx, uint8_t app),
                                    void *ctx)
{
    if (maintenance)
        return BODY_APP_BOOT_MAINTENANCE;
    if (!configured)
        return BODY_APP_BOOT_MENU;
    if (!app)
        return BODY_APP_BOOT_STATUS;
    return launch(ctx, app) == BODY_APP_APPLIED ? BODY_APP_BOOT_STARTED : BODY_APP_BOOT_MENU;
}

bool body_app_exit_step(body_app_exit_t *s, uint32_t now_ms, bool cancel,
                        bool confirm, bool blocked)
{
    if (blocked || ((s->phase == BODY_APP_EXIT_RELEASE || s->phase == BODY_APP_EXIT_CONFIRM) &&
                    now_ms - s->since_ms >= 12000)) {
        if (s->phase != BODY_APP_EXIT_IDLE || (cancel && confirm))
            s->phase = cancel || confirm ? BODY_APP_EXIT_CLEAR : BODY_APP_EXIT_IDLE;
        return false;
    }
    switch (s->phase) {
    case BODY_APP_EXIT_IDLE:
        if (cancel && confirm) {
            s->phase = BODY_APP_EXIT_HOLD;
            s->since_ms = now_ms;
        }
        break;
    case BODY_APP_EXIT_HOLD:
        if (!cancel || !confirm)
            s->phase = BODY_APP_EXIT_CLEAR;
        else if (now_ms - s->since_ms >= BODY_APP_EXIT_HOLD_MS) {
            s->phase = BODY_APP_EXIT_RELEASE;
            s->since_ms = now_ms;
        }
        break;
    case BODY_APP_EXIT_RELEASE:
        if (!cancel && !confirm)
            s->phase = BODY_APP_EXIT_CONFIRM;
        break;
    case BODY_APP_EXIT_CONFIRM:
        if (cancel || confirm) {
            s->phase = BODY_APP_EXIT_CLEAR;
            return confirm && !cancel;
        }
        break;
    case BODY_APP_EXIT_CLEAR:
        if (!cancel && !confirm)
            s->phase = BODY_APP_EXIT_IDLE;
        break;
    }
    return false;
}
