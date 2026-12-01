#include "vibe_link.h"
#include "vibe_board.h"
#include "vibe_storage.h"

#include <stdio.h>
#include <string.h>
#include <stdlib.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "sdkconfig.h"

#include "driver/gpio.h"

#if CONFIG_VIBE_LINK_UART0
#include "driver/uart.h"
#else
#include "driver/usb_serial_jtag.h"
#endif

static const char *TAG = "vibe.link";

#define LINK_TASK_STACK  6144
#define LINK_BUF_SIZE    8192

static SemaphoreHandle_t s_mutex;
static VibeSnapshot      s_snap;
static VibeNewsDetail    s_detail;
static int64_t           s_detail_us;
static int64_t           s_last_rx_us;   // 单调时钟，微秒
static uint32_t          s_packets;
static bool              s_started;

static void store_snapshot(VibeSnapshot &&snap)
{
    if (xSemaphoreTake(s_mutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        s_snap = std::move(snap);
        s_last_rx_us = esp_timer_get_time();
        s_packets++;
        xSemaphoreGive(s_mutex);
    }
}

bool vibe_bus_get(VibeSnapshot *out, int64_t *last_rx_ms, uint32_t *packets)
{
    if (!s_mutex) return false;
    bool ok = false;
    if (xSemaphoreTake(s_mutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        if (out) *out = s_snap;
        if (last_rx_ms) *last_rx_ms = s_last_rx_us / 1000;
        if (packets) *packets = s_packets;
        ok = true;
        xSemaphoreGive(s_mutex);
    }
    return ok;
}

bool vibe_bus_detail(VibeNewsDetail *out, int64_t *at_ms)
{
    if (!s_mutex) return false;
    bool ok = false;
    if (xSemaphoreTake(s_mutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        if (out && s_detail.valid) {
            *out = s_detail;
            ok = true;
        }
        if (at_ms) *at_ms = s_detail_us / 1000;
        xSemaphoreGive(s_mutex);
    }
    return ok;
}

static void store_detail(VibeNewsDetail &&detail)
{
    if (xSemaphoreTake(s_mutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        s_detail = std::move(detail);
        s_detail_us = esp_timer_get_time();
        xSemaphoreGive(s_mutex);
    }
}

bool vibe_link_send(const char *json)
{
    if (!json || !*json) return false;
    size_t len = strlen(json);
    char buf[VIBE_MAX_LINE + 8];
    if (len + 1 >= sizeof(buf)) len = sizeof(buf) - 2;
    memcpy(buf, json, len);
    buf[len++] = '\n';
#if CONFIG_VIBE_LINK_UART0
    return uart_write_bytes(UART_NUM_0, buf, len) == (int)len;
#else
    return usb_serial_jtag_write_bytes((const uint8_t *)buf, len, pdMS_TO_TICKS(100)) == (int)len;
#endif
}

void vibe_link_cmd(const char *key, int id)
{
    char buf[96];
    if (id >= 0) {
        snprintf(buf, sizeof(buf), "{\"ev\":\"cmd\",\"k\":\"%s\",\"id\":%d}", key, id);
    } else {
        snprintf(buf, sizeof(buf), "{\"ev\":\"cmd\",\"k\":\"%s\"}", key);
    }
    vibe_link_send(buf);
}

void vibe_link_ack(const char *id)
{
    char buf[96];
    snprintf(buf, sizeof(buf), "{\"ev\":\"ack\",\"id\":\"%s\"}", id ? id : "");
    vibe_link_send(buf);
}

bool vibe_link_alive(void)
{
    if (!s_mutex) return false;
    int64_t last_us = 0;
    if (xSemaphoreTake(s_mutex, pdMS_TO_TICKS(20)) == pdTRUE) {
        last_us = s_last_rx_us;
        xSemaphoreGive(s_mutex);
    }
    if (last_us == 0) return false;
    return (esp_timer_get_time() - last_us) < 3000000LL; // 3s 心跳超时
}

// 逐字节喂入行缓冲，遇到 \n 就解析一条
static void feed_bytes(const char *data, int len, char *line, size_t *line_len)
{
    for (int i = 0; i < len; i++) {
        char c = data[i];
        if (c == '\n') {
            size_t n = *line_len;
            *line_len = 0;
            while (n > 0 && (line[n - 1] == '\r' || line[n - 1] == ' ')) {
                line[--n] = '\0';
            }
            if (n < 2 || line[0] != '{') continue;   // 忽略空行/日志
            VibeNewsDetail detail;
            if (vibe_parse_detail(line, n, &detail)) {
                ESP_LOGI(TAG, "资讯正文 #%d 已到达（%u 字节）", detail.id, (unsigned)detail.body.size());
                store_detail(std::move(detail));
                continue;
            }
            VibeSnapshot snap;
            if (vibe_parse_snapshot(line, n, &snap)) {
                vibe_board_sync_rtc(snap.ts);
                const int64_t timestamp = snap.ts;
                const bool has_notifications = snap.notification_count >= 0;
                static int last_notif_count = -2;
                if (has_notifications && snap.notification_count != last_notif_count) {
                    last_notif_count = snap.notification_count;
                    ESP_LOGI(TAG, "通知 %d 条，最新：%s · %s", last_notif_count,
                             snap.notifications.empty() ? "-" : snap.notifications[0].app.c_str(),
                             snap.notifications.empty() ? "" : snap.notifications[0].title.c_str());
                }
                store_snapshot(std::move(snap));
                vibe_storage_save(line, n, timestamp, has_notifications);
            } else {
                ESP_LOGW(TAG, "JSON 解析失败 (%u 字节)", (unsigned)n);
            }
        } else if (c == '\r') {
            // 吃掉 CR，等 LF
        } else if (*line_len < VIBE_MAX_LINE - 1) {
            line[(*line_len)++] = c;
        } else {
            *line_len = 0;   // 超长行直接丢弃
        }
    }
}

static void link_task(void *arg)
{
    char *line = (char *)malloc(VIBE_MAX_LINE);
    if (!line) {
        ESP_LOGE(TAG, "行缓冲分配失败");
        vTaskDelete(NULL);
        return;
    }
    size_t line_len = 0;
    if (vibe_storage_mount()) {
        VibeSnapshot cached;
        if (vibe_storage_load(line, VIBE_MAX_LINE, &cached) &&
            xSemaphoreTake(s_mutex, pdMS_TO_TICKS(100)) == pdTRUE) {
            s_snap = std::move(cached);
            xSemaphoreGive(s_mutex);
        }
    }
    uint8_t *chunk = (uint8_t *)malloc(512);
    if (!chunk) {
        free(line);
        vTaskDelete(NULL);
        return;
    }

#if CONFIG_VIBE_LINK_UART0
    ESP_LOGI(TAG, "接收任务启动 (UART0)");
#else
    ESP_LOGI(TAG, "接收任务启动 (USB-Serial-JTAG)");
#endif

    while (true) {
        int n = 0;
#if CONFIG_VIBE_LINK_UART0
        n = uart_read_bytes(UART_NUM_0, chunk, 512, pdMS_TO_TICKS(20));
#else
        n = usb_serial_jtag_read_bytes(chunk, 512, pdMS_TO_TICKS(20));
#endif
        if (n > 0) {
            feed_bytes((const char *)chunk, n, line, &line_len);
        } else {
            vTaskDelay(pdMS_TO_TICKS(10));
        }
    }
}

esp_err_t vibe_link_start(void)
{
    if (s_started) return ESP_OK;

    s_mutex = xSemaphoreCreateMutex();
    if (!s_mutex) return ESP_ERR_NO_MEM;

#if CONFIG_VIBE_LINK_UART0
    esp_err_t err = uart_driver_install(UART_NUM_0, 8192, 0, 0, NULL, 0);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "UART0 驱动安装失败: %s", esp_err_to_name(err));
        return err;
    }
#else
    usb_serial_jtag_driver_config_t cfg = {};
    cfg.tx_buffer_size = 1024;
    cfg.rx_buffer_size = 4096;
    esp_err_t err = usb_serial_jtag_driver_install(&cfg);
    if (err == ESP_ERR_INVALID_STATE) {
        // console 已经以 USB-Serial-JTAG 输出日志，驱动已装好，直接复用
        ESP_LOGI(TAG, "USB-Serial-JTAG 驱动已由 console 安装，复用现有驱动");
        err = ESP_OK;
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "USB-Serial-JTAG 驱动安装失败: %s", esp_err_to_name(err));
        return err;
    }
#endif

    BaseType_t ok = xTaskCreate(link_task, "vibe_link", LINK_TASK_STACK, NULL, 9, NULL);
    if (ok != pdPASS) return ESP_ERR_NO_MEM;

    s_started = true;
    vibe_link_send("{\"ev\":\"ready\",\"fw\":\"1.4.0\"}");
    return ESP_OK;
}
