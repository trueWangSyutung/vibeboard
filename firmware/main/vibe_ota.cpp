#include "vibe_ota.h"

#include <string.h>
#include <stdio.h>

#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_heap_caps.h"
#include "esp_rom_crc.h"

#include "vibe_ident.h"
#include "vibe_link.h"

static const char *TAG = "vibe.ota";

#define OTA_CHUNK   8192
#define OTA_MIN     (64 * 1024)

static const esp_partition_t *s_part;
static esp_ota_handle_t       s_handle;
static uint8_t               *s_buf;
static size_t                 s_fill;
static size_t                 s_total;
static size_t                 s_done;
static uint32_t               s_crc;
static int                    s_reported = -1;
static bool                   s_active;

static void report(bool force)
{
    if (!s_total) return;
    const int pct = (int)((s_done * 100) / s_total);
    if (!force && pct < 100 && pct - s_reported < 8) return;
    if (pct == s_reported && !force) return;
    s_reported = pct;
    char buf[48];
    snprintf(buf, sizeof(buf), "{\"ev\":\"ota\",\"p\":%d}", pct);
    vibe_link_send(buf);
}

esp_err_t vibe_ota_begin(size_t total)
{
    if (s_active) return ESP_ERR_INVALID_STATE;
    if (total < OTA_MIN) {
        ESP_LOGW(TAG, "固件太小（%u 字节），拒绝", (unsigned)total);
        return ESP_ERR_INVALID_SIZE;
    }
    const esp_partition_t *part = esp_ota_get_next_update_partition(NULL);
    if (!part) return ESP_ERR_NOT_FOUND;
    if (total > part->size) {
        ESP_LOGW(TAG, "固件 %u 字节超过分区 %u 字节", (unsigned)total, (unsigned)part->size);
        return ESP_ERR_INVALID_SIZE;
    }
    if (!s_buf) {
        s_buf = (uint8_t *)heap_caps_malloc(OTA_CHUNK, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
        if (!s_buf) return ESP_ERR_NO_MEM;
    }
    esp_err_t err = esp_ota_begin(part, OTA_WITH_SEQUENTIAL_WRITES, &s_handle);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_ota_begin 失败: %s", esp_err_to_name(err));
        return err;
    }
    s_part = part;
    s_total = total;
    s_done = 0;
    s_fill = 0;
    s_reported = -1;
    s_active = true;
    ESP_LOGI(TAG, "开始升级 %u 字节 → %s（当前 %s）", (unsigned)total, part->label,
             vibe_ident_slot());
    report(true);
    return ESP_OK;
}

static esp_err_t flush_chunk(void)
{
    if (!s_fill) return ESP_OK;
    esp_err_t err = esp_ota_write(s_handle, s_buf, s_fill);
    if (err == ESP_OK) {
        s_done += s_fill;
        s_fill = 0;
    } else {
        ESP_LOGE(TAG, "esp_ota_write 失败: %s", esp_err_to_name(err));
    }
    return err;
}

esp_err_t vibe_ota_append(const uint8_t *data, size_t len)
{
    if (!s_active || !data) return ESP_ERR_INVALID_STATE;
    if (s_done + s_fill + len > s_total + OTA_CHUNK) return ESP_ERR_INVALID_SIZE;

    s_crc = esp_rom_crc32_le(s_crc, data, len);
    while (len > 0) {
        const size_t room = OTA_CHUNK - s_fill;
        const size_t take = len < room ? len : room;
        memcpy(s_buf + s_fill, data, take);
        s_fill += take;
        data += take;
        len -= take;
        if (s_fill == OTA_CHUNK) {
            esp_err_t err = flush_chunk();
            if (err != ESP_OK) return err;
            report(false);
        }
    }
    return ESP_OK;
}

esp_err_t vibe_ota_finish(uint32_t crc, char *err, size_t err_len)
{
    if (!s_active) {
        if (err) snprintf(err, err_len, "没有在升级");
        return ESP_ERR_INVALID_STATE;
    }
    esp_err_t rc = flush_chunk();
    if (rc == ESP_OK) {
        if (s_crc != crc) {
            ESP_LOGW(TAG, "固件校验失败 收到 %08X 算出 %08X", (unsigned)crc, (unsigned)s_crc);
            if (err) snprintf(err, err_len, "CRC 不匹配");
            rc = ESP_ERR_INVALID_CRC;
        } else if (s_done != s_total) {
            if (err) snprintf(err, err_len, "长度不符 %u/%u", (unsigned)s_done, (unsigned)s_total);
            rc = ESP_ERR_INVALID_SIZE;
        }
    }
    if (rc == ESP_OK) {
        rc = esp_ota_end(s_handle);
        if (rc != ESP_OK) {
            ESP_LOGE(TAG, "esp_ota_end 失败: %s", esp_err_to_name(rc));
            if (err) snprintf(err, err_len, "镜像无效: %s", esp_err_to_name(rc));
        }
    }
    if (rc == ESP_OK) {
        rc = esp_ota_set_boot_partition(s_part);
        if (rc != ESP_OK) {
            ESP_LOGE(TAG, "切换启动分区失败: %s", esp_err_to_name(rc));
            if (err) snprintf(err, err_len, "切换分区失败: %s", esp_err_to_name(rc));
        }
    }
    if (rc != ESP_OK) {
        // 失败要显式 abort，否则这块 handle 会一直占着
        esp_ota_abort(s_handle);
        s_active = false;
        if (err && !err[0]) snprintf(err, err_len, "%s", esp_err_to_name(rc));
        return rc;
    }
    s_active = false;
    ESP_LOGI(TAG, "升级完成 %u 字节 → 下次启动 %s", (unsigned)s_done, s_part->label);
    report(true);
    return ESP_OK;
}

void vibe_ota_abort(void)
{
    if (!s_active) return;
    ESP_LOGW(TAG, "升级中断，已写入 %u 字节（丢弃）", (unsigned)(s_done + s_fill));
    esp_ota_abort(s_handle);
    s_active = false;
    s_fill = 0;
}

bool vibe_ota_active(void)
{
    return s_active;
}

int vibe_ota_progress(void)
{
    if (!s_active || !s_total) return 0;
    return (int)((s_done * 100) / s_total);
}

size_t vibe_ota_bytes(void)
{
    return s_done;
}
