#include "../hwcheck_abi.h"

enum { WHITE = 0xef9e, GREEN = 0x57a9, BLUE = 0x559f,
       CYAN = 0x3e9e, ORANGE = 0xfd06, YELLOW = 0xff14, DIM = 0x8cd2 };

static void panel(hwcheck_io_t *io, int x, int y, int h,
                  uint16_t color, const char *title) {
    int width = x == 162 ? 140 : 154;
    io->fill(io->canvas, x, y, width, 1, color);
    io->fill(io->canvas, x, y + h - 1, width, 1, color);
    io->fill(io->canvas, x, y, 1, h, color);
    io->fill(io->canvas, x + width - 1, y, 1, h, color);
    io->label(io->canvas, x + 4, y + 3, title, color);
}

int main(int operation, char **argv) {
    if (operation == HWCHECK_DESCRIBE) {
        *(uint32_t *)argv[0] = HWCHECK_ABI;
        return 0;
    }
    hwcheck_io_t *io = (hwcheck_io_t *)argv[0];
    hwcheck_status_t s;
    if (!io->sample(&s))
        return 0;
    char line[32];
    io->clear(io->canvas);
    io->label(io->canvas, 6, 3, "HELLO XIAO147", GREEN);
    io->label(io->canvas, 6, 15, "320X172  FW1  RAW/RLE16", CYAN);

    panel(io, 4, 28, 23, BLUE, "SYSTEM");
    io->format(line, sizeof line, "UP %02u:%02u:%02u",
               s.uptime / 3600, s.uptime / 60 % 60, s.uptime % 60);
    io->label(io->canvas, 8, 40, line, WHITE);
    panel(io, 4, 54, 23, GREEN, "NERVE");
    io->label(io->canvas, 8, 66, s.nerve, WHITE);
    panel(io, 4, 80, 23, GREEN, "LINK");
    io->label(io->canvas, 8, 92, s.linked ? "SESSION OPEN" : "NO SESSION", WHITE);
    panel(io, 4, 106, 23, YELLOW, "TOUCH");
    io->format(line, sizeof line, "%3d %3d  TAPS %u", s.x, s.y, s.taps);
    io->label(io->canvas, 8, 118, s.x < 0 ? "TAP THE GLASS" : line, WHITE);
    panel(io, 4, 132, 23, ORANGE, "BATTERY");
    unsigned mv = s.battery & 0xffff;
    if (mv >= 3000 && mv <= 4500)
        io->format(line, sizeof line, "%u.%02uV %u%% EST",
                   mv / 1000, mv % 1000 / 10, (s.battery >> 16) & 0xff);
    else
        io->format(line, sizeof line, "%u MV INVALID", mv);
    io->label(io->canvas, 8, 144, line, WHITE);

    panel(io, 162, 28, 40, GREEN, "MOTION");
    io->format(line, sizeof line, "ACC %d %d %d", s.accel[0] * 61 / 1000,
               s.accel[1] * 61 / 1000, s.accel[2] * 61 / 1000);
    io->label(io->canvas, 166, 43, s.motion_ok ? line : "ACC ---", WHITE);
    io->format(line, sizeof line, "GYR %d %d %d", s.gyro[0] * 875 / 100000,
               s.gyro[1] * 875 / 100000, s.gyro[2] * 875 / 100000);
    io->label(io->canvas, 166, 55, s.motion_ok ? line : "GYR ---", WHITE);
    panel(io, 162, 71, 40, GREEN, "MIC LEVEL");
    unsigned width = (s.mic > 20000 ? 20000 : s.mic) * 132 / 20000;
    if (s.mic_ok && width)
        io->fill(io->canvas, 166, 86, width, 8, GREEN);
    io->format(line, sizeof line, "RAW %u", s.mic);
    io->label(io->canvas, 166, 98, s.mic_ok ? line : "RAW ---", WHITE);
    panel(io, 162, 114, 41, BLUE, "BUTTON / BACKLIGHT");
    io->label(io->canvas, 166, 129, "KEYS AT EDGE", WHITE);
    io->label(io->canvas, 308, 36, ">", s.usr2 ? GREEN : DIM);
    io->label(io->canvas, 308, 126, ">", s.usr1 ? GREEN : DIM);
    io->format(line, sizeof line, "BL %u%%", s.backlight);
    io->label(io->canvas, 166, 142, line, WHITE);
    io->label(io->canvas, 6, 160, "XIAO ESP32-S3 PLUS / HWCHECK", DIM);
    io->flush(io->canvas);
    return 0;
}
