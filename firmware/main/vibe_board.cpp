#include "vibe_board.h"

#include <stdio.h>
#include <string.h>
#include <time.h>
#include <sys/time.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_check.h"
#include "nvs_flash.h"
#include "nvs.h"
#include "sdkconfig.h"
#include "esp_io_expander_tca9554.h"

#include "bsp_i2c.h"
#include "bsp_display.h"
#include "bsp_touch.h"
#include "bsp_pcf85063.h"
#include "bsp_axp2101.h"

extern XPowersPMU power;

esp_lcd_panel_io_handle_t g_lcd_io_handle = NULL;
esp_lcd_panel_handle_t g_lcd_panel_handle = NULL;

static const char *TAG = "vibe.board";

static i2c_master_bus_handle_t s_i2c;
static esp_io_expander_handle_t s_expander;
static bool s_pmu_ok;
static bool s_rtc_ok;
static uint8_t s_brightness = 100;

// 触摸复位脚挂在 TCA9554 的 P1 上：拉低再拉高完成一次硬复位
static esp_err_t touch_reset_via_expander(void)
{
    ESP_RETURN_ON_ERROR(esp_io_expander_new_i2c_tca9554(s_i2c,
                        ESP_IO_EXPANDER_I2C_TCA9554_ADDRESS_000, &s_expander),
                        TAG, "TCA9554 初始化失败");
    ESP_RETURN_ON_ERROR(esp_io_expander_set_dir(s_expander, IO_EXPANDER_PIN_NUM_1,
                        IO_EXPANDER_OUTPUT), TAG, "TCA9554 P1 方向设置失败");
    ESP_RETURN_ON_ERROR(esp_io_expander_set_level(s_expander, IO_EXPANDER_PIN_NUM_1, 0),
                        TAG, "TCA9554 P1 拉低失败");
    vTaskDelay(pdMS_TO_TICKS(100));
    ESP_RETURN_ON_ERROR(esp_io_expander_set_level(s_expander, IO_EXPANDER_PIN_NUM_1, 1),
                        TAG, "TCA9554 P1 拉高失败");
    vTaskDelay(pdMS_TO_TICKS(200));
    return ESP_OK;
}

static void probe_touch_address(const char *stage)
{
    const esp_err_t err = i2c_master_probe(s_i2c, I2C_AXS15231B_ADDRESS, 30);
    ESP_LOGI(TAG, "%s，I2C 0x%02X 地址探测：%s",
             stage, I2C_AXS15231B_ADDRESS, esp_err_to_name(err));
}

static void i2c_bus_scan(void)
{
    char buf[160] = {0};
    int n = 0;
    for (uint8_t addr = 0x08; addr < 0x78; addr++) {
        if (i2c_master_probe(s_i2c, addr, 30) == ESP_OK) {
            if (n < (int)sizeof(buf) - 8) {
                n += snprintf(buf + n, sizeof(buf) - n, " 0x%02X", addr);
            }
        }
    }
    ESP_LOGI(TAG, "I2C 扫描：%s", n ? buf : "（无设备应答）");
}

void vibe_board_init(void)
{
    setenv("TZ", "CST-8", 1);
    tzset();
    if (nvs_flash_init() == ESP_OK) {
        nvs_handle_t nvs;
        if (nvs_open("vibe", NVS_READONLY, &nvs) == ESP_OK) {
            uint8_t value;
            if (nvs_get_u8(nvs, "brightness", &value) == ESP_OK && value >= 10 && value <= 100) {
                s_brightness = value;
            }
            nvs_close(nvs);
        }
    }

    s_i2c = bsp_i2c_init();
    i2c_bus_scan();

    // 电源管理：失败不致命，只是读不到电量
    s_pmu_ok = (bsp_axp2101_init(s_i2c) == ESP_OK);
    if (!s_pmu_ok) {
        ESP_LOGW(TAG, "AXP2101 初始化失败，电量显示将不可用");
    }

    const esp_err_t touch_reset_err = touch_reset_via_expander();
    probe_touch_address(touch_reset_err == ESP_OK ? "触摸复位完成" : "触摸复位失败");

    bsp_display_init(&g_lcd_io_handle, &g_lcd_panel_handle, VIBE_LCD_H_RES * VIBE_LCD_V_RES);
    probe_touch_address("LCD 初始化完成");
    // 逻辑分辨率已经是横屏尺寸，触摸按 90° 映射
    bsp_touch_init(s_i2c, VIBE_UI_H_RES, VIBE_UI_V_RES,
                   VIBE_LCD_ROTATION == LV_DISP_ROT_90 ? 1 :
                   (VIBE_LCD_ROTATION == LV_DISP_ROT_180 ? 2 :
                   (VIBE_LCD_ROTATION == LV_DISP_ROT_270 ? 3 : 0)),
                   CONFIG_VIBE_TP_RAW_W, CONFIG_VIBE_TP_RAW_H);
    if (!bsp_touch_probe()) {
        ESP_LOGW(TAG, "触摸报文读取失败，请对照复位与 LCD 初始化后的地址探测结果");
    }

    bsp_display_brightness_init();

    bsp_pcf85063_init(s_i2c);
    struct tm tm_now = {};
    s_rtc_ok = bsp_pcf85063_get_time(&tm_now) && (tm_now.tm_year + 1900) >= 2024;

    ESP_LOGI(TAG, "板级初始化完成（RTC %s，PMU %s）",
             s_rtc_ok ? "有效" : "无效", s_pmu_ok ? "在线" : "离线");
}

