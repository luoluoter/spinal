#include "voice.h"
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
#include "home_voice.h"
#include "peripherals.h"
#endif

#include <stdatomic.h>
#include <string.h>

#include "bsp_audio.h"
#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define AUDIO_BEGIN 0x33
#define AUDIO_DATA 0x34
#define AUDIO_END 0x35
#define AUDIO_PLAY 0x36
#define AUDIO_PLAY_BUFFERED 0x3d
#define PLAYBACK_BLOCK 4096
#define BUFFERED_AUDIO_CAP 0x4000
#define CHUNK 640
#define LIMIT (12 * 16000 * 2)

enum { IDLE, RECORDING, READY, LOADING, PLAYING, PLAY_DONE, OTA_RESERVED };

static atomic_int state;
static atomic_bool held;
static TaskHandle_t worker;
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
#define VOICE_STACK 12288
#else
#define VOICE_STACK 4096
#endif
static uint8_t *pcm;
static size_t length;
static size_t sent;
static bool started;
static bool failed;
static bool speaker_ready;
static size_t playback_expected;
static uint16_t playback_seq;
static bool playback_reply_pending;
static bool playback_failed;

static int audio_ack(const body_session_cfg_t *session, uint16_t seq, uint8_t status)
{
    uint8_t payload[BODY_MSG_CANVAS_RET_LEN];
    body_canvas_ret_t reply = {.seq = seq, .status = status};
    int size = body_msg_canvas_ret_encode(payload, sizeof payload, &reply);
    return body_session_send(session, BODY_FTYPE_RET, payload, size);
}

static void play_buffer(void)
{
    esp_codec_dev_handle_t speaker = bsp_audio_get_speaker();
    playback_failed = false;
    for (size_t i = 0; i < playback_expected; i += PLAYBACK_BLOCK) {
        size_t bytes = playback_expected - i;
        if (bytes > PLAYBACK_BLOCK)
            bytes = PLAYBACK_BLOCK;
        if (esp_codec_dev_write(speaker, pcm + i, bytes) != ESP_CODEC_DEV_OK) {
            playback_failed = true;
            break;
        }
    }
    atomic_store(&state, PLAY_DONE);
}

#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
static atomic_bool sound_detected, room_sampling;

bool watcher_voice_room_quiet(void)
{
    return !atomic_load(&room_sampling);
}

// The same audio worker owns idle sampling and push-to-talk. Idle PCM stays
// on the stack and only a boolean leaves this function.
static void sample_room(esp_codec_dev_handle_t mic)
{
    static unsigned noise_floor = 140, streak, hold_ms = 500;
    static TickType_t last_sound;
    int16_t samples[CHUNK / sizeof(int16_t)];
    if (esp_codec_dev_read(mic, samples, sizeof samples) != ESP_CODEC_DEV_OK) {
        streak = 0;
        atomic_store(&sound_detected, false);
        return;
    }

    int sum = 0;
    for (size_t i = 0; i < sizeof samples / sizeof *samples; ++i)
        sum += samples[i];
    int mean = sum / (int)(sizeof samples / sizeof *samples);
    unsigned energy = 0, crossings = 0;
    int previous = 0;
    for (size_t i = 0; i < sizeof samples / sizeof *samples; ++i) {
        int sample = samples[i] - mean;
        energy += sample < 0 ? -sample : sample;
        crossings += i > 0 && ((sample < 0) != (previous < 0));
        previous = sample;
    }
    energy /= sizeof samples / sizeof *samples;
    bool candidate = energy > 210 && energy > noise_floor * 3 && crossings >= 4 && crossings <= 145;
    TickType_t now = xTaskGetTickCount();
    if (candidate) {
        if (streak < 20)
            ++streak;
        if (streak >= 2) {
            hold_ms = 450 + streak * 45;
            last_sound = now;
            atomic_store(&sound_detected, true);
        }
    } else {
        streak = 0;
        if (energy < noise_floor * 3)
            noise_floor = (noise_floor * 15 + energy + 8) / 16;
    }
    if (atomic_load(&sound_detected) && now - last_sound >= pdMS_TO_TICKS(hold_ms))
        atomic_store(&sound_detected, false);
}

bool watcher_voice_hears_sound(void)
{
    return atomic_load(&state) == IDLE && atomic_load(&sound_detected);
}
#endif

static void audio_worker(void *arg)
{
    esp_codec_dev_handle_t mic = bsp_audio_get_mic();
    for (;;) {
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
        if (ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(40)) == 0) {
            atomic_store(&room_sampling, true);
            if (atomic_load(&state) == IDLE)
                sample_room(mic);
            atomic_store(&room_sampling, false);
            continue;
        }
        atomic_store(&sound_detected, false);
#else
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
#endif
        if (atomic_load(&state) == PLAYING) {
            play_buffer();
            continue;
        }
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
        do {
#endif
            length = 0;
            failed = false;
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
            if (!watcher_home_voice_online()) {
                TickType_t started_at = xTaskGetTickCount();
                while (atomic_load(&held) && xTaskGetTickCount() - started_at < pdMS_TO_TICKS(12000))
                    vTaskDelay(pdMS_TO_TICKS(20));
                atomic_store(&held, false);
                watcher_home_voice_reply(NULL, 0);
                break;
            }
            watcher_recording_light(atomic_load(&held));
#endif
            while (atomic_load(&held) && length < LIMIT) {
                if (esp_codec_dev_read(mic, pcm + length, CHUNK) != ESP_CODEC_DEV_OK) {
                    failed = true;
                    break;
                }
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
                if (!length)
                    watcher_home_voice_recording();
#endif
                length += CHUNK;
            }
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
            watcher_recording_light(false);
            if (failed || length == LIMIT)
                atomic_store(&held, false);
            if (failed || !speaker_ready)
                watcher_home_voice_audio_error(failed);
            else
                watcher_home_voice_reply(pcm, length);
            memset(pcm, 0, length);
        } while (atomic_load(&held));
        atomic_store(&state, IDLE);
#else
        while (atomic_load(&held))
            vTaskDelay(pdMS_TO_TICKS(20));
        atomic_store(&state, READY);
#endif
    }
}

