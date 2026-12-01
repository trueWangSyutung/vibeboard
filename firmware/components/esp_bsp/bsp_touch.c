/*
 * AXS15231B 触摸（I2C 0x3B）
 *
 * 协议（读 14 字节）：
 *   data[0]    手势
 *   data[1]    触摸点数（0 表示抬手）
 *   每点 6 字节： [0]=事件(高4位)+X高4位, [1]=X低8位,
 *                 [2]=ID(高4位)+Y高4位,  [3]=Y低8位, [4]=压力, [5]=面积
 *
 * 注意：原厂示例里的 "data[2]==0 直接丢弃" 会把所有 X<256 的点过滤掉，
 * 且抬手时不复位点数，导致触摸时灵时不灵甚至一直卡在按下状态，这里已重写。
 */
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_vendor.h"
#include "esp_lcd_panel_ops.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#include "bsp_touch.h"
#include "bsp_i2c.h"

static const char *TAG = "bsp.touch";

static uint16_t g_rotation = 0;   // 0/1/2/3
static uint16_t g_width = 0;      // 旋转后的逻辑宽
static uint16_t g_height = 0;     // 旋转后的逻辑高
static uint16_t g_raw_w = 320;    // 触摸原始坐标宽
static uint16_t g_raw_h = 480;    // 触摸原始坐标高

static i2c_master_dev_handle_t dev_handle;
static bool g_single_point;

touch_data_t g_touch_data;

static esp_err_t touch_read_raw(uint8_t *data, bool single_point)
{
    // Waveshare: combined transfer for two points. Espressif: separate
    // transactions with an eight-byte response for one point.
    const size_t len = single_point ? 8 : 14;
    const uint8_t cmd[] = {0xb5, 0xab, 0xa5, 0x5a, 0, 0, 0, len, 0, 0, 0};
    if (!bsp_i2c_lock(20)) {
        return ESP_ERR_TIMEOUT;
    }

    esp_err_t err;
    if (single_point) {
        err = i2c_master_transmit(dev_handle, cmd, sizeof(cmd), 60);
        if (err == ESP_OK) {
            err = i2c_master_receive(dev_handle, data, len, 60);
        }
    } else {
        err = i2c_master_transmit_receive(dev_handle, cmd, sizeof(cmd), data, len, 60);
    }
    bsp_i2c_unlock();
    return err;
}

static bool touch_frame_valid(const uint8_t *data, bool single_point)
{
    const size_t len = single_point ? 8 : 14;
    if (data[0] == 0xff || data[1] > (single_point ? 1 : MAX_TOUCH_MAX_POINTS)) {
        return false;
    }
    // 实板异常时曾整帧返回 0x02；全零是正常的无触摸帧。
    for (size_t i = 1; i < len; ++i) {
        if (data[i] != data[0]) {
            return true;
        }
    }
    return data[0] == 0;
}

void bsp_touch_read(void)
{
    uint8_t data[14] = {0};

    // 先清 0：只要这一帧没读到有效点（抬手 / I2C 出错），LVGL 立刻收到 RELEASED
    g_touch_data.touch_num = 0;

    esp_err_t err = touch_read_raw(data, g_single_point);
    if (err != ESP_OK || !touch_frame_valid(data, g_single_point)) {
#if CONFIG_VIBE_TP_DEBUG
        // 空闲时驱动会周期性读不到有效报文，按时间节流，避免把日志刷满
        static uint32_t err_cnt;
        static int64_t last_log_us;
        err_cnt++;
        const int64_t now_us = esp_timer_get_time();
        if (now_us - last_log_us > 60 * 1000 * 1000LL) {
            last_log_us = now_us;
            ESP_LOGW(TAG, "读触摸失败: %s（累计 %u 次，节流 60s）",
                     err == ESP_OK ? "无效报文" : esp_err_to_name(err), (unsigned)err_cnt);
        }
#endif
        return;
    }

    uint8_t points = data[1];
    if (points == 0) {
        return;
    }

    uint8_t valid = 0;
    for (uint8_t i = 0; i < points; i++) {
        const uint8_t *p = &data[2 + 6 * i];
        uint16_t x = (uint16_t)(((p[0] & 0x0F) << 8) | p[1]);
        uint16_t y = (uint16_t)(((p[2] & 0x0F) << 8) | p[3]);

        // 全 1 是控制器常见的空闲/无效值
        if (x >= 0x0FF0 || y >= 0x0FF0) {
            continue;
        }
        g_touch_data.coords[valid].x = x;
        g_touch_data.coords[valid].y = y;
        valid++;
    }
    g_touch_data.touch_num = valid;

#if CONFIG_VIBE_TP_DEBUG
    static uint8_t last_valid = 0;
    static uint32_t hold_cnt = 0;
    if (valid > 0) {
        if (last_valid == 0 || (++hold_cnt % 15) == 0) {
            ESP_LOGI(TAG, "触点 %u 个 | 帧 %02X %02X %02X %02X %02X %02X | 原始 (%u, %u)",
                     valid, data[0], data[1], data[2], data[3], data[4], data[5],
                     (unsigned)g_touch_data.coords[0].x, (unsigned)g_touch_data.coords[0].y);
        }
    } else {
        hold_cnt = 0;
    }
    last_valid = valid;
#endif
}

