#pragma once

#include <stdbool.h>
#include <stdint.h>

const char *nerve_trial_boot(const char *previous, bool maintenance);
bool nerve_action(uint8_t action, uint8_t mode, uint32_t token, const char *current);
bool nerve_local_stage(uint8_t mode, const char *current);
bool nerve_local_pending(void);
bool nerve_local_confirm(const char *current);
