// 板级支持：I2C / 显示屏 / 触摸 / RTC / 电源
#pragma once

#include <stdint.h>
#include <stddef.h>
#include <time.h>
#include "esp_err.h"
#include "lvgl.h"

#define VIBE_LCD_H_RES   320   // 面板原生分辨率（竖屏）
#define VIBE_LCD_V_RES   480
#define VIBE_LCD_ROTATION LV_DISP_ROT_90  // 转成 480x320 横屏
#define VIBE_UI_H_RES    480
#define VIBE_UI_V_RES    320

// 初始化 I2C、电源、IO 扩展器、LCD、触摸、背光、RTC
void vibe_board_init(void);

// 读取 RTC 时间，格式 "HH:MM"；时间无效时返回 false
bool vibe_board_clock(char *out, size_t len);

// 取本地时间（含秒），未校准 PC 时间时返回 false
bool vibe_board_datetime(struct tm *out);

// 设备偏好（NVS）：开关类设置，掉电保留
int  vibe_pref_get(const char *key, int def);
void vibe_pref_set(const char *key, int value);

// 电池电量（0-100），无电池返回 -1
int  vibe_board_battery(bool *charging);

// 用 PC 的时间戳校准 RTC（仅在 RTC 未初始化时调用）
void vibe_board_sync_rtc(int64_t epoch_sec);

void vibe_board_set_brightness(uint8_t percent);
uint8_t vibe_board_brightness(void);
void vibe_board_save_brightness(void);