bool bsp_touch_probe(void)
{
    uint8_t data[14] = {0};
    const esp_err_t factory_err = touch_read_raw(data, false);
    if (factory_err == ESP_OK && touch_frame_valid(data, false)) {
        ESP_LOGI(TAG, "Waveshare: 400 kHz, 11-byte command, 14-byte frame");
        return true;
    }

    const esp_err_t single_err = touch_read_raw(data, true);
    if (single_err == ESP_OK && touch_frame_valid(data, true)) {
        g_single_point = true;
        ESP_LOGI(TAG, "Espressif: 400 kHz, 11-byte command, 8-byte frame");
        return true;
    }

    ESP_LOGW(TAG, "Waveshare 14-byte frame: %s, Espressif 8-byte frame: %s",
             factory_err == ESP_OK ? "无效报文" : esp_err_to_name(factory_err),
             single_err == ESP_OK ? "无效报文" : esp_err_to_name(single_err));
    return false;
}

static uint16_t scale_axis(uint16_t v, uint16_t src_max, uint16_t dst_max)
{
    if (src_max == 0) {
        src_max = 1;
    }
    if (v > src_max) {
        v = src_max;
    }
    uint32_t out = (uint32_t)v * dst_max / src_max;
    return (uint16_t)(out > dst_max ? dst_max : out);
}

bool bsp_touch_get_coordinates(touch_data_t *touch_data)
{
    if (touch_data == NULL || g_touch_data.touch_num == 0) {
        return false;
    }

    uint16_t rw = g_raw_w ? g_raw_w : 1;
    uint16_t rh = g_raw_h ? g_raw_h : 1;

    for (int i = 0; i < g_touch_data.touch_num; i++) {
        uint16_t rx = g_touch_data.coords[i].x;
        uint16_t ry = g_touch_data.coords[i].y;
        if (rx >= rw) rx = rw - 1;
        if (ry >= rh) ry = rh - 1;

        uint16_t lx, ly;
        switch (g_rotation) {
        case 1:  // 90°：原生竖屏 (x,y) -> 逻辑横屏 (y, 宽-1-x)
            lx = scale_axis(ry, rh - 1, g_width - 1);
            ly = scale_axis((uint16_t)(rw - 1 - rx), rw - 1, g_height - 1);
            break;
        case 2:  // 180°
            lx = scale_axis((uint16_t)(rw - 1 - rx), rw - 1, g_width - 1);
            ly = scale_axis((uint16_t)(rh - 1 - ry), rh - 1, g_height - 1);
            break;
        case 3:  // 270°
            lx = scale_axis((uint16_t)(rh - 1 - ry), rh - 1, g_width - 1);
            ly = scale_axis(rx, rw - 1, g_height - 1);
            break;
        default: // 0°
            lx = scale_axis(rx, rw - 1, g_width - 1);
            ly = scale_axis(ry, rh - 1, g_height - 1);
            break;
        }
        touch_data->coords[i].x = lx;
        touch_data->coords[i].y = ly;
    }
    return true;
}

void bsp_touch_init(i2c_master_bus_handle_t bus_handle, uint16_t width, uint16_t height,
                    uint16_t rotation, uint16_t raw_width, uint16_t raw_height)
{
    g_rotation = rotation;
    g_width = width;
    g_height = height;
    g_raw_w = raw_width ? raw_width : width;
    g_raw_h = raw_height ? raw_height : height;
    g_single_point = false;

    i2c_device_config_t dev_cfg = {};
    dev_cfg.dev_addr_length = I2C_ADDR_BIT_LEN_7;
    dev_cfg.device_address = I2C_AXS15231B_ADDRESS;
    dev_cfg.scl_speed_hz = 400000;
    ESP_ERROR_CHECK(i2c_master_bus_add_device(bus_handle, &dev_cfg, &dev_handle));

    ESP_LOGI(TAG, "初始化：逻辑 %ux%u，旋转 %u，原始坐标 %ux%u",
             g_width, g_height, g_rotation, g_raw_w, g_raw_h);
}
