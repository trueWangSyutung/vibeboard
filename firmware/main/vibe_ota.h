// 串口 OTA：PC 把 .bin 顺着 USB CDC 推过来，写进另一个 OTA 槽并切换启动
#pragma once

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "esp_err.h"

// 准备接收：选目标槽（当前没在跑的 ota_x），size 必须落在分区容量内
esp_err_t vibe_ota_begin(size_t total);

// 追加一段数据（内部按 8KB 缓冲后写 flash）
esp_err_t vibe_ota_append(const uint8_t *data, size_t len);

// 收完收尾：校验 CRC → esp_ota_end → 切换启动分区。成功后设备需要重启
esp_err_t vibe_ota_finish(uint32_t crc, char *err, size_t err_len);

void vibe_ota_abort(void);
bool vibe_ota_active(void);
int  vibe_ota_progress(void);      // 0-100，未在升级时返回 0
size_t vibe_ota_bytes(void);       // 已写入字节
