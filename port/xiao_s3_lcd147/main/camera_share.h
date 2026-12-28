#pragma once

#include "camera_store.h"

bool camera_share_start(const camera_store_t *store, void (*activity)(void));
void camera_share_stop(void);
