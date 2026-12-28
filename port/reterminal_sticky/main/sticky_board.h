#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
void sticky_board_init(void);
int8_t sticky_battery_percent(void);
bool sticky_present(const uint8_t *mono, bool full);
int sticky_input(uint16_t *x, uint16_t *y, uint8_t *pressed);
size_t sticky_status(char *out, size_t capacity);
unsigned sticky_wifi_count(void);
unsigned sticky_ble_count(void);
bool sticky_set_rtc(uint32_t epoch);
uint32_t sticky_local_day(void);
bool sticky_tone(unsigned hz, unsigned ms);
size_t sticky_mic_read(int16_t *samples, size_t count);
bool sticky_mic_enable(bool enable);
uint32_t sticky_sd_capacity(void);
#ifdef __cplusplus
}
#endif
