#include "vibe_storage.h"

#include <cstdio>
#include <ctime>
#include <cstring>
#include <memory>
#include <unistd.h>

#include "driver/sdmmc_host.h"
#include "cJSON.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_vfs_fat.h"
#include "ff.h"

static const char *TAG = "vibe.storage";
static const char *LAST = "/sdcard/last.jsn";
static const char *BACKUP = "/sdcard/last.bak";
static const char *TEMP = "/sdcard/last.tmp";
static sdmmc_card_t *s_card;
static int64_t s_saved_at;
static int s_saved_day;

static esp_err_t mount_card(bool format_if_needed)
{
    sdmmc_host_t host = SDMMC_HOST_DEFAULT();
    sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
    slot.width = 1;
    slot.clk = GPIO_NUM_11;
    slot.cmd = GPIO_NUM_10;
    slot.d0 = GPIO_NUM_9;
    slot.flags |= SDMMC_SLOT_FLAG_INTERNAL_PULLUP;
    esp_vfs_fat_sdmmc_mount_config_t config = {};
    config.format_if_mount_failed = format_if_needed;
    config.max_files = 3;
    config.allocation_unit_size = 16 * 1024;
    esp_err_t err = esp_vfs_fat_sdmmc_mount("/sdcard", &host, &slot, &config, &s_card);
    if (err != ESP_OK) {
        s_card = nullptr;
        ESP_LOGW(TAG, "SD 卡挂载失败: %s（0x%x）%s", esp_err_to_name(err), err,
                 format_if_needed ? "" : "，可到设置页格式化");
    } else {
        ESP_LOGI(TAG, "SD 卡已挂载: %s", s_card->cid.name);
    }
    return err;
}

bool vibe_storage_mount(void)
{
    if (s_card) return true;
    return mount_card(false) == ESP_OK;
}

bool vibe_storage_format(void)
{
    if (s_card) return true;
    // 只有在用户明确点了“格式化”时才走这条路：会清空整张卡
    return mount_card(true) == ESP_OK;
}

bool vibe_storage_ready(void)
{
    return s_card != nullptr;
}

void vibe_storage_space(uint64_t *total_mb, uint64_t *free_mb)
{
    if (total_mb) *total_mb = 0;
    if (free_mb) *free_mb = 0;
    if (!s_card) return;
    const uint64_t total = (uint64_t)s_card->csd.capacity * s_card->csd.sector_size;
    uint64_t free_bytes = 0;
    FATFS *fs = nullptr;
    DWORD fre_clust = 0;
    if (f_getfree("0:", &fre_clust, &fs) == FR_OK && fs) {
        free_bytes = (uint64_t)fre_clust * fs->csize * 512;
    }
    if (total_mb) *total_mb = total / (1024ULL * 1024ULL);
    if (free_mb) *free_mb = free_bytes / (1024ULL * 1024ULL);
}

bool vibe_storage_load(char *buffer, size_t capacity, VibeSnapshot *out)
{
    for (const char *path : {LAST, BACKUP}) {
        FILE *f = fopen(path, "rb");
        if (!f) continue;
        size_t size = fread(buffer, 1, capacity, f);
        fclose(f);
        if (size < capacity && vibe_parse_snapshot(buffer, size, out)) return true;
    }
    return false;
}

static bool write_file(const char *path, const char *line, size_t size)
{
    FILE *f = fopen(path, "wb");
    if (!f) return false;
    bool ok = fwrite(line, 1, size, f) == size && fflush(f) == 0 && fsync(fileno(f)) == 0;
    return fclose(f) == 0 && ok;
}

void vibe_storage_save(const char *line, size_t size, int64_t timestamp, bool has_notifications)
{
    if (!s_card || timestamp < 1704067200LL || timestamp >= 4102444800LL) return;
    time_t t = timestamp;
    struct tm local = {};
    if (!localtime_r(&t, &local)) return;
    int day = (local.tm_year + 1900) * 10000 + (local.tm_mon + 1) * 100 + local.tm_mday;
    const int64_t now = esp_timer_get_time();
    if (s_saved_at && s_saved_day == day && now - s_saved_at < 60000000LL) return;
    s_saved_at = now;
    s_saved_day = day;

    std::unique_ptr<char, decltype(&cJSON_free)> cleaned(nullptr, cJSON_free);
    if (has_notifications) {
        cJSON *root = cJSON_ParseWithLength(line, size);
        if (!root) return;
        cJSON_DeleteItemFromObjectCaseSensitive(root, "notifications");
        cleaned.reset(cJSON_PrintUnformatted(root));
        cJSON_Delete(root);
        if (!cleaned) return;
        line = cleaned.get();
        size = strlen(line);
    }
    if (!write_file(TEMP, line, size)) {
        ESP_LOGW(TAG, "无法写入 SD 快照");
        return;
    }
    if (access(LAST, F_OK) == 0) {
        unlink(BACKUP);
        if (rename(LAST, BACKUP) != 0) return;
    }
    if (rename(TEMP, LAST) != 0) return;

    char daily[32];
    snprintf(daily, sizeof(daily), "/sdcard/%08d.jsn", day);
    if (!write_file(daily, line, size)) ESP_LOGW(TAG, "无法写入每日记录");
}