uint32_t watcher_voice_init(void)
{
    if (bsp_audio_init() != ESP_OK)
        return 1;
    speaker_ready = bsp_audio_set_volume(50) == ESP_OK &&
                    bsp_audio_set_mute(false) == ESP_OK;
    pcm = heap_caps_malloc(LIMIT, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!pcm || xTaskCreate(audio_worker, "watcher_audio", VOICE_STACK, NULL, 5, &worker) != pdPASS)
        return 1;
    return speaker_ready ? 3 | BUFFERED_AUDIO_CAP : 2;
}

void watcher_voice_button(bool pressed)
{
    if (!worker)
        return;
    if (!pressed) {
        atomic_store(&held, false);
    } else {
        int idle = IDLE;
        if (!atomic_compare_exchange_strong(&state, &idle, RECORDING)) {
#ifdef CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE
            if (idle == RECORDING) {
                atomic_store(&held, true);
                if (!watcher_home_stop_speech())
                    atomic_store(&held, false);
            }
#endif
            return;
        }
        atomic_store(&held, true);
        xTaskNotifyGive(worker);
    }
}

int watcher_voice_pump(const body_session_cfg_t *session)
{
    if (atomic_load(&state) == PLAY_DONE) {
        int result = 0;
        if (playback_reply_pending)
            result = audio_ack(session, playback_seq, playback_failed ? 1 : 0);
        playback_reply_pending = false;
        atomic_store(&state, IDLE);
        return result;
    }
    if (atomic_load(&state) != READY)
        return 0;
    if (!started) {
        uint8_t event = AUDIO_BEGIN;
        if (body_session_send(session, BODY_FTYPE_EVENT, &event, 1))
            return -1;
        started = true;
    }
    if (sent < length && !failed) {
        uint8_t event[CHUNK + 1] = {AUDIO_DATA};
        memcpy(event + 1, pcm + sent, CHUNK);
        if (body_session_send(session, BODY_FTYPE_EVENT, event, sizeof event))
            return -1;
        sent += CHUNK;
        return 0;
    }
    uint8_t end[] = {AUDIO_END, failed};
    if (body_session_send(session, BODY_FTYPE_EVENT, end, sizeof end))
        return -1;
    memset(pcm, 0, length);
    sent = 0;
    started = false;
    atomic_store(&state, IDLE);
    return 0;
}

void watcher_voice_disconnect(void)
{
    if (atomic_load(&state) == LOADING)
        atomic_store(&state, IDLE);
    playback_reply_pending = false;
}

int watcher_voice_command(void *ctx, const body_frame_t *frame)
{
    const uint8_t *data = frame->payload;
    if (frame->length < 3 || (data[0] != AUDIO_PLAY && data[0] != AUDIO_PLAY_BUFFERED))
        return 0;
    uint16_t seq = data[1] | (data[2] << 8);
    size_t size = frame->length - 3;
    int current = atomic_load(&state);
    if (data[0] == AUDIO_PLAY_BUFFERED) {
        if (!speaker_ready || !worker || size != 4)
            return audio_ack(ctx, seq, 1);
        if (current != IDLE && current != LOADING)
            return audio_ack(ctx, seq, 2);
        size_t expected = (size_t)data[3] | ((size_t)data[4] << 8) |
                          ((size_t)data[5] << 16) | ((size_t)data[6] << 24);
        if (!expected || expected > LIMIT || expected % 2)
            return audio_ack(ctx, seq, 1);
        playback_expected = expected;
        length = 0;
        atomic_store(&state, LOADING);
        return audio_ack(ctx, seq, 0);
    }

    if (!speaker_ready || !size || size > CHUNK || size % 2)
        return audio_ack(ctx, seq, 1);
    if (current == LOADING) {
        if (size > playback_expected - length) {
            atomic_store(&state, IDLE);
            return audio_ack(ctx, seq, 1);
        }
        memcpy(pcm + length, data + 3, size);
        length += size;
        if (length == playback_expected) {
            playback_seq = seq;
            playback_reply_pending = true;
            atomic_store(&state, PLAYING);
            xTaskNotifyGive(worker);
            return 0;
        }
        return audio_ack(ctx, seq, 0);
    }
    if (current != IDLE)
        return audio_ack(ctx, seq, 2);

    int16_t samples[CHUNK / 2];
    memcpy(samples, data + 3, size);
    return audio_ack(ctx, seq, esp_codec_dev_write(bsp_audio_get_speaker(), samples, size)
                              == ESP_CODEC_DEV_OK ? 0 : 1);
}

bool watcher_voice_available(void)
{
    return worker && speaker_ready;
}

bool watcher_voice_reserve_ota(void)
{
    int idle = IDLE;
    return atomic_compare_exchange_strong(&state, &idle, OTA_RESERVED);
}

void watcher_voice_release_ota(void)
{
    atomic_store(&state, IDLE);
}
