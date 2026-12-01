// 相册：PSRAM 双缓冲，PC 把照片压成 RGB565 直接推过来，设备不解码
#pragma once

#include <stdint.h>
#include <stddef.h>
#include "lvgl.h"

#define VIBE_PHOTO_W 480
#define VIBE_PHOTO_H 294
#define VIBE_PHOTO_BYTES ((size_t)VIBE_PHOTO_W * VIBE_PHOTO_H * 2)

// 分配两块 PSRAM 缓冲（约 275KB ×2），失败返回 false（没有 PSRAM 就只显示时钟）
bool vibe_photo_init(void);

// 开始接收一张图，返回可写入的缓冲首地址；尺寸不合法或未初始化返回 NULL
uint8_t *vibe_photo_begin(int w, int h);

// 校验 CRC32 并切换到这张图；失败则丢弃（保留上一张）
bool vibe_photo_commit(uint32_t crc);

// 中断接收（超时或链路断开）
void vibe_photo_abort(void);

// 当前可显示的图像，未就绪返回 NULL
const lv_img_dsc_t *vibe_photo_dsc(void);

// 每换一张 +1，UI 用它判断要不要重画
uint32_t vibe_photo_seq(void);

// 丢掉当前照片（回到纯色时钟页）
void vibe_photo_clear(void);