bool vibe_board_clock(char *out, size_t len)
{
    if (!out || len < 6) return false;
    struct tm tm_now = {};
    time_t now = time(nullptr);
    if (now >= 1704067200 && localtime_r(&now, &tm_now)) {
        return strftime(out, len, "%H:%M", &tm_now) != 0;
    }
    if (bsp_pcf85063_get_time(&tm_now)) {
        int year = tm_now.tm_year + 1900;
        if (year >= 2024) {
            snprintf(out, len, "%02d:%02d", tm_now.tm_hour, tm_now.tm_min);
            return true;
        }
    }
    snprintf(out, len, "--:--");
    return false;
}

bool vibe_board_datetime(struct tm *out)
{
    if (!out) return false;
    const time_t now = time(nullptr);
    if (now < 1704067200) return false;          // 2024-01-01 之前视为未校准
    return localtime_r(&now, out) != nullptr;
}

int vibe_pref_get(const char *key, int def)
{
    nvs_handle_t nvs;
    int8_t value = 0;
    if (nvs_open("vibe", NVS_READONLY, &nvs) != ESP_OK) return def;
    esp_err_t err = nvs_get_i8(nvs, key, &value);
    nvs_close(nvs);
    return err == ESP_OK ? (int)value : def;
}

void vibe_pref_set(const char *key, int value)
{
    nvs_handle_t nvs;
    if (nvs_open("vibe", NVS_READWRITE, &nvs) != ESP_OK) return;
    if (nvs_set_i8(nvs, key, (int8_t)(value ? 1 : 0)) == ESP_OK) {
        nvs_commit(nvs);
    }
    nvs_close(nvs);
}

int vibe_board_battery(bool *charging){
    if (charging) *charging = false;
    if (!s_pmu_ok) return -1;

    bool chg = false;
    int pct = -1;
    if (power.isBatteryConnect()) {
        pct = power.getBatteryPercent();
        chg = power.isCharging();
    }
    if (pct < 0 || pct > 100) pct = -1;
    if (charging) *charging = chg;
    return pct;
}

void vibe_board_sync_rtc(int64_t epoch_sec)
{
    if (epoch_sec < 1704067200LL || epoch_sec >= 4102444800LL) return;
    const time_t now = time(nullptr);
    if (llabs((long long)now - epoch_sec) <= 2) return;
    time_t t = (time_t)epoch_sec;
    const struct timeval tv = {.tv_sec = t, .tv_usec = 0};
    if (settimeofday(&tv, nullptr) != 0) return;
    struct tm tm_local = {};
    localtime_r(&t, &tm_local);
    if (bsp_i2c_lock(100)) {
        bsp_pcf85063_set_time(&tm_local);
        bsp_i2c_unlock();
    }
    ESP_LOGI(TAG, "已用 PC 时间戳校准 RTC");
}

void vibe_board_set_brightness(uint8_t percent)
{
    s_brightness = percent < 10 ? 10 : percent > 100 ? 100 : percent;
    bsp_display_set_brightness(s_brightness);
}

uint8_t vibe_board_brightness(void)
{
    return s_brightness;
}

void vibe_board_save_brightness(void)
{
    nvs_handle_t nvs;
    if (nvs_open("vibe", NVS_READWRITE, &nvs) != ESP_OK) return;
    if (nvs_set_u8(nvs, "brightness", s_brightness) == ESP_OK) {
        nvs_commit(nvs);
    }
    nvs_close(nvs);
}
