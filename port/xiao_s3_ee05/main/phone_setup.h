#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

bool phone_setup_schedule(bool hotspot);
uint8_t phone_setup_boot(bool maintenance);
bool phone_setup_active(void);
uint32_t phone_setup_passkey(void);
const char *phone_setup_hotspot_name(void);
const char *phone_setup_hotspot_key(void);
void phone_setup_start(uint8_t mode);
size_t phone_setup_command(const uint8_t *request, size_t length, uint8_t *reply);
