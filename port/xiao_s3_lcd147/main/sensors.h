#ifndef BODY_SENSORS_H
#define BODY_SENSORS_H

#include <stdbool.h>
#include <stdint.h>

#include "driver/i2c_master.h"
#include "session.h"

/* 全部神经末梢:IMU/按钮/电池/麦克风/背光。openring sensors.c 的 body 裁剪版。*/

/* 协议事件子命令 id */
#define BODY_MSG_IMU_ID 0x03
#define BODY_MSG_BTN_ID 0x04
#define BODY_MSG_BATT_ID 0x05
#define BODY_MSG_SOUND_ID 0x06
#define BODY_MSG_BL_ID 0x03 /* CMD:背光 */

void sensors_init(i2c_master_bus_handle_t i2c_bus);
void sensors_poll(const body_session_cfg_t *cfg);
void sensors_report_battery(const body_session_cfg_t *cfg);
uint8_t sensors_batt_pct(void);
void sensors_set_backlight(uint8_t pct);

bool sensors_imu_ok(void);
void sensors_imu104_request(void);
bool sensors_imu104_active(void);
void sensors_imu104_stop(void);
int sensors_imu104_pump(const body_session_cfg_t *cfg);
bool sensors_read_motion(int gyro[3], int accel[3]);
bool sensors_mic_ok(void);
unsigned sensors_mic_level(void);
unsigned sensors_backlight_level(void);
uint16_t sensors_battery_mv(void);
/* One sample: millivolts in bits 0–15 and estimated percentage in bits 16–23. */
uint32_t sensors_battery_reading(void);

void sensors_ear_mode(bool on);
void sensors_local_mic(bool on);
bool sensors_local_pcm(int16_t samples[320]);
uint32_t sensors_ear_dropped(void);
int sensors_ear_pump(const body_session_cfg_t *cfg);

#endif
