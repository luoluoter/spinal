#undef NDEBUG
#include <assert.h>
#include <stddef.h>
#include <stdint.h>

#include "app_runtime.h"

typedef struct {
    uint8_t active;
    uint8_t fail;
    unsigned starts;
    unsigned stops;
} state_t;

static bool available(void *ctx, uint8_t app)
{
    (void)ctx;
    return app == 1 || app == 2;
}

static void stop(void *ctx, uint8_t app)
{
    state_t *state = ctx;
    assert(state->active == app);
    state->stops++;
}

static bool start(void *ctx, uint8_t app)
{
    state_t *state = ctx;
    assert(state->active == 0);
    state->starts++;
    return state->fail != app;
}

static void publish(void *ctx, uint8_t app)
{
    ((state_t *)ctx)->active = app;
}

static enum body_app_result boot_test_launch(void *ctx, uint8_t app)
{
    unsigned *calls = ctx;
    (*calls)++;
    return app == 1 ? BODY_APP_APPLIED : BODY_APP_FAILED;
}

static void test_boot_policy(void)
{
    unsigned calls = 0;
    assert(body_app_boot(true, true, 1, boot_test_launch, &calls) == BODY_APP_BOOT_MAINTENANCE);
    assert(body_app_boot(false, false, 1, boot_test_launch, &calls) == BODY_APP_BOOT_MENU);
    assert(body_app_boot(false, true, 0, boot_test_launch, &calls) == BODY_APP_BOOT_STATUS);
    assert(calls == 0);
    assert(body_app_boot(false, true, 1, boot_test_launch, &calls) == BODY_APP_BOOT_STARTED);
    assert(body_app_boot(false, true, 2, boot_test_launch, &calls) == BODY_APP_BOOT_MENU);
    assert(calls == 2);
}

static void test_system_exit(void)
{
    body_app_exit_t state = {0};
    assert(!body_app_exit_step(&state, 0, true, false, true));
    assert(state.phase == BODY_APP_EXIT_IDLE);
    assert(!body_app_exit_step(&state, 10, true, true, false));
    assert(state.phase == BODY_APP_EXIT_HOLD);
    assert(!body_app_exit_step(&state, 2009, true, true, false));
    assert(state.phase == BODY_APP_EXIT_HOLD);
    assert(!body_app_exit_step(&state, 2010, true, true, false));
    assert(state.phase == BODY_APP_EXIT_RELEASE);
    assert(!body_app_exit_step(&state, 2020, false, true, false));
    assert(state.phase == BODY_APP_EXIT_RELEASE);
    assert(!body_app_exit_step(&state, 2030, false, false, false));
    assert(state.phase == BODY_APP_EXIT_CONFIRM);
    assert(body_app_exit_step(&state, 2040, false, true, false));
    assert(!body_app_exit_step(&state, 2050, false, true, false));
    assert(!body_app_exit_step(&state, 2060, false, false, false));
    assert(state.phase == BODY_APP_EXIT_IDLE);

    assert(!body_app_exit_step(&state, 3000, true, true, false));
    assert(!body_app_exit_step(&state, 5000, true, true, false));
    assert(!body_app_exit_step(&state, 5010, false, false, false));
    assert(!body_app_exit_step(&state, 5020, true, false, false));
    assert(state.phase == BODY_APP_EXIT_CLEAR);
    assert(!body_app_exit_step(&state, 5030, false, false, false));

    assert(!body_app_exit_step(&state, 6000, true, true, false));
    assert(!body_app_exit_step(&state, 8000, true, true, false));
    assert(!body_app_exit_step(&state, 11000, true, true, true));
    assert(state.phase == BODY_APP_EXIT_CLEAR);
}

int main(void)
{
    test_boot_policy();
    test_system_exit();
    const body_app_lifecycle_t hooks = {
        .available = available, .stop = stop, .start = start, .publish = publish,
    };
    state_t state = {0};
    assert(body_app_switch(&hooks, &state, state.active, 1) == BODY_APP_APPLIED);
    assert(state.active == 1 && state.starts == 1 && state.stops == 0);
    assert(body_app_switch(&hooks, &state, state.active, 1) == BODY_APP_APPLIED);
    assert(state.starts == 1);
    assert(body_app_switch(&hooks, &state, state.active, 3) == BODY_APP_UNSUPPORTED);
    assert(state.active == 1 && state.stops == 0);
    assert(body_app_switch(&hooks, &state, state.active, 2) == BODY_APP_APPLIED);
    assert(state.active == 2 && state.starts == 2 && state.stops == 1);
    assert(body_app_switch(&hooks, &state, state.active, 0) == BODY_APP_APPLIED);
    assert(state.active == 0 && state.stops == 2);
    state.fail = 1;
    assert(body_app_switch(&hooks, &state, state.active, 1) == BODY_APP_FAILED);
    assert(state.active == 0);
    return 0;
}
