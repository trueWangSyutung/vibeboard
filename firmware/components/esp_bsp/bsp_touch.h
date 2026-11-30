#ifndef __BSP_TOUCH_H__
#define __BSP_TOUCH_H__

#include <stdint.h>
#include <stdbool.h>
#include "driver/i2c_master.h"
#include "esp_lcd_axs15231b.h"

#define EXAMPLE_PIN_TP_INT GPIO_NUM_NC
#define EXAMPLE_PIN_TP_RST GPIO_NUM_NC

#define MAX_TOUCH_MAX_POINTS    2

#define I2C_AXS15231B_ADDRESS    (0x3B)

typedef struct{
    uint16_t x;
    uint16_t y;
}coords_t;

typedef struct{
    coords_t coords[MAX_TOUCH_MAX_POINTS];
    uint8_t touch_num;
}touch_data_t;

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 初始化触摸（I2C 设备挂在 bsp_i2c 的同一根总线上）
 *
 * @param bus_handle  I2C 总线
 * @param width       旋转后的逻辑宽度（如横屏 480）
 * @param height      旋转后的逻辑高度（如横屏 320）
 * @param rotation    0/1/2/3 对应 0/90/180/270（顺时针）
 * @param raw_width   触摸芯片原始坐标宽度（面板原生宽，常见 320 或 390）
 * @param raw_height  触摸芯片原始坐标高度（面板原生高，常见 480 或 390）
 */
void bsp_touch_init(i2c_master_bus_handle_t bus_handle, uint16_t width, uint16_t height,
                    uint16_t rotation, uint16_t raw_width, uint16_t raw_height);

/** @brief 探测触摸控制器是否在线（I2C 能否正常读回一帧） */
bool bsp_touch_probe(void);

/** @brief 读一帧触摸数据；没触摸时会把 touch_num 清 0 */
void bsp_touch_read(void);

/** @brief 取旋转 + 缩放后的坐标，返回是否有触摸点 */
bool bsp_touch_get_coordinates(touch_data_t *touch_data);

#ifdef __cplusplus
}
#endif

#endif
