#ifndef BODY_SENSORS_H
#define BODY_SENSORS_H

#include <stdbool.h>
#include <stdint.h>

#include "session.h"

/* EE05 nerve endings: 3 user buttons + battery ADC (no touch/IMU/mic). */


void sensors_init(void);
void sensors_start_buttons(void);
void sensors_button_session(bool enabled);
void sensors_sample_battery(void);
void sensors_poll(const body_session_cfg_t *cfg);
void sensors_timestamp_buttons(bool enabled);
uint8_t sensors_buttons(void);
uint8_t sensors_batt_pct(void);
uint16_t sensors_battery_mv(void);
void sensors_set_backlight(uint8_t pct);

#endif
