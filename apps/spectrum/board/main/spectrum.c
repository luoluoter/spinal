#include "../spectrum_abi.h"

#include <math.h>
#include <string.h>


#define FFT_SIZE 512
#define BANDS 21
#define CHUNK 320
#define PI 3.14159265359f

static int16_t pcm[FFT_SIZE];
static float window[FFT_SIZE], re[FFT_SIZE], im[FFT_SIZE];
static float cosines[FFT_SIZE / 2], sines[FFT_SIZE / 2];
static unsigned edges[BANDS + 1], filled;
static int heights[BANDS], peaks[BANDS];
static float levels[BANDS], falling_peaks[BANDS];
static uint16_t colors[7], background;

static uint16_t rgb565(uint8_t r, uint8_t g, uint8_t b) {
    return (uint16_t)((r & 0xf8) << 8 | (g & 0xfc) << 3 | b >> 3);
}

static void spectrum_start(spectrum_io_t *io) {
    filled = 0;
    memset(levels, 0, sizeof levels);
    memset(falling_peaks, 0, sizeof falling_peaks);
    for (unsigned i = 0; i < FFT_SIZE; i++)
        window[i] = .5f - .5f * cosf(2 * PI * i / (FFT_SIZE - 1));
    for (unsigned i = 0; i < FFT_SIZE / 2; i++) {
        cosines[i] = cosf(2 * PI * i / FFT_SIZE);
        sines[i] = -sinf(2 * PI * i / FFT_SIZE);
    }
    for (unsigned i = 0; i <= BANDS; i++)
        edges[i] = (unsigned)ceilf(80 * powf(100, i / (float)BANDS) / 31.25f);
    edges[BANDS] = FFT_SIZE / 2;
    const uint8_t palette[7][3] = {
        {255,66,104}, {255,144,68}, {255,216,77}, {106,235,120},
        {57,219,233}, {100,135,255}, {206,104,255}
    };
    background = rgb565(8, 12, 23);
    io->fill(io->canvas, 0, 0, io->width, io->height, background);
    for (unsigned i = 0; i < 7; i++)
        colors[i] = rgb565(palette[i][0], palette[i][1], palette[i][2]);
    for (unsigned i = 0; i < BANDS; i++) {
        heights[i] = peaks[i] = 2;
        io->fill(io->canvas, 5 + i * 15, 150, 10, 2, colors[i / 3]);
    }
}

static void fft(void) {
    float mean = 0;
    for (unsigned i = 0; i < FFT_SIZE; i++)
        mean += pcm[i];
    mean /= FFT_SIZE;
    for (unsigned i = 0, j = 0; i < FFT_SIZE; i++) {
        re[j] = (pcm[i] - mean) * window[i];
        im[j] = 0;
        unsigned bit = FFT_SIZE >> 1;
        while (bit && (j & bit)) {
            j ^= bit;
            bit >>= 1;
        }
        j ^= bit;
    }
    for (unsigned span = 2; span <= FFT_SIZE; span <<= 1) {
        unsigned half = span >> 1;
        for (unsigned base = 0; base < FFT_SIZE; base += span) {
            for (unsigned k = 0; k < half; k++) {
                unsigned a = base + k, b = a + half, t = k * FFT_SIZE / span;
                float r = re[b] * cosines[t] - im[b] * sines[t];
                float v = re[b] * sines[t] + im[b] * cosines[t];
                re[b] = re[a] - r;
                im[b] = im[a] - v;
                re[a] += r;
                im[a] += v;
            }
        }
    }
}

static void spectrum_tick(spectrum_io_t *io) {
    int16_t chunk[CHUNK];
    bool fresh = false;
    for (unsigned read = 0; read < 50 && io->pcm(chunk); read++) {
        memmove(pcm, pcm + CHUNK, (FFT_SIZE - CHUNK) * sizeof *pcm);
        memcpy(pcm + FFT_SIZE - CHUNK, chunk, sizeof chunk);
        filled += filled < FFT_SIZE ? CHUNK : 0;
        fresh = filled >= FFT_SIZE;
    }
    if (!fresh)
        return;
    fft();
    for (unsigned i = 0; i < BANDS; i++) {
        float power = 0;
        unsigned end = edges[i + 1] > edges[i] ? edges[i + 1] : edges[i] + 1;
        for (unsigned j = edges[i]; j < end; j++)
            power = fmaxf(power, re[j] * re[j] + im[j] * im[j]);
        float db = 10 * log10f(fmaxf(power / (4186112.0f * 4186112.0f), 1e-16f));
        float level = fminf(1, fmaxf(0, (db + 62) / 42));
        levels[i] = fmaxf(level, levels[i] * .67f);
        falling_peaks[i] = fmaxf(levels[i], falling_peaks[i] - .028f);
        int height = 2 + (int)(126 * levels[i]);
        int peak = 2 + (int)(126 * falling_peaks[i]);
        if (height == heights[i] && peak == peaks[i])
            continue;
        int x = 5 + i * 15;
        int top = 150 - (peak > peaks[i] ? peak : peaks[i]);
        io->fill(io->canvas, x, top, 10, 152 - top, background);
        io->fill(io->canvas, x, 152 - height, 10, height, colors[i / 3]);
        if (peak > height)
            io->fill(io->canvas, x, 150 - peak, 10, 2, colors[i / 3]);
        io->flush(io->canvas, x, top, 10, 152 - top);
        heights[i] = height;
        peaks[i] = peak;
    }
}

int main(int command, char **argv) {
    if (command == SPECTRUM_DESCRIBE)
        *(uint32_t *)argv[0] = SPECTRUM_ABI;
    else if (command == SPECTRUM_START)
        spectrum_start((spectrum_io_t *)argv[0]);
    else if (command == SPECTRUM_TICK)
        spectrum_tick((spectrum_io_t *)argv[0]);
    return 0;
}
