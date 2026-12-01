#include <stdio.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "sdkconfig.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"

#include "lvgl.h"
#include "lv_port.h"

#include "bsp_i2c.h"
#include "bsp_touch.h"

#include "vibe_board.h"
#include "vibe_ui.h"
#include "vibe_link.h"
#include "vibe_photo.h"
#include "vibe_ident.h"

static const char *TAG = "vibe.main";

extern esp_lcd_panel_io_handle_t g_lcd_io_handle;
extern esp_lcd_panel_handle_t g_lcd_panel_handle;

static void touchpad_read(lv_indev_drv_t *indev_drv, lv_indev_data_t *data)
{
    static lv_coord_t last_x = 0;
    static lv_coord_t last_y = 0;
    static bool was_pressed = false;
    static int press_count = 0;

    (void)indev_drv;
    bsp_touch_read();
    touch_data_t td;
    bool pressed = bsp_touch_get_coordinates(&td);
    if (pressed) {
        last_x = td.coords[0].x;
        last_y = td.coords[0].y;
        data->state = LV_INDEV_STATE_PR;
        if (!was_pressed) {
            press_count++;
#if CONFIG_VIBE_TP_DEBUG
            ESP_LOGI(TAG, "触摸按下 #%d -> (%d, %d)", press_count, (int)last_x, (int)last_y);
#else
            if (press_count == 1) {
                ESP_LOGI(TAG, "触摸正常：(%d, %d)", (int)last_x, (int)last_y);
            }
#endif
        }
    } else {
        data->state = LV_INDEV_STATE_REL;
    }
    was_pressed = pressed;
    data->point.x = last_x;
    data->point.y = last_y;
}

static void lv_port_init(void)
{
    lvgl_port_cfg_t port_cfg = {};
    port_cfg.task_priority = 5;
    port_cfg.task_stack = 1024 * 8;
    port_cfg.task_affinity = 1;
    port_cfg.task_max_sleep_ms = 500;
    port_cfg.timer_period_ms = 5;
    ESP_ERROR_CHECK(lvgl_port_init(&port_cfg));

    lvgl_port_display_cfg_t disp_cfg = {};
    disp_cfg.io_handle = g_lcd_io_handle;
    disp_cfg.panel_handle = g_lcd_panel_handle;
    disp_cfg.buffer_size = VIBE_UI_H_RES * VIBE_UI_V_RES;
    disp_cfg.sw_rotate = VIBE_LCD_ROTATION;
    disp_cfg.hres = VIBE_UI_H_RES;
    disp_cfg.vres = VIBE_UI_V_RES;
    disp_cfg.trans_size = VIBE_UI_H_RES * VIBE_UI_V_RES / 10;
    disp_cfg.draw_wait_cb = NULL;
    disp_cfg.flags.buff_dma = false;
    disp_cfg.flags.buff_spiram = true;

    lv_disp_t *disp = lvgl_port_add_disp(&disp_cfg);
    if (!disp) {
        ESP_LOGE(TAG, "LVGL 显示注册失败");
        return;
    }

    static lv_indev_drv_t indev_drv;
    lv_indev_drv_init(&indev_drv);
    indev_drv.type = LV_INDEV_TYPE_POINTER;
    indev_drv.disp = disp;
    indev_drv.read_cb = touchpad_read;
    lv_indev_drv_register(&indev_drv);
}

extern "C" void app_main(void)
{
    ESP_LOGI(TAG, "VibeBoard 启动");
    vibe_ident_log();

    vibe_board_init();
    vibe_photo_init();          // 上电就把相册双缓冲占住，避免运行中 PSRAM 碎片
    lv_port_init();
    vibe_ui_init();

    esp_err_t err = vibe_link_start();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "数据链路启动失败: %s", esp_err_to_name(err));
    }

    ESP_LOGI(TAG, "就绪：等待电脑端每秒推送的 JSON Lines 快照");
}
