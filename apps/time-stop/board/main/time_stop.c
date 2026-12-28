#include "../time_stop_abi.h"

enum { NAVY = 0x0883, PANEL = 0x1127, WHITE = 0xef7e,
       MINT = 0x57f4, AMBER = 0xfe69, MUTED = 0x9d76 };
enum { READY, TIMING, RESULT };

static unsigned phase, player, target, elapsed[2];
static int64_t start_us;

static unsigned difference(unsigned value) {
    return value > target ? value - target : target - value;
}

static void new_round(time_stop_io_t *io) {
    target = 200 + io->random() % 601;
    phase = READY;
    player = 0;
}

static void draw(time_stop_io_t *io) {
    void *fb = io->canvas;
    bool zh = io->chinese;
    char line[64];
    const char *action = phase == READY ? (zh ? "开始" : "START") :
                         phase == TIMING ? (zh ? "停止" : "STOP") :
                         (zh ? "新一轮" : "NEXT");
    io->fill(fb, 0, 0, 320, 172, NAVY);
    io->fill(fb, 12, 11, 296, 2, MINT);
    io->localized_label(fb, 16, 22, zh ? "时停" : "TIME STOP", MINT);
    io->fill(fb, 12, 48, 210, 91, PANEL);

    if (phase == RESULT) {
        unsigned first = difference(elapsed[0]), second = difference(elapsed[1]);
        const char *result = first == second ? (zh ? "平局" : "TIE") :
            first < second ? (zh ? "玩家1胜" : "PLAYER 1 WINS") :
                             (zh ? "玩家2胜" : "PLAYER 2 WINS");
        io->localized_label(fb, 20, 52, result, MINT);
        io->format(line, sizeof line, zh ? "目标 %u.%02u秒" : "TARGET %u.%02u S",
                   target / 100, target % 100);
        io->localized_label(fb, 20, 72, line, WHITE);
        for (unsigned i = 0; i < 2; i++) {
            unsigned error = difference(elapsed[i]);
            io->format(line, sizeof line, zh ? "%u号 %u.%02u 差%u.%02u" : "P%u %u.%02u OFF %u.%02u",
                       i + 1, elapsed[i] / 100, elapsed[i] % 100, error / 100, error % 100);
            io->localized_label(fb, 20, 93 + 19 * i, line, WHITE);
        }
    } else {
        io->format(line, sizeof line, zh ? "玩家%u" : "PLAYER %u", player + 1);
        io->localized_label(fb, 20, 58, line, AMBER);
        if (phase == TIMING) {
            io->localized_label(fb, 20, 88, zh ? "计时中" : "TIMING", WHITE);
        } else {
            io->format(line, sizeof line, zh ? "目标 %u.%02u秒" : "TARGET %u.%02u S",
                       target / 100, target % 100);
            io->localized_label(fb, 20, 85, line, WHITE);
        }
    }
    io->button_hint(fb, true, action, zh ? "重开" : "RESTART", io->upper_pressed, io->upper_held);
    io->button_hint(fb, false, NULL, zh ? "USB恢复" : "USB HELP", io->lower_pressed, io->lower_held);
    io->localized_label(fb, 16, 150, zh ? "双键短按 EN  长按退出" : "BOTH: TAP 中文 / HOLD EXIT", MUTED);
    io->flush(fb);
}

int main(int operation, char **argv) {
    if (operation == TIME_STOP_DESCRIBE) {
        *(uint32_t *)argv[0] = TIME_STOP_ABI;
        return 0;
    }
    time_stop_io_t *io = (time_stop_io_t *)argv[0];
    if (operation == TIME_STOP_REFRESH) {
        draw(io);
        return 0;
    }
    if (operation == TIME_STOP_START || operation == TIME_STOP_RESTART || (operation == TIME_STOP_PRESS && phase == RESULT)) {
        new_round(io);
    } else if (operation == TIME_STOP_PRESS && phase == READY) {
        start_us = io->pressed_us;
        phase = TIMING;
    } else if (operation == TIME_STOP_PRESS && phase == TIMING) {
        int64_t duration = io->pressed_us - start_us;
        uint32_t us = duration > UINT32_MAX - 5000 ? UINT32_MAX - 5000 : (uint32_t)duration;
        elapsed[player] = (us + 5000) / 10000;
        if (player == 0) {
            player = 1;
            phase = READY;
        } else {
            phase = RESULT;
        }
    } else {
        return -1;
    }
    draw(io);
    return 0;
}
