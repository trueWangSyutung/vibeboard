// 设备身份：序列号、固件版本、运行分区
#pragma once

const char *vibe_ident_sn(void);     // VB-1A2B-3C4D（由芯片 MAC 派生，唯一且只读）
const char *vibe_ident_fw(void);     // 1.5.0
const char *vibe_ident_slot(void);   // ota_0 / ota_1
const char *vibe_ident_hw(void);     // ESP32-S3 · 16MB Flash · 8MB PSRAM

void vibe_ident_log(void);
