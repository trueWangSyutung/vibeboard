#include "vibe_ident.h"

#include <stdio.h>
#include <string.h>

#include "esp_mac.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_heap_caps.h"
#include "esp_log.h"

#define VIBE_FW_VERSION "1.6.0"

static const char *TAG = "vibe.ident";
static char s_sn[16];
static char s_hw[48];

const char *vibe_ident_sn(void)
{
    if (s_sn[0]) return s_sn;
    uint8_t mac[6] = {};
    // 用 MAC 后四字节派生：既唯一又不暴露 OUI
    if (esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK &&
        esp_read_mac(mac, ESP_MAC_BT) != ESP_OK) {
        snprintf(s_sn, sizeof(s_sn), "VB-0000-0000");
        return s_sn;
    }
    snprintf(s_sn, sizeof(s_sn), "VB-%02X%02X-%02X%02X",
             mac[2], mac[3], mac[4], mac[5]);
    return s_sn;
}

const char *vibe_ident_fw(void)
{
    return VIBE_FW_VERSION;
}

const char *vibe_ident_slot(void)
{
    const esp_partition_t *p = esp_ota_get_running_partition();
    return p ? p->label : "?";
}

const char *vibe_ident_hw(void)
{
    if (s_hw[0]) return s_hw;
    const size_t psram = heap_caps_get_total_size(MALLOC_CAP_SPIRAM) / (1024 * 1024);
    snprintf(s_hw, sizeof(s_hw), "ESP32-S3 · 16MB Flash · %uMB PSRAM", (unsigned)psram);
    return s_hw;
}

void vibe_ident_log(void)
{
    ESP_LOGI(TAG, "SN=%s  FW=%s  分区=%s  %s", vibe_ident_sn(), vibe_ident_fw(),
             vibe_ident_slot(), vibe_ident_hw());
}
