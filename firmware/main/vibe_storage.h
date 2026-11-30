#pragma once

#include "vibe_model.h"

bool vibe_storage_mount(void);
bool vibe_storage_load(char *buffer, size_t capacity, VibeSnapshot *out);
void vibe_storage_save(const char *line, size_t size, int64_t timestamp, bool has_notifications);
