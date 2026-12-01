#include "vibe_link.h"
#include "vibe_board.h"
#include "vibe_storage.h"
#include "vibe_photo.h"
#include "vibe_ota.h"
#include "vibe_ident.h"

#include <stdio.h>
#include <string.h>
#include <stdlib.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "esp_log.h"
#include "sdkconfig.h"

#include "driver/gpio.h"

#if CONFIG_VIBE_LINK_UART0
#include "driver/uart.h"
#else
#include "driver/usb_serial_jtag.h"
#endif

static const char *TAG = "vibe.link";

#define LINK_TASK_STACK  8192
#define LINK_BUF_SIZE    8192
#define LINK_RX_CHUNK    2048
#define BLOB_TIMEOUT_US  (15 * 1000 * 1000)   // 15 秒没有新字节就放弃

static SemaphoreHandle_t s_mutex;
static VibeSnapshot      s_snap;
static VibeNewsDetail    s_detail;
static int64_t           s_detail_us;
static int64_t           s_last_rx_us;   // 单调时钟，微秒
static uint32_t          s_packets;
static bool              s_started;
static int               s_req_page = -1;   // PC 要求切页（一次性）
static int64_t           s_announce_us;

/* 二进制接收状态：照片 / 固件都是「一行 JSON 头 + 定长裸数据」 */
enum { RX_LINE = 0, RX_PHOTO, RX_OTA };
static int      s_rx_mode = RX_LINE;
static uint8_t *s_rx_dst;
static size_t   s_rx_need, s_rx_got;
static uint32_t s_rx_crc;
static int64_t  s_rx_deadline_us;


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

