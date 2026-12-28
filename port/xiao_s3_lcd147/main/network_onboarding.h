#pragma once
#include <stdbool.h>
#include <stddef.h>

bool network_onboarding_pending(void);
bool network_onboarding_creds(char *ssid, size_t ssid_size, char *password, size_t password_size);
bool network_onboarding_lens(char host[16], char token[33]);
bool network_onboarding_stage(const char *value);
bool network_onboarding_announce(const char *ip, char *message, size_t size);
bool network_onboarding_commit(const char *ip, const char *proof);
void network_onboarding_timeout(void *unused);
