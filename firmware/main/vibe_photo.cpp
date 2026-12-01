#include "vibe_photo.h"

#include <string.h>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_rom_crc.h"

static const char *TAG = "vibe.photo";

#define SLOTS 2

static uint8_t      *s_buf[SLOTS];
static lv_img_dsc_t  s_dsc[SLOTS];
static int           s_write = -1;      // 正在收的槽
static int           s_show  = -1;      // 正在显示的槽
static int           s_w, s_h;
static uint32_t      s_seq;

bool vibe_photo_init(void)
{
    if (s_buf[0]) return true;
    const size_t size = VIBE_PHOTO_BYTES;
    for (int i = 0; i < SLOTS; i++) {
        s_buf[i] = (uint8_t *)heap_caps_malloc(size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!s_buf[i]) {
            ESP_LOGW(TAG, "PSRAM 不够，相册关闭（已分配 %d 块）", i);
            for (int k = 0; k < i; k++) {
                heap_caps_free(s_buf[k]);
                s_buf[k] = nullptr;
            }
            return false;
        }
    }
    memset(s_buf[0], 0, size);
    memset(s_buf[1], 0, size);
    ESP_LOGI(TAG, "双缓冲就绪 %u×%u ×2 = %uKB", (unsigned)VIBE_PHOTO_W,
             (unsigned)VIBE_PHOTO_H, (unsigned)(size * SLOTS / 1024));
    return true;
}

uint8_t *vibe_photo_begin(int w, int h)
{
    if (!s_buf[0] || w <= 0 || h <= 0 || w > VIBE_PHOTO_W || h > VIBE_PHOTO_H) return nullptr;
    // 写另一块，屏幕上那张继续显示，收完再换，避免半张图闪出来
    const int target = (s_show == 0) ? 1 : 0;
    s_write = target;
    s_w = w;
    s_h = h;
    return s_buf[target];
}

bool vibe_photo_commit(uint32_t crc)
{
    if (s_write < 0) return false;
    const size_t bytes = (size_t)s_w * s_h * 2;
    const uint32_t calc = esp_rom_crc32_le(0, s_buf[s_write], bytes);
    if (calc != crc) {
        ESP_LOGW(TAG, "照片校验失败 收到 %08X 算出 %08X（%u 字节）",
                 (unsigned)crc, (unsigned)calc, (unsigned)bytes);
        s_write = -1;
        return false;
    }
    lv_img_dsc_t *d = &s_dsc[s_write];
    memset(d, 0, sizeof(*d));
    d->header.always_zero = 0;
    d->header.w = (lv_coord_t)s_w;
    d->header.h = (lv_coord_t)s_h;
    d->header.cf = LV_IMG_CF_TRUE_COLOR;
    d->data_size = bytes;
    d->data = s_buf[s_write];
    s_show = s_write;
    s_write = -1;
    s_seq++;
    ESP_LOGI(TAG, "照片已更新 #%u（%u×%u）", (unsigned)s_seq, (unsigned)s_w, (unsigned)s_h);
    return true;
}

void vibe_photo_abort(void)
{
    s_write = -1;
}

const lv_img_dsc_t *vibe_photo_dsc(void)
{
    return s_show >= 0 ? &s_dsc[s_show] : nullptr;
}

uint32_t vibe_photo_seq(void)
{
    return s_seq;
}

void vibe_photo_clear(void)
{
    if (s_show < 0) return;
    s_show = -1;
    s_write = -1;
    s_seq++;
}
