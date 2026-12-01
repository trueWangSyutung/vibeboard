#pragma once

#include "vibe_model.h"

bool vibe_storage_mount(void);

// 挂载失败时（多半是卡不是 FAT32）由用户手动触发：会清空整张卡
bool vibe_storage_format(void);

// 卡是否挂载成功；容量单位 MB（0 表示读不到）
bool vibe_storage_ready(void);
void vibe_storage_space(uint64_t *total_mb, uint64_t *free_mb);
bool vibe_storage_load(char *buffer, size_t capacity, VibeSnapshot *out);
void vibe_storage_save(const char *line, size_t size, int64_t timestamp, bool has_notifications);
