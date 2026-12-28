#pragma once

#include <stdbool.h>
#include <stdint.h>

enum pointer_ble_start_failure {
    POINTER_BLE_START_OK, POINTER_BLE_START_DISABLED, POINTER_BLE_START_INIT,
    POINTER_BLE_START_NAME, POINTER_BLE_START_GATT_COUNT, POINTER_BLE_START_GATT_ADD,
};
bool pointer_ble_start(void);
enum pointer_ble_start_failure pointer_ble_start_diagnostic(int *code);
void pointer_ble_stop(void);
void pointer_ble_poll(void);
bool pointer_ble_ready(void);
bool pointer_ble_leader_active(void);
void pointer_ble_leader_sample(uint8_t keys, uint8_t zone);
bool pointer_ble_touch_ready(void);
bool pointer_ble_send_touch(bool down, uint16_t x, uint16_t y);
bool pointer_ble_send(uint8_t buttons, int8_t dx, int8_t dy);

void pointer_ble_settings_init(void);
bool pointer_ble_allowed(void);
bool pointer_ble_set_allowed(bool allowed);
const char *pointer_ble_status(void);