void vibe_bus_meta(int64_t *last_rx_ms, uint32_t *packets)
{
    if (!s_mutex) return;
    if (xSemaphoreTake(s_mutex, pdMS_TO_TICKS(20)) == pdTRUE) {
        if (last_rx_ms) *last_rx_ms = s_last_rx_us / 1000;
        if (packets) *packets = s_packets;
        xSemaphoreGive(s_mutex);
    }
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
    // 设备上行都是短消息（ready/ack/page/ota），用 320 字节栈缓冲；
    // 原来按 6KB 行缓冲开栈，LVGL 任务上调一次就吃掉大半栈，容易踩栈溢出
    char buf[320];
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

void vibe_link_page(int page)
{
    if (!s_started) return;   // 驱动还没装好（上电初始化阶段）
    char buf[48];
    snprintf(buf, sizeof(buf), "{\"ev\":\"page\",\"p\":%d}", page);
    vibe_link_send(buf);
}

// 身份广播：上电一次，之后每 30 秒补一次，PC 端重连也能立刻拿到 SN
void vibe_link_ident(void)
{
    char hello[128];
    snprintf(hello, sizeof(hello),
             "{\"ev\":\"ready\",\"fw\":\"%s\",\"sn\":\"%s\",\"slot\":\"%s\"}",
             vibe_ident_fw(), vibe_ident_sn(), vibe_ident_slot());
    vibe_link_send(hello);
}

int vibe_link_take_page(void)
{
    const int p = s_req_page;
    s_req_page = -1;
    return p;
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

// 二进制块结束：照片换帧 / 固件落盘并切分区
static void finish_blob(void)
{
    const int mode = s_rx_mode;
    s_rx_mode = RX_LINE;
    s_rx_dst = nullptr;

    if (mode == RX_PHOTO) {
        if (vibe_photo_commit(s_rx_crc)) {
            vibe_link_ack("photo.ok");
        } else {
            vibe_link_ack("photo.bad");
        }
        return;
    }
    if (mode == RX_OTA) {
        char err[64] = {0};
        esp_err_t rc = vibe_ota_finish(s_rx_crc, err, sizeof(err));
        if (rc == ESP_OK) {
            ESP_LOGI(TAG, "固件升级成功，2 秒后重启");
            vibe_link_ack("ota.ok");
            vTaskDelay(pdMS_TO_TICKS(1200));
            esp_restart();
        } else {
            char buf[160];
            snprintf(buf, sizeof(buf), "{\"ev\":\"ack\",\"id\":\"ota.bad\",\"msg\":\"%s\"}",
                     err[0] ? err : esp_err_to_name(rc));
            vibe_link_send(buf);
            ESP_LOGW(TAG, "固件升级失败：%s", err[0] ? err : esp_err_to_name(rc));
        }
    }
}

static void blob_begin(const VibeBlob &b)
{
    s_rx_got = 0;
    s_rx_crc = b.crc;

    if (b.kind == "photo.begin") {
        const size_t want = (size_t)b.w * (size_t)b.h * 2;
        uint8_t *dst = vibe_photo_init() ? vibe_photo_begin(b.w, b.h) : nullptr;
        if (!dst || want != b.len) {
            ESP_LOGW(TAG, "照片帧头不合法 %dx%d len=%u", b.w, b.h, (unsigned)b.len);
            vibe_link_ack("photo.bad");
            return;
        }
        s_rx_mode = RX_PHOTO;
        s_rx_dst = dst;
        s_rx_need = b.len;
        s_rx_deadline_us = esp_timer_get_time() + BLOB_TIMEOUT_US;
        ESP_LOGI(TAG, "接收照片 %dx%d（%uKB）", b.w, b.h, (unsigned)(b.len / 1024));
        return;
    }

    if (b.kind == "ota.begin") {
        if (vibe_ota_begin(b.len) != ESP_OK) {
            vibe_link_ack("ota.bad");
            return;
        }
        s_rx_mode = RX_OTA;
        s_rx_need = b.len;
        s_rx_deadline_us = esp_timer_get_time() + BLOB_TIMEOUT_US;
        ESP_LOGI(TAG, "接收固件 %uKB → %s", (unsigned)(b.len / 1024), vibe_ident_slot());
    }
}

// 逐字节喂入行缓冲，遇到 \n 就解析一条；二进制模式下整块 memcpy
static void feed_bytes(const char *data, int len, char *line, size_t *line_len)
{
    int i = 0;
    while (i < len) {
        if (s_rx_mode == RX_PHOTO) {
            const size_t remain = s_rx_need - s_rx_got;
            const size_t avail = (size_t)(len - i);
            const size_t take = avail < remain ? avail : remain;
            memcpy(s_rx_dst + s_rx_got, data + i, take);
            s_rx_got += take;
            i += (int)take;
            s_rx_deadline_us = esp_timer_get_time() + BLOB_TIMEOUT_US;
            if (s_rx_got >= s_rx_need) finish_blob();
            continue;
        }
        if (s_rx_mode == RX_OTA) {
            const size_t remain = s_rx_need - s_rx_got;
            const size_t avail = (size_t)(len - i);
            const size_t take = avail < remain ? avail : remain;
            if (vibe_ota_append((const uint8_t *)data + i, take) != ESP_OK) {
                vibe_ota_abort();
                s_rx_mode = RX_LINE;
                vibe_link_ack("ota.bad");
                continue;
            }
            s_rx_got += take;
            i += (int)take;
            s_rx_deadline_us = esp_timer_get_time() + BLOB_TIMEOUT_US;
            if (s_rx_got >= s_rx_need) finish_blob();
            continue;
        }

        const char c = data[i++];
        if (c == '\n') {
            size_t n = *line_len;
            *line_len = 0;
            while (n > 0 && (line[n - 1] == '\r' || line[n - 1] == ' ')) {
                line[--n] = '\0';
            }
            if (n < 2 || line[0] != '{') continue;   // 忽略空行/日志
            VibeBlob blob;
            if (vibe_parse_blob(line, n, &blob)) {
                if (blob.valid) blob_begin(blob);   // photo.end / ota.end 只是收尾，忽略
                continue;
            }
            VibeCmd cmd;
            if (vibe_parse_cmd(line, n, &cmd)) {
                if (cmd.kind == "page.set") {
                    s_req_page = (cmd.p >= 0 && cmd.p < 5) ? cmd.p : 0;
                } else if (cmd.kind == "photo.clear") {
                    vibe_photo_clear();
                } else if (cmd.kind == "reboot") {
                    vTaskDelay(pdMS_TO_TICKS(200));
                    esp_restart();
                }
                continue;
            }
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
    uint8_t *chunk = (uint8_t *)malloc(LINK_RX_CHUNK);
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
        n = uart_read_bytes(UART_NUM_0, chunk, LINK_RX_CHUNK, pdMS_TO_TICKS(10));
#else
        n = usb_serial_jtag_read_bytes(chunk, LINK_RX_CHUNK, pdMS_TO_TICKS(10));
#endif
        if (n > 0) {
            feed_bytes((const char *)chunk, n, line, &line_len);
        } else if (s_rx_mode != RX_LINE && esp_timer_get_time() > s_rx_deadline_us) {
            // 传一半断了：丢掉这块，别让链路一直卡在二进制模式
            ESP_LOGW(TAG, "传输超时（已收 %u/%u 字节）", (unsigned)s_rx_got, (unsigned)s_rx_need);
            if (s_rx_mode == RX_PHOTO) vibe_photo_abort();
            if (s_rx_mode == RX_OTA) vibe_ota_abort();
            vibe_link_ack("bad.timeout");
            s_rx_mode = RX_LINE;
            s_rx_dst = nullptr;
            line_len = 0;
        } else {
            vTaskDelay(pdMS_TO_TICKS(5));
        }

        if (esp_timer_get_time() - s_announce_us > 30000000LL) {
            s_announce_us = esp_timer_get_time();
            vibe_link_ident();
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
    cfg.tx_buffer_size = 4096;
    cfg.rx_buffer_size = 8192;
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
    s_announce_us = esp_timer_get_time();
    vibe_link_ident();
    return ESP_OK;
}
