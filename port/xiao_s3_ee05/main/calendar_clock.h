#pragma once

#include <stdbool.h>
#include <stdint.h>

void calendar_clock_init(void);
void calendar_clock_sync(void);
bool calendar_clock_synced(void);
uint32_t calendar_clock_seconds_until_midnight(void);
void calendar_clock_date(uint16_t *year, uint8_t *month, uint8_t *day);
