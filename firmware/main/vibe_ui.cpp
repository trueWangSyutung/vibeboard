#include "vibe_ui.h"

#include <stdio.h>
#include <string.h>
#include <time.h>
#include <string>
#include <algorithm>
#include <vector>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "esp_log.h"
#include "esp_heap_caps.h"

#include "lvgl.h"
#include "lv_port.h"
#include "vibe_link.h"
#include "vibe_board.h"
#include "vibe_storage.h"
#include "vibe_photo.h"
#include "vibe_ota.h"
#include "vibe_ident.h"

extern "C" {
extern const lv_font_t vf_12;
extern const lv_font_t vf_16;
extern const lv_font_t vf_24;
extern const lv_font_t vf_96;
extern const lv_font_t lv_font_montserrat_48;
}

static const char *TAG = "vibe.ui";

/* ---------------- 主题色（对齐 HTML 原型） ---------------- */
#define C_SCREEN    0x0A0E14
#define C_PANEL     0x161B22
#define C_PANEL2    0x1C2128
#define C_LEFT      0x0D1117
#define C_BORDER    0x2D333B
#define C_TEXT      0xE6EDF3
#define C_MUTED     0x8B949E
#define C_DIM       0x6E7681
#define C_GREEN     0x3FB950
#define C_ORANGE    0xF0883E
#define C_RED       0xF85149
#define C_PURPLE    0xA371F7
#define C_BLUE      0x58A6FF
#define C_GRAY      0x8B949E
#define C_DARK      0x0B0E13
#define C_TRACK     0x30363D
#define C_ALERT_TOP 0xF7A54A
#define C_ALERT_BOT 0xC9630F
#define C_FOCUS_BG  0x1C2530
#define C_CLOCK_BG  0x0B1220

#define W            480
#define H            320
#define STATUS_H     26
#define BODY_Y       STATUS_H
#define BODY_H       (H - STATUS_H)
#define LEFT_W       176
#define CARD_W       (LEFT_W - 12)
#define CARD_H       54
#define TAB_W        68
#define TAB_COUNT    5

#define FW_VERSION   "1.6.0"

enum {
    PAGE_DASH = 0,
    PAGE_CLOCK,
    PAGE_NOTIF,
    PAGE_NEWS,
    PAGE_SETTINGS,
    PAGE_COUNT,
};

/* ---------------- 控件池 ---------------- */
typedef struct {
    lv_obj_t *root;
    lv_obj_t *bar;
    lv_obj_t *name;
    lv_obj_t *badge;
    lv_obj_t *project;
} card_t;

typedef struct {
    lv_obj_t *root;
    lv_obj_t *bar;
    lv_obj_t *icon;
    lv_obj_t *icon_label;
    lv_obj_t *title;
    lv_obj_t *time;
    lv_obj_t *body;
} notif_row_t;

typedef struct {
    lv_obj_t *root;
    lv_obj_t *thumb;
    lv_obj_t *thumb_label;
    lv_obj_t *title;
    lv_obj_t *meta;
} news_row_t;

typedef struct {
    lv_obj_t *root;
    lv_obj_t *knob;
    bool      on;
    const char *key;
} switch_t;

/* ---------------- 静态控件 ---------------- */
static lv_obj_t *s_screen;
static lv_obj_t *s_pages[PAGE_COUNT];
static lv_obj_t *s_detail_page;

static lv_obj_t *s_tabs[TAB_COUNT];
static lv_obj_t *s_tab_marks[TAB_COUNT];
static lv_obj_t *s_tab_labels[TAB_COUNT];
static lv_obj_t *s_notif_badge;
static lv_obj_t *s_notif_badge_label;
static lv_obj_t *s_lbl_clock;
static lv_obj_t *s_dot_usb;
static lv_obj_t *s_lbl_usb;
static lv_obj_t *s_batt_body;
static lv_obj_t *s_batt_fill;
static lv_obj_t *s_lbl_batt;
static lv_obj_t *s_toast;
static lv_obj_t *s_toast_label;
static lv_obj_t *s_toast_dot;

static card_t s_cards[VIBE_MAX_AGENTS];
static lv_obj_t *s_lbl_focus_kicker;
static lv_obj_t *s_lbl_focus_name;
static lv_obj_t *s_lbl_focus_project;
static lv_obj_t *s_pill;
static lv_obj_t *s_lbl_pill;
static lv_obj_t *s_kv_value[4];
static lv_obj_t *s_btn;
static lv_obj_t *s_lbl_btn;

static lv_obj_t *s_clock_hhmm;
static lv_obj_t *s_clock_ss;
static lv_obj_t *s_clock_date;
static lv_obj_t *s_clock_tag;
static lv_obj_t *s_clock_temp;
static lv_obj_t *s_clock_desc;
static lv_obj_t *s_clock_place;
static lv_obj_t *s_clock_usage;
static lv_obj_t *s_clock_photo;
static lv_obj_t *s_clock_scrim;
static lv_obj_t *s_clock_glow[2];

static lv_obj_t *s_notif_count;
static lv_obj_t *s_notif_empty;
static notif_row_t s_notif_rows[VIBE_MAX_NOTICES];

static lv_obj_t *s_news_count;
static lv_obj_t *s_news_empty;
static news_row_t s_news_rows[VIBE_MAX_NEWS];
static int s_news_ids[VIBE_MAX_NEWS];

static lv_obj_t *s_detail_title;
static lv_obj_t *s_detail_meta;
static lv_obj_t *s_detail_body;
static lv_obj_t *s_detail_scroll;

static lv_obj_t *s_set_sd;
static lv_obj_t *s_set_usb;
static lv_obj_t *s_set_usage;
static lv_obj_t *s_set_sn;
static lv_obj_t *s_set_slot;
static lv_obj_t *s_bright_label;
static lv_obj_t *s_bright_slider;
static switch_t s_sw_highlight;

static lv_obj_t *s_ota_mask;
static lv_obj_t *s_ota_pct;
static lv_obj_t *s_ota_bar;
static lv_obj_t *s_ota_note;

static lv_obj_t *s_alert;
static lv_obj_t *s_alert_kicker;
static lv_obj_t *s_alert_sub;
static lv_obj_t *s_offline;
static lv_obj_t *s_offline_title;
static lv_obj_t *s_offline_sub;
static lv_obj_t *s_tp_dot;
static lv_obj_t *s_tp_label;

/* ---------------- 运行状态 ---------------- */
static int         s_page = PAGE_DASH;
static int         s_focus_idx;
static int         s_open_news_id;
static int         s_wait_detail_id;
static int64_t     s_detail_req_ms;
static int64_t     s_toast_until;
static std::string s_muted_key;
static uint64_t    s_sig_hash;          // 内容指纹（FNV-1a），变了才重绘
static char        s_last_clock[8] = "--:--";
static char        s_last_hhmm[8] = "--:--";
static int         s_last_batt = -2;
static bool        s_last_chg;
static bool        s_booted;
static uint32_t    s_last_frames;
static uint32_t    s_last_packets;
static uint32_t    s_last_photo_seq;
static bool        s_snap_valid;        // s_cached 里是不是有效数据
static VibeSnapshot s_cached;           // 只在有新报文时才整份拷贝

/* ---------------- 小工具 ---------------- */
static lv_obj_t *new_obj(lv_obj_t *parent)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_clear_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    return o;
}

static lv_obj_t *new_label(lv_obj_t *parent, const lv_font_t *font, uint32_t color, const char *text)
{
    lv_obj_t *l = lv_label_create(parent);
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_set_style_text_color(l, lv_color_hex(color), 0);
    lv_label_set_text(l, text ? text : "");
    return l;
}

static void fill_rect(lv_obj_t *o, int x, int y, int w, int h, uint32_t color, int radius, lv_opa_t opa)
{
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_bg_color(o, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(o, opa, 0);
    lv_obj_set_style_radius(o, radius, 0);
}

static void border(lv_obj_t *o, uint32_t color, int width, lv_border_side_t side)
{
    lv_obj_set_style_border_width(o, width, 0);
    lv_obj_set_style_border_color(o, lv_color_hex(color), 0);
    lv_obj_set_style_border_side(o, side, 0);
}

// 让下一帧重画：把内容指纹清零即可
static void ui_mark_dirty(void)
{
    s_sig_hash = 0;
}

// 只有文字真的变了才写 label：LVGL 每次 set_text 都会失效重绘，同一串字也会闪一下
static void set_text_if(lv_obj_t *label, const char *text)
{
    if (!label || !text) return;
    const char *cur = lv_label_get_text(label);
    if (cur && strcmp(cur, text) == 0) return;
    lv_label_set_text(label, text);
}

static inline uint64_t fnv_bytes(uint64_t h, const void *data, size_t len)
{
    const uint8_t *p = (const uint8_t *)data;
    for (size_t i = 0; i < len; i++) {
        h ^= p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

static inline uint64_t fnv_str(uint64_t h, const std::string &s)
{
    return fnv_bytes(h, s.data(), s.size());
}

static inline uint64_t fnv_int(uint64_t h, long long v)
{
    return fnv_str(h, std::to_string(v));
}

static std::string upper_ascii(const std::string &in)
{
    std::string out = in;
    for (auto &c : out) {
        if (c >= 'a' && c <= 'z') c = (char)(c - 'a' + 'A');
    }
    return out;
}

static uint32_t quota_color(int pct)
{
    if (pct >= 85) return C_RED;
    if (pct >= 60) return C_ORANGE;
    return C_GREEN;
}

// UTF-8 首字符（用于图标位上的首字）
static std::string first_char(const std::string &in)
{
    if (in.empty()) return "·";
    unsigned char c = (unsigned char)in[0];
    size_t len = (c < 0x80) ? 1 : (c < 0xE0) ? 2 : (c < 0xF0) ? 3 : 4;
    if (len > in.size()) len = 1;
    return in.substr(0, len);
}

static uint32_t app_color(const std::string &app)
{
    static const uint32_t palette[] = {0xF0883E, 0x3FB950, 0x58A6FF, 0xA371F7,
                                       0xF85149, 0xD29922, 0x39C5CF};
    uint32_t h = 0;
    for (char c : app) h = h * 131 + (unsigned char)c;
    return palette[h % (sizeof(palette) / sizeof(palette[0]))];
}

// 相对时间：刚刚 / N 分钟前 / N 小时前 / N 天前
static std::string ago_text(int64_t ts, int64_t now)
{
    if (ts <= 0) return "";
    int64_t d = now - ts;
    if (d < 60) return "刚刚";
    if (d < 3600) return std::to_string((long long)(d / 60)) + " 分钟前";
    if (d < 86400) return std::to_string((long long)(d / 3600)) + " 小时前";
    if (d < 86400 * 2) return "昨天";
    return std::to_string((long long)(d / 86400)) + " 天前";
}

// 偏好读缓存：NVS 每次打开都要走 flash，渲染路径上不能每秒读好几次
static bool pref_hl(void)
{
    static int64_t at;
    static bool value = true;
    const int64_t now = esp_timer_get_time() / 1000;
    if (!at || now - at > 3000) {
        at = now;
        value = vibe_pref_get("notify_hl", 1) != 0;
    }
    return value;
}

// 同一类操作 600ms 内只发一次，防止连点把串口刷满
static bool cmd_guard(int slot)
{
    static int64_t last[4];
    const int64_t now = esp_timer_get_time() / 1000;
    if (slot < 0 || slot > 3) slot = 0;
    if (last[slot] && now - last[slot] < 600) return false;
    last[slot] = now;
    return true;
}

static void toast(const char *text)
{
    if (!s_toast) return;
    lv_label_set_text(s_toast_label, text);
    lv_obj_clear_flag(s_toast, LV_OBJ_FLAG_HIDDEN);
    lv_obj_move_foreground(s_toast);
    s_toast_until = esp_timer_get_time() / 1000 + 2200;
}

/* ---------------- 页面切换 ---------------- */
static void detail_relayout(void);

static void show_page(int page)
{
    if (page < 0 || page >= PAGE_COUNT) return;
    s_page = page;
    for (int i = 0; i < PAGE_COUNT; i++) {
        if (i == page) {
            lv_obj_clear_flag(s_pages[i], LV_OBJ_FLAG_HIDDEN);
            lv_obj_move_foreground(s_pages[i]);
        } else {
            lv_obj_add_flag(s_pages[i], LV_OBJ_FLAG_HIDDEN);
        }
    }
    if (s_detail_page) lv_obj_add_flag(s_detail_page, LV_OBJ_FLAG_HIDDEN);
    vibe_link_page(page);   // 让电脑端镜像跟着翻页

    for (int i = 0; i < TAB_COUNT; i++) {
        bool on = (i == page);
        lv_obj_set_style_text_color(s_tab_labels[i], lv_color_hex(on ? C_TEXT : C_DIM), 0);
        if (on) {
            lv_obj_clear_flag(s_tab_marks[i], LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_add_flag(s_tab_marks[i], LV_OBJ_FLAG_HIDDEN);
        }
    }
    ui_mark_dirty();
}

static void show_detail_page(void)
{
    if (!s_detail_page) return;
    lv_obj_clear_flag(s_detail_page, LV_OBJ_FLAG_HIDDEN);
    lv_obj_move_foreground(s_detail_page);
    detail_relayout();
    ui_mark_dirty();
}
/* ---------------- 状态栏 + Tab ---------------- */
static void tab_clicked(lv_event_t *e)
{
    int idx = (int)(intptr_t)lv_event_get_user_data(e);
    show_page(idx);
}

static void build_topbar(void)
{
    lv_obj_t *bar = new_obj(s_screen);
    fill_rect(bar, 0, 0, W, STATUS_H, C_PANEL, 0, LV_OPA_COVER);
    border(bar, C_BORDER, 1, LV_BORDER_SIDE_BOTTOM);

    s_dot_usb = new_obj(bar);
    fill_rect(s_dot_usb, 8, 10, 6, 6, C_GREEN, 3, LV_OPA_COVER);

    s_lbl_clock = new_label(bar, &vf_16, C_TEXT, "--:--");
    lv_obj_set_style_text_letter_space(s_lbl_clock, 1, 0);
    lv_obj_set_pos(s_lbl_clock, 18, 4);

    // 五个 Tab
    for (int i = 0; i < TAB_COUNT; i++) {
        static const char *names[TAB_COUNT] = {"看板", "时钟", "通知", "新闻", "设置"};
        lv_obj_t *tab = new_obj(bar);
        fill_rect(tab, 62 + i * TAB_W, 0, TAB_W, STATUS_H, C_PANEL, 0, LV_OPA_TRANSP);
        lv_obj_add_flag(tab, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_event_cb(tab, tab_clicked, LV_EVENT_CLICKED, (void *)(intptr_t)i);

        lv_obj_t *label = new_label(tab, &vf_12, C_DIM, names[i]);
        lv_obj_center(label);

        lv_obj_t *mark = new_obj(tab);
        fill_rect(mark, (TAB_W - 44) / 2, STATUS_H - 3, 44, 3, C_BLUE, 1, LV_OPA_COVER);
        lv_obj_add_flag(mark, LV_OBJ_FLAG_HIDDEN);

        s_tabs[i] = tab;
        s_tab_labels[i] = label;
        s_tab_marks[i] = mark;
    }

    s_notif_badge = new_obj(s_tabs[2]);
    fill_rect(s_notif_badge, TAB_W - 22, 3, 14, 13, C_ORANGE, 6, LV_OPA_COVER);
    lv_obj_add_flag(s_notif_badge, LV_OBJ_FLAG_HIDDEN);
    s_notif_badge_label = new_label(s_notif_badge, &vf_12, C_DARK, "0");
    lv_obj_center(s_notif_badge_label);

    s_lbl_batt = new_label(bar, &vf_12, C_MUTED, "");
    lv_obj_align(s_lbl_batt, LV_ALIGN_TOP_RIGHT, -8, 5);

    s_batt_body = new_obj(bar);
    lv_obj_set_size(s_batt_body, 18, 9);
    lv_obj_align(s_batt_body, LV_ALIGN_TOP_RIGHT, -44, 8);
    border(s_batt_body, C_MUTED, 1, LV_BORDER_SIDE_FULL);
    lv_obj_set_style_radius(s_batt_body, 2, 0);

    s_batt_fill = new_obj(s_batt_body);
    fill_rect(s_batt_fill, 1, 1, 8, 5, C_GREEN, 1, LV_OPA_COVER);

    lv_obj_t *cap = new_obj(bar);
    fill_rect(cap, W - 24, 10, 2, 5, C_MUTED, 1, LV_OPA_COVER);

    s_lbl_usb = new_label(bar, &vf_12, C_MUTED, "");
    lv_obj_set_pos(s_lbl_usb, 8, 11);
    lv_obj_add_flag(s_lbl_usb, LV_OBJ_FLAG_HIDDEN);
}

/* ---------------- 页面 1：看板 ---------------- */
static void build_dashboard(void)
{
    lv_obj_t *page = new_obj(s_screen);
    fill_rect(page, 0, BODY_Y, W, BODY_H, C_SCREEN, 0, LV_OPA_COVER);
    lv_obj_add_flag(page, LV_OBJ_FLAG_HIDDEN);
    s_pages[PAGE_DASH] = page;

    lv_obj_t *col = new_obj(page);
    fill_rect(col, 0, 0, LEFT_W, BODY_H, C_LEFT, 0, LV_OPA_COVER);
    border(col, C_BORDER, 1, LV_BORDER_SIDE_RIGHT);
    lv_obj_add_flag(col, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scroll_dir(col, LV_DIR_VER);
    lv_obj_set_scrollbar_mode(col, LV_SCROLLBAR_MODE_AUTO);
    lv_obj_set_flex_flow(col, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_flex_align(col, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START);
    lv_obj_set_style_pad_all(col, 6, 0);
    lv_obj_set_style_pad_row(col, 6, 0);

    for (int i = 0; i < VIBE_MAX_AGENTS; i++) {
        lv_obj_t *c = new_obj(col);
        lv_obj_set_size(c, CARD_W, CARD_H);
        lv_obj_set_style_bg_color(c, lv_color_hex(C_PANEL), 0);
        lv_obj_set_style_bg_opa(c, LV_OPA_COVER, 0);
        lv_obj_set_style_radius(c, 7, 0);
        border(c, C_BORDER, 1, LV_BORDER_SIDE_FULL);
        lv_obj_add_flag(c, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_flag(c, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_event_cb(c, [](lv_event_t *e) {
            s_focus_idx = (int)(intptr_t)lv_event_get_user_data(e);
            ui_mark_dirty();
        }, LV_EVENT_CLICKED, (void *)(intptr_t)i);

        lv_obj_t *bar = new_obj(c);
        fill_rect(bar, 0, 0, 3, CARD_H, C_GRAY, 7, LV_OPA_COVER);

        lv_obj_t *name = new_label(c, &vf_16, C_TEXT, "Agent");
        lv_obj_set_pos(name, 12, 7);
        lv_obj_set_width(name, 92);
        lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);

        lv_obj_t *badge = new_label(c, &vf_12, C_DARK, "IDLE");
        lv_obj_set_style_bg_color(badge, lv_color_hex(C_GRAY), 0);
        lv_obj_set_style_bg_opa(badge, LV_OPA_COVER, 0);
        lv_obj_set_style_radius(badge, 3, 0);
        lv_obj_set_style_pad_left(badge, 4, 0);
        lv_obj_set_style_pad_right(badge, 4, 0);
        lv_obj_set_style_pad_top(badge, 1, 0);
        lv_obj_set_style_pad_bottom(badge, 1, 0);
        lv_obj_align(badge, LV_ALIGN_TOP_RIGHT, -8, 7);

        lv_obj_t *project = new_label(c, &vf_12, C_DIM, "");
        lv_obj_set_pos(project, 12, 31);
        lv_obj_set_width(project, CARD_W - 24);
        lv_label_set_long_mode(project, LV_LABEL_LONG_DOT);

        s_cards[i].root = c;
        s_cards[i].bar = bar;
        s_cards[i].name = name;
        s_cards[i].badge = badge;
        s_cards[i].project = project;
    }

    const int x = LEFT_W + 14;
    const int pw = W - x - 12;

    s_lbl_focus_kicker = new_label(page, &vf_12, C_DIM, "FOCUS");
    lv_obj_set_style_text_letter_space(s_lbl_focus_kicker, 3, 0);
    lv_obj_set_pos(s_lbl_focus_kicker, x, 8);

    s_lbl_focus_name = new_label(page, &vf_24, C_TEXT, "等待 Agent");
    lv_obj_set_pos(s_lbl_focus_name, x, 24);
    lv_obj_set_width(s_lbl_focus_name, pw);
    lv_label_set_long_mode(s_lbl_focus_name, LV_LABEL_LONG_DOT);

    s_lbl_focus_project = new_label(page, &vf_12, C_MUTED, "USB CDC 已就绪");
    lv_obj_set_pos(s_lbl_focus_project, x, 56);
    lv_obj_set_width(s_lbl_focus_project, pw);
    lv_label_set_long_mode(s_lbl_focus_project, LV_LABEL_LONG_DOT);

    s_pill = new_obj(page);
    fill_rect(s_pill, x, 80, 108, 26, C_GRAY, 6, LV_OPA_COVER);
    s_lbl_pill = new_label(s_pill, &vf_12, C_DARK, "IDLE");
    lv_obj_center(s_lbl_pill);

    static const char *kv_titles[4] = {"状态", "运行", "操作", "模型"};
    for (int i = 0; i < 4; i++) {
        lv_obj_t *k = new_label(page, &vf_12, C_MUTED, kv_titles[i]);
        lv_obj_set_pos(k, x, 120 + i * 24);
        s_kv_value[i] = new_label(page, &vf_12, C_TEXT, "-");
        lv_obj_set_width(s_kv_value[i], pw - 48);
        lv_obj_set_pos(s_kv_value[i], x + 48, 120 + i * 24);
        lv_obj_set_style_text_align(s_kv_value[i], LV_TEXT_ALIGN_RIGHT, 0);
        lv_label_set_long_mode(s_kv_value[i], LV_LABEL_LONG_DOT);
    }

    s_btn = new_obj(page);
    fill_rect(s_btn, x, BODY_H - 46, pw, 34, C_PANEL2, 6, LV_OPA_COVER);
    lv_obj_add_flag(s_btn, LV_OBJ_FLAG_CLICKABLE);
    s_lbl_btn = new_label(s_btn, &vf_16, C_TEXT, "静音提醒");
    lv_obj_center(s_lbl_btn);
    lv_obj_add_event_cb(s_btn, [](lv_event_t *) {
        VibeSnapshot snap;
        int64_t last;
        uint32_t pkts;
        if (!vibe_bus_get(&snap, &last, &pkts)) return;
        if (snap.agents.empty()) return;
        const int idx = s_focus_idx < (int)snap.agents.size() ? s_focus_idx : 0;
        const VibeAgent &a = snap.agents[idx];
        if (a.status == VibeStatus::NeedsYou) {
            s_muted_key = a.id.empty() ? a.name : a.id;
            vibe_link_ack(s_muted_key.c_str());
            toast("已确认，提醒已静音");
            ui_mark_dirty();
        } else {
            toast("已静音，出现新提醒会再弹出");
        }
    }, LV_EVENT_CLICKED, nullptr);
}

/* ---------------- 页面 2：时钟 ---------------- */
static void build_clock(void)
{
    lv_obj_t *page = new_obj(s_screen);
    fill_rect(page, 0, BODY_Y, W, BODY_H, C_CLOCK_BG, 0, LV_OPA_COVER);
    lv_obj_set_style_bg_grad_color(page, lv_color_hex(0x070B14), 0);
    lv_obj_set_style_bg_grad_dir(page, LV_GRAD_DIR_VER, 0);
    lv_obj_add_flag(page, LV_OBJ_FLAG_HIDDEN);
    s_pages[PAGE_CLOCK] = page;

    /* 相册层：PC 推过来的 RGB565 照片铺满整页，上面压一层暗色蒙版保证时间可读 */
    s_clock_photo = lv_img_create(page);
    lv_obj_set_pos(s_clock_photo, 0, 0);
    lv_obj_set_size(s_clock_photo, W, BODY_H);
    lv_obj_add_flag(s_clock_photo, LV_OBJ_FLAG_HIDDEN);
    lv_obj_clear_flag(s_clock_photo, LV_OBJ_FLAG_CLICKABLE);

    s_clock_scrim = new_obj(page);
    fill_rect(s_clock_scrim, 0, 0, W, BODY_H, 0x000000, 0, LV_OPA_50);
    lv_obj_add_flag(s_clock_scrim, LV_OBJ_FLAG_HIDDEN);

    // 顶部两个渐隐光斑，凑出原型那点氛围（有照片时让位）
    lv_obj_t *glow = new_obj(page);
    fill_rect(glow, -40, -60, 240, 200, 0x58A6FF, 120, LV_OPA_10);
    s_clock_glow[0] = glow;

    lv_obj_t *glow2 = new_obj(page);
    fill_rect(glow2, 300, 150, 240, 200, 0xA371F7, 120, LV_OPA_10);
    s_clock_glow[1] = glow2;

    s_clock_date = new_label(page, &vf_16, C_TEXT, "--");
    lv_obj_set_pos(s_clock_date, 18, 10);

    s_clock_tag = new_label(page, &vf_12, C_BLUE, "本机时钟");
    lv_obj_set_style_border_width(s_clock_tag, 1, 0);
    lv_obj_set_style_border_color(s_clock_tag, lv_color_hex(0x2A4A6B), 0);
    lv_obj_set_style_border_side(s_clock_tag, LV_BORDER_SIDE_FULL, 0);
    lv_obj_set_style_radius(s_clock_tag, 10, 0);
    lv_obj_set_style_pad_left(s_clock_tag, 8, 0);
    lv_obj_set_style_pad_right(s_clock_tag, 8, 0);
    lv_obj_set_style_pad_top(s_clock_tag, 2, 0);
    lv_obj_set_style_pad_bottom(s_clock_tag, 2, 0);
    lv_obj_align(s_clock_tag, LV_ALIGN_TOP_RIGHT, -16, 10);

    s_clock_hhmm = new_label(page, &vf_96, 0xF0F6FC, "--:--");
    lv_obj_set_style_text_letter_space(s_clock_hhmm, 2, 0);
    lv_obj_set_pos(s_clock_hhmm, 16, 44);

    s_clock_ss = new_label(page, &vf_24, C_MUTED, "--");
    lv_obj_set_pos(s_clock_ss, 316, 96);

    lv_obj_t *line = new_obj(page);
    fill_rect(line, 18, 196, W - 36, 1, C_BORDER, 0, LV_OPA_COVER);

    s_clock_temp = new_label(page, &vf_24, C_TEXT, "--°");
    lv_obj_set_pos(s_clock_temp, 18, 208);

    s_clock_desc = new_label(page, &vf_16, C_TEXT, "等待天气");
    lv_obj_set_pos(s_clock_desc, 92, 208);

    s_clock_place = new_label(page, &vf_12, C_MUTED, "PC 同步后显示本地天气");
    lv_obj_set_pos(s_clock_place, 92, 234);
    lv_obj_set_width(s_clock_place, 240);
    lv_label_set_long_mode(s_clock_place, LV_LABEL_LONG_DOT);

    s_clock_usage = new_label(page, &vf_12, C_DIM, "");
    lv_obj_align(s_clock_usage, LV_ALIGN_BOTTOM_LEFT, 18, -12);
}

/* ---------------- 页面 3：通知中心 ---------------- */
static void notif_row_clicked(lv_event_t *e)
{
    (void)e;
    if (!cmd_guard(0)) return;
    vibe_link_cmd("notif.read", -1);
    toast("已通知电脑端：全部标为已读");
}

static void build_notif_page(void)
{
    lv_obj_t *page = new_obj(s_screen);
    fill_rect(page, 0, BODY_Y, W, BODY_H, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_add_flag(page, LV_OBJ_FLAG_HIDDEN);
    s_pages[PAGE_NOTIF] = page;

    lv_obj_t *head = new_obj(page);
    fill_rect(head, 0, 0, W, 38, C_LEFT, 0, LV_OPA_COVER);
    border(head, C_BORDER, 1, LV_BORDER_SIDE_BOTTOM);

    lv_obj_t *title = new_label(head, &vf_16, C_TEXT, "通知中心");
    lv_obj_set_pos(title, 14, 9);

    s_notif_count = new_label(head, &vf_12, C_DARK, "0");
    lv_obj_set_style_bg_color(s_notif_count, lv_color_hex(C_ORANGE), 0);
    lv_obj_set_style_bg_opa(s_notif_count, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(s_notif_count, 8, 0);
    lv_obj_set_style_pad_left(s_notif_count, 6, 0);
    lv_obj_set_style_pad_right(s_notif_count, 6, 0);
    lv_obj_set_style_pad_top(s_notif_count, 1, 0);
    lv_obj_set_style_pad_bottom(s_notif_count, 1, 0);
    lv_obj_set_pos(s_notif_count, 92, 11);

    lv_obj_t *clear = new_obj(head);
    fill_rect(clear, W - 96, 7, 84, 24, C_LEFT, 6, LV_OPA_COVER);
    border(clear, C_BORDER, 1, LV_BORDER_SIDE_FULL);
    lv_obj_add_flag(clear, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_t *clabel = new_label(clear, &vf_12, C_MUTED, "全部已读");
    lv_obj_center(clabel);
    lv_obj_add_event_cb(clear, notif_row_clicked, LV_EVENT_CLICKED, nullptr);

    lv_obj_t *list = new_obj(page);
    fill_rect(list, 0, 38, W, BODY_H - 38, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_add_flag(list, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scroll_dir(list, LV_DIR_VER);
    lv_obj_set_scrollbar_mode(list, LV_SCROLLBAR_MODE_AUTO);
    lv_obj_set_flex_flow(list, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_all(list, 7, 0);
    lv_obj_set_style_pad_row(list, 6, 0);

    for (int i = 0; i < VIBE_MAX_NOTICES; i++) {
        lv_obj_t *row = new_obj(list);
        lv_obj_set_size(row, W - 14, 54);
        lv_obj_set_style_bg_color(row, lv_color_hex(C_PANEL), 0);
        lv_obj_set_style_bg_opa(row, LV_OPA_COVER, 0);
        lv_obj_set_style_radius(row, 8, 0);
        border(row, C_BORDER, 1, LV_BORDER_SIDE_FULL);
        lv_obj_add_flag(row, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_flag(row, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_event_cb(row, notif_row_clicked, LV_EVENT_CLICKED, nullptr);

        lv_obj_t *bars = new_obj(row);
        fill_rect(bars, 0, 8, 3, 38, C_ORANGE, 2, LV_OPA_COVER);
        lv_obj_add_flag(bars, LV_OBJ_FLAG_HIDDEN);

        lv_obj_t *icon = new_obj(row);
        fill_rect(icon, 12, 14, 26, 26, C_BLUE, 7, LV_OPA_COVER);
        lv_obj_t *ilabel = new_label(icon, &vf_12, C_DARK, "A");
        lv_obj_center(ilabel);

        lv_obj_t *title = new_label(row, &vf_16, C_TEXT, "");
        lv_obj_set_pos(title, 46, 6);
        lv_obj_set_width(title, 300);
        lv_label_set_long_mode(title, LV_LABEL_LONG_DOT);

        lv_obj_t *time = new_label(row, &vf_12, C_DIM, "");
        lv_obj_set_pos(time, 352, 8);
        lv_obj_set_width(time, 100);
        lv_obj_set_style_text_align(time, LV_TEXT_ALIGN_RIGHT, 0);

        lv_obj_t *body = new_label(row, &vf_12, C_MUTED, "");
        lv_obj_set_pos(body, 46, 30);
        lv_obj_set_width(body, 400);
        lv_label_set_long_mode(body, LV_LABEL_LONG_DOT);

        s_notif_rows[i].root = row;
        s_notif_rows[i].bar = bars;
        s_notif_rows[i].icon = icon;
        s_notif_rows[i].icon_label = ilabel;
        s_notif_rows[i].title = title;
        s_notif_rows[i].time = time;
        s_notif_rows[i].body = body;
    }

    s_notif_empty = new_label(page, &vf_16, C_DIM, "暂无通知");
    lv_obj_align(s_notif_empty, LV_ALIGN_CENTER, 0, 20);
    lv_obj_add_flag(s_notif_empty, LV_OBJ_FLAG_HIDDEN);
}

/* ---------------- 页面 4：资讯列表 ---------------- */
static void news_row_clicked(lv_event_t *e)
{
    const int idx = (int)(intptr_t)lv_event_get_user_data(e);
    if (idx < 0 || idx >= VIBE_MAX_NEWS) return;
    const int id = s_news_ids[idx];
    if (id <= 0) return;
    s_open_news_id = id;
    s_wait_detail_id = id;
    s_detail_req_ms = esp_timer_get_time() / 1000;
    lv_label_set_text(s_detail_title, "正在获取正文…");
    lv_label_set_text(s_detail_meta, "");
    lv_label_set_text(s_detail_body, "已向电脑端请求这条资讯的内容。");
    show_detail_page();
    vibe_link_cmd("news.open", id);
}

static void build_news_page(void)
{
    lv_obj_t *page = new_obj(s_screen);
    fill_rect(page, 0, BODY_Y, W, BODY_H, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_add_flag(page, LV_OBJ_FLAG_HIDDEN);
    s_pages[PAGE_NEWS] = page;

    lv_obj_t *head = new_obj(page);
    fill_rect(head, 0, 0, W, 38, C_LEFT, 0, LV_OPA_COVER);
    border(head, C_BORDER, 1, LV_BORDER_SIDE_BOTTOM);

    lv_obj_t *title = new_label(head, &vf_16, C_TEXT, "最新资讯");
    lv_obj_set_pos(title, 14, 9);

    s_news_count = new_label(head, &vf_12, C_DIM, "");
    lv_obj_set_pos(s_news_count, 92, 11);

    lv_obj_t *refresh = new_obj(head);
    fill_rect(refresh, W - 84, 7, 72, 24, C_LEFT, 6, LV_OPA_COVER);
    border(refresh, C_BORDER, 1, LV_BORDER_SIDE_FULL);
    lv_obj_add_flag(refresh, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_center(new_label(refresh, &vf_12, C_MUTED, "刷新"));
    lv_obj_add_event_cb(refresh, [](lv_event_t *) {
        if (!cmd_guard(1)) return;
        vibe_link_cmd("news.refresh", -1);
        toast("已请求电脑端刷新资讯");
    }, LV_EVENT_CLICKED, nullptr);

    lv_obj_t *list = new_obj(page);
    fill_rect(list, 0, 38, W, BODY_H - 38, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_add_flag(list, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scroll_dir(list, LV_DIR_VER);
    lv_obj_set_scrollbar_mode(list, LV_SCROLLBAR_MODE_AUTO);
    lv_obj_set_flex_flow(list, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_all(list, 7, 0);
    lv_obj_set_style_pad_row(list, 6, 0);

    for (int i = 0; i < VIBE_MAX_NEWS; i++) {
        lv_obj_t *row = new_obj(list);
        lv_obj_set_size(row, W - 14, 56);
        lv_obj_set_style_bg_color(row, lv_color_hex(C_PANEL), 0);
        lv_obj_set_style_bg_opa(row, LV_OPA_COVER, 0);
        lv_obj_set_style_radius(row, 8, 0);
        border(row, C_BORDER, 1, LV_BORDER_SIDE_FULL);
        lv_obj_add_flag(row, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_flag(row, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_event_cb(row, news_row_clicked, LV_EVENT_CLICKED, (void *)(intptr_t)i);
        s_news_ids[i] = 0;

        lv_obj_t *thumb = new_obj(row);
        fill_rect(thumb, 10, 11, 46, 34, C_BLUE, 6, LV_OPA_COVER);
        lv_obj_t *tlabel = new_label(thumb, &vf_16, C_DARK, "新");
        lv_obj_center(tlabel);

        lv_obj_t *title = new_label(row, &vf_16, C_TEXT, "");
        lv_obj_set_pos(title, 66, 8);
        lv_obj_set_width(title, 388);
        lv_label_set_long_mode(title, LV_LABEL_LONG_DOT);

        lv_obj_t *meta = new_label(row, &vf_12, C_DIM, "");
        lv_obj_set_pos(meta, 66, 32);
        lv_obj_set_width(meta, 388);
        lv_label_set_long_mode(meta, LV_LABEL_LONG_DOT);

        s_news_rows[i].root = row;
        s_news_rows[i].thumb = thumb;
        s_news_rows[i].thumb_label = tlabel;
        s_news_rows[i].title = title;
        s_news_rows[i].meta = meta;
    }

    s_news_empty = new_label(page, &vf_16, C_DIM, "暂无资讯，点右上角刷新");
    lv_obj_align(s_news_empty, LV_ALIGN_CENTER, 0, 20);
    lv_obj_add_flag(s_news_empty, LV_OBJ_FLAG_HIDDEN);
}

/* ---------------- 页面 5：资讯详情 ---------------- */
static void build_detail_page(void)
{
    lv_obj_t *page = new_obj(s_screen);
    fill_rect(page, 0, BODY_Y, W, BODY_H, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_add_flag(page, LV_OBJ_FLAG_HIDDEN);
    s_detail_page = page;

    lv_obj_t *head = new_obj(page);
    fill_rect(head, 0, 0, W, 38, C_LEFT, 0, LV_OPA_COVER);
    border(head, C_BORDER, 1, LV_BORDER_SIDE_BOTTOM);

    lv_obj_t *back = new_obj(head);
    fill_rect(back, 10, 6, 78, 26, C_LEFT, 6, LV_OPA_TRANSP);
    lv_obj_add_flag(back, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_center(new_label(back, &vf_16, C_MUTED, "← 返回"));
    lv_obj_add_event_cb(back, [](lv_event_t *) {
        show_page(PAGE_NEWS);
    }, LV_EVENT_CLICKED, nullptr);

    lv_obj_t *tag = new_label(head, &vf_12, C_BLUE, "资讯正文");
    lv_obj_align(tag, LV_ALIGN_TOP_RIGHT, -14, 12);

    s_detail_scroll = new_obj(page);
    fill_rect(s_detail_scroll, 0, 38, W, BODY_H - 38, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_add_flag(s_detail_scroll, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scroll_dir(s_detail_scroll, LV_DIR_VER);
    lv_obj_set_scrollbar_mode(s_detail_scroll, LV_SCROLLBAR_MODE_AUTO);
    // 不用 flex：长正文 + 自动换行 + flex 会让 LVGL 递归排版，UI 任务卡死
    lv_obj_set_style_pad_all(s_detail_scroll, 0, 0);

    s_detail_title = new_label(s_detail_scroll, &vf_24, C_TEXT, "");
    lv_obj_set_width(s_detail_title, W - 28);
    lv_label_set_long_mode(s_detail_title, LV_LABEL_LONG_WRAP);
    lv_obj_set_pos(s_detail_title, 14, 12);

    s_detail_meta = new_label(s_detail_scroll, &vf_12, C_DIM, "");
    lv_obj_set_width(s_detail_meta, W - 28);
    lv_label_set_long_mode(s_detail_meta, LV_LABEL_LONG_WRAP);
    lv_obj_set_pos(s_detail_meta, 14, 48);

    s_detail_body = new_label(s_detail_scroll, &vf_12, 0xC9D1D9, "");
    lv_obj_set_width(s_detail_body, W - 28);
    lv_label_set_long_mode(s_detail_body, LV_LABEL_LONG_WRAP);
    lv_obj_set_style_text_line_space(s_detail_body, 4, 0);
    lv_obj_set_pos(s_detail_body, 14, 76);
}

/* 手动排版：标题、来源、正文依次下排，避免 flex 递归 */
static void detail_relayout(void)
{
    if (!s_detail_title || !s_detail_meta || !s_detail_body) return;
    const lv_coord_t x = 14;
    const lv_coord_t w = W - 28;
    lv_coord_t y = 12;

    lv_obj_set_width(s_detail_title, w);
    lv_obj_set_pos(s_detail_title, x, y);
    lv_obj_update_layout(s_detail_title);
    y += lv_obj_get_height(s_detail_title) + 6;

    lv_obj_set_width(s_detail_meta, w);
    lv_obj_set_pos(s_detail_meta, x, y);
    lv_obj_update_layout(s_detail_meta);
    y += lv_obj_get_height(s_detail_meta) + 10;

    lv_obj_set_width(s_detail_body, w);
    lv_obj_set_pos(s_detail_body, x, y);
    lv_obj_update_layout(s_detail_body);
}

/* ---------------- 页面 6：设置 ---------------- */
static void switch_apply(switch_t *s, bool on, bool animate)
{
    if (!s || !s->root) return;
    s->on = on;
    lv_obj_set_style_bg_color(s->root, lv_color_hex(on ? 0x1F3A57 : C_TRACK), 0);
    lv_obj_set_style_border_color(s->root, lv_color_hex(on ? 0x2F5C86 : C_BORDER), 0);
    lv_obj_set_style_bg_color(s->knob, lv_color_hex(on ? C_BLUE : C_MUTED), 0);
    if (animate) {
        lv_anim_t a;
        lv_anim_init(&a);
        lv_anim_set_var(&a, s->knob);
        lv_anim_set_exec_cb(&a, [](void *obj, int32_t v) {
            lv_obj_set_x((lv_obj_t *)obj, v);
        });
        lv_anim_set_values(&a, lv_obj_get_x(s->knob), on ? 17 : 2);
        lv_anim_set_time(&a, 140);
        lv_anim_start(&a);
    } else {
        lv_obj_set_x(s->knob, on ? 17 : 2);
    }
}

static void switch_clicked(lv_event_t *e)
{
    switch_t *s = (switch_t *)lv_event_get_user_data(e);
    if (!s) return;
    switch_apply(s, !s->on, true);
    if (s->key) vibe_pref_set(s->key, s->on ? 1 : 0);
    ui_mark_dirty();
}

static void new_switch(lv_obj_t *parent, switch_t *s, int x, int y, const char *key, bool def)
{
    s->root = new_obj(parent);
    fill_rect(s->root, x, y, 36, 20, C_TRACK, 10, LV_OPA_COVER);
    border(s->root, C_BORDER, 1, LV_BORDER_SIDE_FULL);
    lv_obj_add_flag(s->root, LV_OBJ_FLAG_CLICKABLE);

    s->knob = new_obj(s->root);
    fill_rect(s->knob, 2, 2, 14, 14, C_MUTED, 7, LV_OPA_COVER);
    s->key = key;

    const bool on = vibe_pref_get(key, def ? 1 : 0) != 0;
    switch_apply(s, on, false);
    lv_obj_add_event_cb(s->root, switch_clicked, LV_EVENT_CLICKED, s);
}

static lv_obj_t *settings_card(lv_obj_t *parent, const char *title, int height)
{
    lv_obj_t *cap = new_label(parent, &vf_12, C_DIM, title);
    lv_obj_set_style_text_letter_space(cap, 2, 0);
    lv_obj_set_width(cap, W - 28);

    lv_obj_t *card = new_obj(parent);
    lv_obj_set_size(card, W - 28, height);
    lv_obj_set_style_bg_color(card, lv_color_hex(C_PANEL), 0);
    lv_obj_set_style_bg_opa(card, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(card, 9, 0);
    border(card, C_BORDER, 1, LV_BORDER_SIDE_FULL);
    return card;
}

static void apply_brightness(int value)
{
    vibe_board_set_brightness((uint8_t)value);
    lv_label_set_text_fmt(s_bright_label, "%d%%", value);
}

static void build_settings_page(void)
{
    lv_obj_t *page = new_obj(s_screen);
    fill_rect(page, 0, BODY_Y, W, BODY_H, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_add_flag(page, LV_OBJ_FLAG_HIDDEN);
    s_pages[PAGE_SETTINGS] = page;

    lv_obj_t *head = new_obj(page);
    fill_rect(head, 0, 0, W, 34, C_LEFT, 0, LV_OPA_COVER);
    border(head, C_BORDER, 1, LV_BORDER_SIDE_BOTTOM);
    lv_obj_t *title = new_label(head, &vf_16, C_TEXT, "设置");
    lv_obj_set_pos(title, 14, 8);

    lv_obj_t *list = new_obj(page);
    fill_rect(list, 0, 34, W, BODY_H - 34, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_add_flag(list, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scroll_dir(list, LV_DIR_VER);
    lv_obj_set_scrollbar_mode(list, LV_SCROLLBAR_MODE_AUTO);
    lv_obj_set_flex_flow(list, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_all(list, 10, 0);
    lv_obj_set_style_pad_row(list, 7, 0);

    /* 显示 */
    lv_obj_t *display = settings_card(list, "显示", 96);
    lv_obj_t *bl = new_label(display, &vf_16, C_TEXT, "屏幕亮度");
    lv_obj_set_pos(bl, 12, 10);
    s_bright_label = new_label(display, &vf_12, C_BLUE, "70%");
    lv_obj_set_pos(s_bright_label, 300, 14);

    s_bright_slider = lv_slider_create(display);
    lv_obj_set_pos(s_bright_slider, 12, 34);
    lv_obj_set_size(s_bright_slider, 292, 10);
    lv_slider_set_range(s_bright_slider, 10, 100);
    lv_slider_set_value(s_bright_slider, vibe_board_brightness(), LV_ANIM_OFF);
    lv_obj_set_style_bg_color(s_bright_slider, lv_color_hex(C_TRACK), LV_PART_MAIN);
    lv_obj_set_style_bg_color(s_bright_slider, lv_color_hex(C_BLUE), LV_PART_INDICATOR);
    lv_obj_set_style_bg_color(s_bright_slider, lv_color_hex(C_TEXT), LV_PART_KNOB);
    lv_obj_add_event_cb(s_bright_slider, [](lv_event_t *) {
        apply_brightness(lv_slider_get_value(s_bright_slider));
    }, LV_EVENT_VALUE_CHANGED, nullptr);
    lv_obj_add_event_cb(s_bright_slider, [](lv_event_t *) {
        vibe_board_save_brightness();
    }, LV_EVENT_RELEASED, nullptr);
    lv_label_set_text_fmt(s_bright_label, "%d%%", (int)vibe_board_brightness());

    lv_obj_t *hl = new_label(display, &vf_16, C_TEXT, "新通知高亮");
    lv_obj_set_pos(hl, 12, 62);
    new_switch(display, &s_sw_highlight, 404, 62, "notify_hl", true);

    /* 存储 */
    lv_obj_t *storage = settings_card(list, "存储", 74);
    lv_obj_t *sdl = new_label(storage, &vf_16, C_TEXT, "Micro SD 卡");
    lv_obj_set_pos(sdl, 12, 10);
    s_set_sd = new_label(storage, &vf_12, C_MUTED, "正在检测…");
    lv_obj_set_pos(s_set_sd, 12, 36);
    lv_obj_set_width(s_set_sd, 300);
    lv_label_set_long_mode(s_set_sd, LV_LABEL_LONG_DOT);

    lv_obj_t *note = new_label(storage, &vf_12, C_DIM, "断链时用卡里的离线快照兜底");
    lv_obj_set_pos(note, 12, 54);

    lv_obj_t *fmt = new_obj(storage);
    fill_rect(fmt, 344, 6, 108, 26, C_LEFT, 6, LV_OPA_COVER);
    border(fmt, C_BORDER, 1, LV_BORDER_SIDE_FULL);
    lv_obj_add_flag(fmt, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_center(new_label(fmt, &vf_12, C_TEXT, "格式化卡"));
    lv_obj_add_event_cb(fmt, [](lv_event_t *) {
        static int64_t armed = 0;
        if (vibe_storage_ready()) {
            toast("卡已可用，无需格式化");
            return;
        }
        const int64_t now = esp_timer_get_time() / 1000;
        if (now - armed > 4000) {
            armed = now;
            toast("再点一次：会清空这张卡");
            return;
        }
        armed = 0;
        toast("正在格式化，请稍候…");
        lv_refr_now(NULL);
        if (vibe_storage_format()) {
            toast("格式化完成，离线快照已可写入");
        } else {
            toast("格式化失败，换张卡或先在电脑上格式化为 FAT32");
        }
    }, LV_EVENT_CLICKED, nullptr);

    /* 链路 */
    lv_obj_t *link_card = settings_card(list, "链路", 74);
    lv_obj_t *usbl = new_label(link_card, &vf_16, C_TEXT, "USB 串口");
    lv_obj_set_pos(usbl, 12, 10);
    s_set_usb = new_label(link_card, &vf_12, C_MUTED, "等待连接");
    lv_obj_set_pos(s_set_usb, 12, 36);
    lv_obj_set_width(s_set_usb, 380);
    lv_label_set_long_mode(s_set_usb, LV_LABEL_LONG_DOT);
    lv_obj_t *usbnote = new_label(link_card, &vf_12, C_DIM, "JSON Lines · 每秒一帧");
    lv_obj_set_pos(usbnote, 12, 54);

    /* 系统 */
    lv_obj_t *sys = settings_card(list, "系统", 152);
    lv_obj_t *fwl = new_label(sys, &vf_16, C_TEXT, "固件版本");
    lv_obj_set_pos(fwl, 12, 10);
    s_set_slot = new_label(sys, &vf_12, C_MUTED, "");
    lv_obj_set_pos(s_set_slot, 108, 14);
    lv_label_set_text_fmt(s_set_slot, "%s · %s", vibe_ident_fw(), vibe_ident_slot());

    lv_obj_t *reboot = new_obj(sys);
    fill_rect(reboot, 300, 6, 96, 26, C_LEFT, 6, LV_OPA_COVER);
    border(reboot, 0x6E2A26, 1, LV_BORDER_SIDE_FULL);
    lv_obj_add_flag(reboot, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_center(new_label(reboot, &vf_12, C_RED, "重启设备"));
    lv_obj_add_event_cb(reboot, [](lv_event_t *) {
        toast("设备重启中…");
        lv_refr_now(NULL);
        vTaskDelay(pdMS_TO_TICKS(400));
        esp_restart();
    }, LV_EVENT_CLICKED, nullptr);

    lv_obj_t *snl = new_label(sys, &vf_16, C_TEXT, "序列号");
    lv_obj_set_pos(snl, 12, 38);
    s_set_sn = new_label(sys, &vf_12, C_MUTED, vibe_ident_sn());
    lv_obj_set_pos(s_set_sn, 108, 42);
    lv_obj_t *hw = new_label(sys, &vf_12, C_DIM, vibe_ident_hw());
    lv_obj_align(hw, LV_ALIGN_TOP_RIGHT, -12, 42);

    s_set_usage = new_label(sys, &vf_12, C_MUTED, "等待用量数据");
    lv_obj_set_pos(s_set_usage, 12, 68);
    lv_obj_set_width(s_set_usage, 390);
    lv_label_set_long_mode(s_set_usage, LV_LABEL_LONG_DOT);

    lv_obj_t *clear = new_obj(sys);
    fill_rect(clear, 12, 96, 120, 28, C_LEFT, 6, LV_OPA_COVER);
    border(clear, C_BORDER, 1, LV_BORDER_SIDE_FULL);
    lv_obj_add_flag(clear, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_center(new_label(clear, &vf_12, C_TEXT, "清空通知缓存"));
    lv_obj_add_event_cb(clear, [](lv_event_t *) {
        if (!cmd_guard(2)) return;
        vibe_link_cmd("notif.clear", -1);
        toast("已请求电脑端清空通知");
    }, LV_EVENT_CLICKED, nullptr);

    lv_obj_t *hint = new_label(sys, &vf_12, C_DIM, "长按 BOOT：回到看板 · 固件可由电脑端推送升级");
    lv_obj_set_pos(hint, 12, 130);
}

/* ---------------- 提醒层 / 离线层 ---------------- */
static void build_alert(void)
{
    s_alert = new_obj(s_screen);
    lv_obj_set_pos(s_alert, 0, 0);
    lv_obj_set_size(s_alert, W, H);
    lv_obj_set_style_bg_color(s_alert, lv_color_hex(C_ALERT_TOP), 0);
    lv_obj_set_style_bg_grad_color(s_alert, lv_color_hex(C_ALERT_BOT), 0);
    lv_obj_set_style_bg_grad_dir(s_alert, LV_GRAD_DIR_VER, 0);
    lv_obj_set_style_bg_opa(s_alert, LV_OPA_COVER, 0);
    lv_obj_add_flag(s_alert, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(s_alert, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_event_cb(s_alert, [](lv_event_t *) {
        VibeSnapshot snap;
        int64_t last;
        uint32_t pkts;
        if (!vibe_bus_get(&snap, &last, &pkts)) return;
        std::string key;
        for (auto &a : snap.agents) {
            if (a.status != VibeStatus::NeedsYou) continue;
            key += (a.id.empty() ? a.name : a.id) + ",";
        }
        s_muted_key = key;
        if (!snap.agents.empty()) {
            std::string first;
            for (auto &a : snap.agents) {
                if (a.status == VibeStatus::NeedsYou) {
                    first = a.id.empty() ? a.name : a.id;
                    break;
                }
            }
            if (!first.empty()) vibe_link_ack(first.c_str());
        }
        ui_mark_dirty();
    }, LV_EVENT_CLICKED, nullptr);

    lv_obj_t *icon = new_obj(s_alert);
    fill_rect(icon, W / 2 - 22, 72, 44, 44, C_ALERT_TOP, 22, LV_OPA_COVER);
    border(icon, C_DARK, 3, LV_BORDER_SIDE_FULL);
    lv_obj_t *bang = new_label(icon, &vf_24, C_DARK, "!");
    lv_obj_center(bang);

    s_alert_kicker = new_label(s_alert, &vf_12, 0x3A2A10, "AGENT");
    lv_obj_align(s_alert_kicker, LV_ALIGN_TOP_MID, 0, 128);

    lv_obj_t *title = new_label(s_alert, &lv_font_montserrat_48, C_DARK, "NEEDS YOU");
    lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 148);

    s_alert_sub = new_label(s_alert, &vf_16, 0x3A2A10, "等待权限确认");
    lv_obj_align(s_alert_sub, LV_ALIGN_TOP_MID, 0, 210);

    lv_obj_t *hint = new_label(s_alert, &vf_12, 0x4A3410, "点击屏幕消警 · 长按 BOOT 静音");
    lv_obj_align(hint, LV_ALIGN_BOTTOM_MID, 0, -18);
}

static void build_offline(void)
{
    s_offline = new_obj(s_screen);
    lv_obj_set_pos(s_offline, 0, 0);
    lv_obj_set_size(s_offline, W, H);
    lv_obj_set_style_bg_color(s_offline, lv_color_hex(C_SCREEN), 0);
    lv_obj_set_style_bg_opa(s_offline, LV_OPA_COVER, 0);
    lv_obj_add_flag(s_offline, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(s_offline, LV_OBJ_FLAG_HIDDEN);

    lv_obj_t *icon = new_obj(s_offline);
    fill_rect(icon, W / 2 - 26, 84, 52, 52, C_PANEL, 26, LV_OPA_COVER);
    border(icon, C_BORDER, 1, LV_BORDER_SIDE_FULL);
    lv_obj_t *sig = new_label(icon, &vf_24, C_MUTED, "USB");
    lv_obj_center(sig);

    s_offline_title = new_label(s_offline, &vf_24, C_TEXT, "等待 PC 连接");
    lv_obj_align(s_offline_title, LV_ALIGN_TOP_MID, 0, 150);

    s_offline_sub = new_label(s_offline, &vf_16, C_MUTED, "USB CDC · 等待 JSON Lines");
    lv_obj_align(s_offline_sub, LV_ALIGN_TOP_MID, 0, 186);

    s_tp_dot = new_obj(s_offline);
    fill_rect(s_tp_dot, -20, -20, 10, 10, C_ORANGE, 5, LV_OPA_COVER);
    lv_obj_add_flag(s_tp_dot, LV_OBJ_FLAG_HIDDEN);

    s_tp_label = new_label(s_offline, &vf_12, C_DIM, "触摸屏幕可校准");
    lv_obj_align(s_tp_label, LV_ALIGN_BOTTOM_MID, 0, -20);

    lv_obj_add_event_cb(s_offline, [](lv_event_t *) {
        lv_indev_t *indev = lv_indev_get_act();
        if (!indev) return;
        lv_point_t p;
        lv_indev_get_point(indev, &p);
        lv_obj_set_pos(s_tp_dot, p.x - 5, p.y - 5);
        lv_obj_clear_flag(s_tp_dot, LV_OBJ_FLAG_HIDDEN);
        lv_label_set_text_fmt(s_tp_label, "触摸 OK  (%d, %d)", (int)p.x, (int)p.y);
    }, LV_EVENT_PRESSING, NULL);
}

/* ---------------- 升级遮罩：串口推固件时铺满全屏，进度条实时走 ---------------- */
static void build_ota_mask(void)
{
    s_ota_mask = new_obj(s_screen);
    lv_obj_set_pos(s_ota_mask, 0, 0);
    lv_obj_set_size(s_ota_mask, W, H);
    lv_obj_set_style_bg_color(s_ota_mask, lv_color_hex(C_SCREEN), 0);
    lv_obj_set_style_bg_opa(s_ota_mask, LV_OPA_COVER, 0);
    lv_obj_add_flag(s_ota_mask, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(s_ota_mask, LV_OBJ_FLAG_HIDDEN);

    lv_obj_t *title = new_label(s_ota_mask, &vf_24, C_TEXT, "正在升级固件");
    lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 96);

    s_ota_pct = new_label(s_ota_mask, &vf_24, C_BLUE, "0%");
    lv_obj_align(s_ota_pct, LV_ALIGN_TOP_MID, 0, 138);

    lv_obj_t *track = new_obj(s_ota_mask);
    fill_rect(track, 60, 186, W - 120, 8, C_TRACK, 4, LV_OPA_COVER);

    s_ota_bar = new_obj(s_ota_mask);
    fill_rect(s_ota_bar, 60, 186, 6, 8, C_BLUE, 4, LV_OPA_COVER);

    s_ota_note = new_label(s_ota_mask, &vf_12, C_MUTED, "USB 直传 · 完成后自动重启");
    lv_obj_align(s_ota_note, LV_ALIGN_TOP_MID, 0, 206);
}

static void build_toast(void){
    s_toast = new_obj(s_screen);
    fill_rect(s_toast, 90, H - 52, 300, 32, 0x1F2630, 8, LV_OPA_COVER);
    border(s_toast, C_BORDER, 1, LV_BORDER_SIDE_FULL);
    lv_obj_add_flag(s_toast, LV_OBJ_FLAG_HIDDEN);

    s_toast_dot = new_obj(s_toast);
    fill_rect(s_toast_dot, 10, 13, 6, 6, C_ORANGE, 3, LV_OPA_COVER);

    s_toast_label = new_label(s_toast, &vf_12, C_TEXT, "");
    lv_obj_set_pos(s_toast_label, 24, 8);
    lv_obj_set_width(s_toast_label, 266);
    lv_label_set_long_mode(s_toast_label, LV_LABEL_LONG_DOT);
    lv_label_set_text(s_toast_label, "");
}

/* ---------------- 渲染：状态栏 ---------------- */
static void render_status(bool link_ok, bool charging, int batt, const char *clock)
{
    // 顶栏每帧都在，但只有值真变了才碰样式/文字，避免无谓重绘
    static bool last_ok = false;
    static int  last_b = -99;
    static bool last_c = false;
    static bool primed = false;

    if (!primed || link_ok != last_ok) {
        last_ok = link_ok;
        lv_obj_set_style_bg_color(s_dot_usb, lv_color_hex(link_ok ? C_GREEN : C_RED), 0);
    }
    set_text_if(s_lbl_clock, clock);
    if (!primed || batt != last_b || charging != last_c) {
        last_b = batt;
        last_c = charging;
        if (batt >= 0) {
            char buf[16];
            snprintf(buf, sizeof(buf), "%d%%", batt);
            set_text_if(s_lbl_batt, buf);
            int fill_w = (batt * 14) / 100;
            if (fill_w < 1) fill_w = 1;
            lv_obj_set_width(s_batt_fill, fill_w);
            lv_obj_set_style_bg_color(s_batt_fill, lv_color_hex(quota_color(100 - batt)), 0);
        } else {
            set_text_if(s_lbl_batt, charging ? "USB" : "--");
            lv_obj_set_width(s_batt_fill, 14);
            lv_obj_set_style_bg_color(s_batt_fill, lv_color_hex(C_DIM), 0);
        }
    }
    primed = true;
}

/* ---------------- 渲染：看板 ---------------- */
static void render_cards(const VibeSnapshot &snap)
{
    for (int i = 0; i < VIBE_MAX_AGENTS; i++) {
        card_t *c = &s_cards[i];
        if (i >= (int)snap.agents.size()) {
            lv_obj_add_flag(c->root, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        lv_obj_clear_flag(c->root, LV_OBJ_FLAG_HIDDEN);
        const VibeAgent &a = snap.agents[i];
        uint32_t color = vibe_status_color(a.status);
        bool focused = (i == s_focus_idx);

        lv_obj_set_style_bg_color(c->root, lv_color_hex(focused ? C_FOCUS_BG : C_PANEL), 0);
        lv_obj_set_style_border_color(c->root, lv_color_hex(focused ? 0x4B5563 : C_BORDER), 0);
        lv_obj_set_style_bg_color(c->bar, lv_color_hex(color), 0);
        lv_label_set_text(c->name, a.name.c_str());
        lv_label_set_text(c->project, a.project.c_str());
        lv_label_set_text(c->badge, vibe_status_label(a.status));
        lv_obj_set_style_bg_color(c->badge, lv_color_hex(color), 0);
        lv_obj_align(c->badge, LV_ALIGN_TOP_RIGHT, -8, 7);
    }
}

static void render_focus(const VibeSnapshot &snap)
{
    bool has = !snap.agents.empty() && s_focus_idx >= 0 && s_focus_idx < (int)snap.agents.size();
    if (!has) {
        lv_label_set_text(s_lbl_focus_name, "等待 Agent");
        lv_label_set_text(s_lbl_focus_project, "接上电脑后自动同步");
        lv_label_set_text(s_lbl_pill, "IDLE");
        lv_obj_set_style_bg_color(s_pill, lv_color_hex(C_GRAY), 0);
        lv_label_set_text(s_kv_value[0], "空闲");
        for (int i = 1; i < 4; i++) lv_label_set_text(s_kv_value[i], "-");
        lv_label_set_text(s_lbl_btn, "静音提醒");
        lv_obj_set_style_bg_color(s_btn, lv_color_hex(C_PANEL2), 0);
        lv_obj_set_style_text_color(s_lbl_btn, lv_color_hex(C_TEXT), 0);
        return;
    }
    const VibeAgent &a = snap.agents[s_focus_idx];
    uint32_t color = vibe_status_color(a.status);
    lv_label_set_text(s_lbl_focus_name, a.name.c_str());
    lv_label_set_text(s_lbl_focus_project, a.project.c_str());
    lv_label_set_text(s_lbl_pill, vibe_status_label(a.status));
    lv_obj_set_style_bg_color(s_pill, lv_color_hex(color), 0);
    lv_label_set_text(s_kv_value[0], vibe_status_cn(a.status));
    lv_label_set_text(s_kv_value[1], a.meta.empty() ? "-" : a.meta.c_str());
    lv_label_set_text(s_kv_value[2], a.action.empty() ? "-" : a.action.c_str());
    lv_label_set_text(s_kv_value[3], a.model.empty() ? "-" : a.model.c_str());

    bool needy = (a.status == VibeStatus::NeedsYou);
    lv_label_set_text(s_lbl_btn, needy ? "确认并消警" : "静音提醒");
    lv_obj_set_style_bg_color(s_btn, lv_color_hex(needy ? C_ORANGE : C_PANEL2), 0);
    lv_obj_set_style_text_color(s_lbl_btn, lv_color_hex(needy ? C_DARK : C_TEXT), 0);
}

/* ---------------- 渲染：时钟 ---------------- */
static void render_clock(const VibeSnapshot &snap, bool link_ok)
{
    struct tm tm_now = {};
    if (vibe_board_datetime(&tm_now)) {
        char buf[32];
        snprintf(buf, sizeof(buf), "%02d:%02d", tm_now.tm_hour, tm_now.tm_min);
        set_text_if(s_clock_hhmm, buf);
        snprintf(buf, sizeof(buf), "%02d", tm_now.tm_sec);
        set_text_if(s_clock_ss, buf);
        static const char *week[] = {"日", "一", "二", "三", "四", "五", "六"};
        snprintf(buf, sizeof(buf), "%d月%d日  星期%s", tm_now.tm_mon + 1,
                 tm_now.tm_mday, week[tm_now.tm_wday]);
        set_text_if(s_clock_date, buf);
        lv_obj_set_style_text_color(s_clock_tag, lv_color_hex(C_BLUE), 0);
        set_text_if(s_clock_tag, "本机时钟");
    } else {
        set_text_if(s_clock_hhmm, "--:--");
        set_text_if(s_clock_ss, "--");
        set_text_if(s_clock_date, "等待时间同步");
        set_text_if(s_clock_tag, "未校准");
        lv_obj_set_style_text_color(s_clock_tag, lv_color_hex(C_DIM), 0);
    }

    if (snap.weather.ok) {
        char buf[16];
        snprintf(buf, sizeof(buf), "%d°", snap.weather.temp);
        set_text_if(s_clock_temp, buf);
        set_text_if(s_clock_desc, snap.weather.desc.c_str());
        std::string place = snap.weather.city;
        if (!snap.weather.wind.empty()) place += " · " + snap.weather.wind;
        if (snap.weather.hum > 0) place += " · 湿度 " + std::to_string(snap.weather.hum) + "%";
        set_text_if(s_clock_place, place.c_str());
    } else {
        set_text_if(s_clock_temp, "--°");
        set_text_if(s_clock_desc, link_ok ? "天气获取中" : "等待 PC 连接");
        set_text_if(s_clock_place, link_ok ? "电脑端正在拉取本地天气" : "接上电脑后自动同步天气");
    }

    if (!snap.usage_date.empty()) {
        char buf[96];
        snprintf(buf, sizeof(buf), "%s  今日 %llu Token · %llu 次调用",
                 snap.usage_date.c_str(), (unsigned long long)snap.tokens,
                 (unsigned long long)snap.calls);
        set_text_if(s_clock_usage, buf);
    } else {
        set_text_if(s_clock_usage, "今日用量同步中");
    }
}

/* 相册层：有新照片就换图，没照片就回到纯色时钟页 */
static void apply_photo(void)
{
    const lv_img_dsc_t *dsc = vibe_photo_dsc();
    if (!s_clock_photo) return;
    if (!dsc) {
        lv_obj_add_flag(s_clock_photo, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_clock_scrim, LV_OBJ_FLAG_HIDDEN);
        for (int i = 0; i < 2; i++) {
            if (s_clock_glow[i]) lv_obj_clear_flag(s_clock_glow[i], LV_OBJ_FLAG_HIDDEN);
        }
    } else {
        lv_img_set_src(s_clock_photo, dsc);
        lv_obj_set_size(s_clock_photo, dsc->header.w, dsc->header.h);
        lv_obj_clear_flag(s_clock_photo, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_clock_scrim, LV_OBJ_FLAG_HIDDEN);
        lv_obj_move_background(s_clock_photo);
        for (int i = 0; i < 2; i++) {
            if (s_clock_glow[i]) lv_obj_add_flag(s_clock_glow[i], LV_OBJ_FLAG_HIDDEN);
        }
    }
}

/* ---------------- 渲染：通知 ---------------- */
static void render_notif(const VibeSnapshot &snap, bool link_ok)
{
    const int count = link_ok ? snap.notification_count : -1;

    if (count >= 0) {
        lv_label_set_text_fmt(s_notif_count, "%d", count);
        lv_obj_clear_flag(s_notif_count, LV_OBJ_FLAG_HIDDEN);
        if (snap.notification_unread > 0) {
            lv_label_set_text_fmt(s_notif_badge_label, "%d", snap.notification_unread);
            lv_obj_clear_flag(s_notif_badge, LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_add_flag(s_notif_badge, LV_OBJ_FLAG_HIDDEN);
        }
    } else {
        lv_label_set_text(s_notif_count, "-");
        lv_obj_add_flag(s_notif_badge, LV_OBJ_FLAG_HIDDEN);
    }

    // 新通知到达：弹一次提示（同一秒内多条只提示最新的）
    static int64_t last_top_ts = 0;
    if (pref_hl() && !snap.notifications.empty()) {
        const VibeNotice &top = snap.notifications[0];
        if (top.ts > last_top_ts) {
            if (last_top_ts > 0 && snap.ts - top.ts <= 15) {
                char line[80];
                snprintf(line, sizeof(line), "新通知 · %s：%s", top.app.c_str(),
                         top.title.empty() ? top.body.c_str() : top.title.c_str());
                toast(line);
            }
            last_top_ts = top.ts;
        }
    }

    int shown = 0;
    for (int i = 0; i < VIBE_MAX_NOTICES; i++) {
        notif_row_t *r = &s_notif_rows[i];
        if (count < 0 || i >= (int)snap.notifications.size()) {
            lv_obj_add_flag(r->root, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        const VibeNotice &n = snap.notifications[i];
        const bool hl_on = pref_hl();
        const bool unread = hl_on && snap.notification_unread > 0 &&
                            i < snap.notification_unread;

        lv_label_set_text(r->title, n.title.empty() ? n.app.c_str() : n.title.c_str());
        lv_label_set_text(r->body, n.body.empty() ? "（无正文）" : n.body.c_str());
        lv_label_set_text(r->time, ago_text(n.ts, snap.ts).c_str());
        lv_label_set_text(r->icon_label, first_char(n.app).c_str());
        lv_obj_set_style_bg_color(r->icon, lv_color_hex(app_color(n.app)), 0);

        lv_obj_set_style_bg_color(r->root, lv_color_hex(unread ? C_FOCUS_BG : C_PANEL), 0);
        lv_obj_set_style_border_color(r->root, lv_color_hex(unread ? 0x7A4A22 : C_BORDER), 0);
        lv_obj_set_style_text_color(r->title, lv_color_hex(unread ? C_ORANGE : C_TEXT), 0);
        if (unread) {
            lv_obj_clear_flag(r->bar, LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_add_flag(r->bar, LV_OBJ_FLAG_HIDDEN);
        }
        lv_obj_clear_flag(r->root, LV_OBJ_FLAG_HIDDEN);
        shown++;
    }

    if (shown == 0) {
        lv_label_set_text(s_notif_empty, count < 0 ? "等待 PC 连接" : "暂无通知");
        lv_obj_clear_flag(s_notif_empty, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s_notif_empty, LV_OBJ_FLAG_HIDDEN);
    }
}

/* ---------------- 渲染：资讯 ---------------- */
static void render_news(const VibeSnapshot &snap, bool link_ok, int64_t now)
{
    if (!link_ok) {
        lv_label_set_text(s_news_count, "等待连接");
    } else if (snap.news.empty()) {
        lv_label_set_text(s_news_count, "暂未取到");
    } else {
        lv_label_set_text_fmt(s_news_count, "%d 条", (int)snap.news.size());
    }

    for (int i = 0; i < VIBE_MAX_NEWS; i++) {
        news_row_t *r = &s_news_rows[i];
        if (i >= (int)snap.news.size()) {
            lv_obj_add_flag(r->root, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        const VibeNews &n = snap.news[i];
        lv_label_set_text(r->title, n.title.c_str());
        lv_label_set_text(r->thumb_label, first_char(n.cat).c_str());
        lv_obj_set_style_bg_color(r->thumb, lv_color_hex(app_color(n.cat)), 0);

        char meta[96];
        snprintf(meta, sizeof(meta), "%s · %s · %s", n.cat.c_str(), n.source.c_str(),
                 ago_text(n.ts, snap.ts).c_str());
        lv_label_set_text(r->meta, meta);
        s_news_ids[i] = n.id;
        lv_obj_clear_flag(r->root, LV_OBJ_FLAG_HIDDEN);
    }

    if (snap.news.empty()) {
        lv_obj_clear_flag(s_news_empty, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s_news_empty, LV_OBJ_FLAG_HIDDEN);
    }
    (void)now;
}

/* 只留字体里画得出来的字符：ASCII、常用标点、CJK 统一表意文字。
   正文里混进来的 emoji / 罕见符号会让字号计算和排版抖得厉害，直接丢掉。 */
static void keep_renderable(const std::string &in, std::string *out, size_t max_bytes)
{
    out->clear();
    out->reserve(in.size() < max_bytes ? in.size() : max_bytes);
    size_t i = 0;
    while (i < in.size() && out->size() < max_bytes) {
        const unsigned char c = (unsigned char)in[i];
        uint32_t cp = 0;
        int n = 0;
        if (c < 0x80) { cp = c; n = 1; }
        else if ((c & 0xE0) == 0xC0) { cp = c & 0x1F; n = 2; }
        else if ((c & 0xF0) == 0xE0) { cp = c & 0x0F; n = 3; }
        else if ((c & 0xF8) == 0xF0) { cp = c & 0x07; n = 4; }
        else { i++; continue; }
        if (i + (size_t)n > in.size()) break;
        bool ok = true;
        for (int k = 1; k < n; k++) {
            const unsigned char cc = (unsigned char)in[i + k];
            if ((cc & 0xC0) != 0x80) { ok = false; break; }
            cp = (cp << 6) | (cc & 0x3F);
        }
        if (!ok) { i++; continue; }
        i += (size_t)n;
        const bool keep = (cp < 0x80)
                          || (cp >= 0x4E00 && cp <= 0x9FFF)   // 汉字
                          || (cp >= 0x3000 && cp <= 0x303F)   // 、。《》
                          || (cp >= 0xFF00 && cp <= 0xFFEF)   // 全角
                          || (cp >= 0x2010 && cp <= 0x203A)   // —‘’“”…
                          || (cp >= 0x2460 && cp <= 0x24FF)   // ①②
                          || cp == 0x00B0 || cp == 0x00B7 || cp == 0x2103;
        if (keep) out->append(in, i - (size_t)n, (size_t)n);
    }
}

static void render_detail(const VibeNewsDetail &d)
{
    static std::string safe_title;
    static std::string safe_body;
    keep_renderable(d.title, &safe_title, 160);
    keep_renderable(d.body.empty() ? std::string("这条资讯没有正文。") : d.body,
                    &safe_body, 2400);
    lv_label_set_text(s_detail_title, safe_title.c_str());
    char meta[128];
    snprintf(meta, sizeof(meta), "%s · %s · %s", d.cat.c_str(), d.source.c_str(),
             ago_text(d.ts, (int64_t)time(nullptr)).c_str());
    lv_label_set_text(s_detail_meta, meta);
    lv_label_set_text(s_detail_body, safe_body.c_str());
    detail_relayout();
    lv_obj_scroll_to_y(s_detail_scroll, 0, LV_ANIM_OFF);
}

/* ---------------- 渲染：设置 ---------------- */
static void render_settings(const VibeSnapshot &snap, bool link_ok, uint32_t frames)
{
    uint64_t total = 0, free_mb = 0;
    vibe_storage_space(&total, &free_mb);
    if (vibe_storage_ready()) {
        lv_label_set_text_fmt(s_set_sd, "已挂载 · 共 %llu MB · 可用 %llu MB",
                              (unsigned long long)total, (unsigned long long)free_mb);
        lv_obj_set_style_text_color(s_set_sd, lv_color_hex(C_GREEN), 0);
    } else {
        lv_label_set_text(s_set_sd, "未检测到卡（需 FAT32，可点右侧格式化）");
        lv_obj_set_style_text_color(s_set_sd, lv_color_hex(C_DIM), 0);
    }

    if (link_ok) {
        lv_label_set_text_fmt(s_set_usb, "已连接 · 已推送 %u 帧", (unsigned)frames);
        lv_obj_set_style_text_color(s_set_usb, lv_color_hex(C_GREEN), 0);
    } else {
        lv_label_set_text(s_set_usb, "未连接 · 等待 PC");
        lv_obj_set_style_text_color(s_set_usb, lv_color_hex(C_ORANGE), 0);
    }

    if (!snap.usage_date.empty()) {
        char buf[96];
        snprintf(buf, sizeof(buf), "%s  Token %llu · 工具调用 %llu 次",
                 snap.usage_date.c_str(), (unsigned long long)snap.tokens,
                 (unsigned long long)snap.calls);
        lv_label_set_text(s_set_usage, buf);
    } else {
        lv_label_set_text(s_set_usage, "等待用量数据");
    }
}

/* ---------------- 渲染：提醒 ---------------- */
static std::string needy_key(const VibeSnapshot &snap)
{
    std::vector<std::string> keys;
    for (auto &a : snap.agents) {
        if (a.status == VibeStatus::NeedsYou) keys.push_back(a.id.empty() ? a.name : a.id);
    }
    std::sort(keys.begin(), keys.end());
    std::string out;
    for (auto &k : keys) out += k + ",";
    return out;
}

static void render_alert(const VibeSnapshot &snap, bool show)
{
    if (!show) {
        lv_obj_add_flag(s_alert, LV_OBJ_FLAG_HIDDEN);
        return;
    }
    if (lv_obj_has_flag(s_alert, LV_OBJ_FLAG_HIDDEN)) {
        lv_obj_clear_flag(s_alert, LV_OBJ_FLAG_HIDDEN);
    }
    lv_obj_move_foreground(s_alert);
    for (auto &a : snap.agents) {
        if (a.status != VibeStatus::NeedsYou) continue;
        lv_label_set_text_fmt(s_alert_kicker, "%s · %s", upper_ascii(a.name).c_str(),
                              upper_ascii(a.project).c_str());
        lv_label_set_text(s_alert_sub, a.action.empty() ? "等待权限确认" : a.action.c_str());
        break;
    }
}

static void render_offline(bool show, uint32_t packets)
{
    if (!show) {
        lv_obj_add_flag(s_offline, LV_OBJ_FLAG_HIDDEN);
        return;
    }
    if (packets == 0) {
        lv_label_set_text(s_offline_title, "等待 PC 连接");
        lv_label_set_text(s_offline_sub, "USB CDC · 等待 JSON Lines");
    } else {
        lv_label_set_text(s_offline_title, "链路断开");
        lv_label_set_text(s_offline_sub, "3 秒未收到数据 · 正在重连");
    }
    if (lv_obj_has_flag(s_offline, LV_OBJ_FLAG_HIDDEN)) {
        lv_obj_clear_flag(s_offline, LV_OBJ_FLAG_HIDDEN);
        lv_obj_move_foreground(s_offline);
    }
}

/* ---------------- 刷新 ---------------- */
void vibe_ui_refresh(void)
{
    const int64_t now_ms = esp_timer_get_time() / 1000;

    int64_t last_rx_ms = 0;
    uint32_t packets = 0;
    vibe_bus_meta(&last_rx_ms, &packets);
    const bool link_ok = (last_rx_ms > 0) && (now_ms - last_rx_ms < 3000);

    bool dirty = (s_sig_hash == 0);       // show_page / 操作之后强制重画一帧

    /* 只有真的来了新报文才整份拷贝快照；其余 199ms/秒的循环只做几次比较 */
    if (!s_snap_valid || packets != s_last_packets) {
        vibe_bus_get(&s_cached, nullptr, nullptr);
        s_last_packets = packets;
        s_snap_valid = true;
        dirty = true;
    }
    const VibeSnapshot &snap = s_cached;

    if (snap.agents.empty()) {
        s_focus_idx = 0;
    } else if (s_focus_idx >= (int)snap.agents.size()) {
        s_focus_idx = 0;
    }

    /* 顶栏时钟：500ms 读一次 RTC，跳字才动；时钟页顺带把秒刷掉 */
    static int64_t last_clock_ms = 0;
    if (now_ms - last_clock_ms >= 500) {
        last_clock_ms = now_ms;
        struct tm tm_now = {};
        if (vibe_board_datetime(&tm_now)) {
            char hhmm[8];
            snprintf(hhmm, sizeof(hhmm), "%02d:%02d", tm_now.tm_hour, tm_now.tm_min);
            if (strcmp(hhmm, s_last_hhmm) != 0) {
                memcpy(s_last_hhmm, hhmm, sizeof(hhmm));
                memcpy(s_last_clock, hhmm, sizeof(hhmm));
                set_text_if(s_lbl_clock, hhmm);
                if (s_page == PAGE_CLOCK) set_text_if(s_clock_hhmm, hhmm);
                dirty = true;
            }
            if (s_page == PAGE_CLOCK) {
                char ss[4];
                snprintf(ss, sizeof(ss), "%02d", tm_now.tm_sec);
                set_text_if(s_clock_ss, ss);
            }
        }
    }

    /* 电量：5 秒一次，变了才重画 */
    static int64_t last_batt_ms = 0;
    if (now_ms - last_batt_ms > 5000) {
        last_batt_ms = now_ms;
        bool chg = false;
        const int batt = vibe_board_battery(&chg);
        if (batt != s_last_batt || chg != s_last_chg) {
            s_last_batt = batt;
            s_last_chg = chg;
            dirty = true;
        }
    }

    /* 相册换图 */
    const uint32_t photo_seq = vibe_photo_seq();
    if (photo_seq != s_last_photo_seq) {
        s_last_photo_seq = photo_seq;
        apply_photo();
        dirty = true;
    }

    /* 电脑端要求切页 */
    const int req_page = vibe_link_take_page();
    if (req_page >= 0 && req_page < PAGE_COUNT) {
        show_page(req_page);
    }

    /* BOOT 键：短按切页 / 长按回看板并消警 */
    static int64_t pressed_at = 0;
    static bool long_press = false;
    const bool btn = gpio_get_level(GPIO_NUM_0);
    if (!btn) {
        if (!pressed_at) pressed_at = now_ms;
        if (!long_press && now_ms - pressed_at >= 900) {
            long_press = true;
            show_page(PAGE_DASH);
            std::string nk = needy_key(snap);
            if (!nk.empty()) s_muted_key = nk;
            toast("已回到看板");
        }
    } else if (pressed_at) {
        if (!long_press) show_page((s_page + 1) % PAGE_COUNT);
        pressed_at = 0;
        long_press = false;
    }

    /* 资讯正文到位 */
    VibeNewsDetail detail;
    int64_t detail_ms = 0;
    if (s_wait_detail_id > 0 && vibe_bus_detail(&detail, &detail_ms) &&
        detail.id == s_wait_detail_id && detail_ms >= s_detail_req_ms) {
        render_detail(detail);
        s_wait_detail_id = 0;
        dirty = true;
        ui_mark_dirty();
    }

    /* Toast 超时 */
    if (s_toast_until && now_ms > s_toast_until) {
        s_toast_until = 0;
        lv_obj_add_flag(s_toast, LV_OBJ_FLAG_HIDDEN);
    }

    /* 升级遮罩 */
    const bool ota_on = vibe_ota_active();
    static bool ota_was_on = false;
    if (ota_on != ota_was_on) {
        ota_was_on = ota_on;
        if (ota_on) {
            lv_obj_clear_flag(s_ota_mask, LV_OBJ_FLAG_HIDDEN);
            lv_obj_move_foreground(s_ota_mask);
        } else {
            lv_obj_add_flag(s_ota_mask, LV_OBJ_FLAG_HIDDEN);
        }
    }
    if (ota_on) {
        const int pct = vibe_ota_progress();
        char buf[32];
        snprintf(buf, sizeof(buf), "%d%%", pct);
        set_text_if(s_ota_pct, buf);
        lv_obj_set_width(s_ota_bar, (W - 120) * (pct < 3 ? 3 : pct) / 100);
        lv_refr_now(NULL);          // 写 flash 期间也要让进度条动
    }

    if (!dirty) return;

    /* 内容指纹：拼字符串太费，用 FNV-1a 滚一遍，相同就整帧跳过 */
    uint64_t h = 1469598103934665603ULL;
    h = fnv_int(h, s_page);
    h = fnv_int(h, s_focus_idx);
    h = fnv_int(h, link_ok ? 1 : 0);
    h = fnv_int(h, s_last_batt);
    h = fnv_int(h, s_last_chg ? 1 : 0);
    h = fnv_str(h, s_last_hhmm);
    h = fnv_int(h, snap.ts);
    h = fnv_int(h, (long long)snap.tokens);
    h = fnv_int(h, (long long)snap.calls);
    h = fnv_str(h, snap.usage_date);
    h = fnv_int(h, snap.notification_count);
    h = fnv_int(h, snap.notification_unread);
    h = fnv_int(h, snap.weather.ok ? snap.weather.temp : -99);
    h = fnv_int(h, snap.weather.hum);
    h = fnv_str(h, snap.weather.desc);
    h = fnv_str(h, snap.weather.wind);
    h = fnv_str(h, snap.weather.city);
    for (const auto &n : snap.notifications) {
        h = fnv_str(h, n.app);  h = fnv_str(h, n.title);
        h = fnv_str(h, n.body); h = fnv_int(h, (long long)n.ts);
    }
    for (const auto &n : snap.news) {
        h = fnv_int(h, n.id);   h = fnv_str(h, n.title);
        h = fnv_str(h, n.cat);  h = fnv_str(h, n.source);
    }
    for (const auto &a : snap.agents) {
        h = fnv_str(h, a.id);     h = fnv_str(h, a.name);
        h = fnv_str(h, a.project); h = fnv_str(h, a.meta);
        h = fnv_str(h, a.action); h = fnv_str(h, a.model);
        h = fnv_int(h, (int)a.status);
    }

    const std::string nk = needy_key(snap);
    const bool alert_show = link_ok && !nk.empty() && nk != s_muted_key;
    h = fnv_int(h, alert_show ? 1 : 0);
    h = fnv_int(h, (s_detail_page && !lv_obj_has_flag(s_detail_page, LV_OBJ_FLAG_HIDDEN)) ? 1 : 0);
    h = fnv_int(h, photo_seq);

    if (h == s_sig_hash) {
        if (link_ok && !alert_show && !lv_obj_has_flag(s_alert, LV_OBJ_FLAG_HIDDEN)) {
            lv_obj_add_flag(s_alert, LV_OBJ_FLAG_HIDDEN);
        }
        return;
    }
    s_sig_hash = h;
    s_last_frames = packets;

    render_status(link_ok, s_last_chg, s_last_batt, s_last_clock);

    /* 只画当前这一页：隐藏页面的控件改了也看不见，白花 CPU */
    switch (s_page) {
        case PAGE_DASH:
            render_cards(snap);
            render_focus(snap);
            break;
        case PAGE_CLOCK:
            render_clock(snap, link_ok);
            break;
        case PAGE_NOTIF:
            render_notif(snap, link_ok);
            break;
        case PAGE_NEWS:
            render_news(snap, link_ok, snap.ts);
            break;
        default:
            render_settings(snap, link_ok, packets);
            break;
    }

    render_alert(snap, alert_show);
    render_offline(!link_ok && !snap.ts, packets);

    if (!lv_obj_has_flag(s_toast, LV_OBJ_FLAG_HIDDEN)) lv_obj_move_foreground(s_toast);
    if (!lv_obj_has_flag(s_alert, LV_OBJ_FLAG_HIDDEN)) lv_obj_move_foreground(s_alert);
    if (!lv_obj_has_flag(s_ota_mask, LV_OBJ_FLAG_HIDDEN)) lv_obj_move_foreground(s_ota_mask);

    if (!s_booted) {
        s_booted = true;
        lv_obj_invalidate(s_screen);
    }
}

void vibe_ui_init(void)
{
    if (!lvgl_port_lock(0)) {
        ESP_LOGW(TAG, "获取 LVGL 锁超时");
    }

    s_screen = lv_scr_act();
    lv_obj_set_style_bg_color(s_screen, lv_color_hex(C_SCREEN), 0);
    lv_obj_set_style_bg_opa(s_screen, LV_OPA_COVER, 0);
    lv_obj_clear_flag(s_screen, LV_OBJ_FLAG_SCROLLABLE);

    build_topbar();
    build_dashboard();
    build_clock();
    build_notif_page();
    build_news_page();
    build_settings_page();
    build_detail_page();
    build_toast();
    build_alert();
    build_offline();
    build_ota_mask();

    {
        lv_mem_monitor_t mon;
        lv_mem_monitor(&mon);
        ESP_LOGI(TAG, "内部内存 空闲%uKB 最大块%uKB",
                 (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
                 (unsigned)(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL) / 1024));
        ESP_LOGI(TAG, "LVGL 内存 总%u 已用%u 空闲%u 最大块%u 碎片%u%%",
                 (unsigned)mon.total_size,
                 (unsigned)(mon.total_size - mon.free_size),
                 (unsigned)mon.free_size, (unsigned)mon.free_biggest_size,
                 (unsigned)mon.frag_pct);
    }
    show_page(PAGE_DASH);

    lv_timer_create([](lv_timer_t *) {
        static int64_t last_us;
        const int64_t t0 = esp_timer_get_time();
        if (last_us && t0 - last_us > 600000) {
            ESP_LOGW(TAG, "UI 迟滞 %lld ms（LVGL 上一轮太慢）", (t0 - last_us) / 1000);
        }
        vibe_ui_refresh();
        const int64_t used = esp_timer_get_time() - t0;
        if (used > 120000) ESP_LOGW(TAG, "refresh 耗时 %lld ms", used / 1000);
        last_us = t0;
    }, 200, NULL);

    // 上电先画待连接页，再点亮背光，避免面板残留
    render_offline(true, 0);
    lv_refr_now(NULL);
    vibe_board_set_brightness(vibe_board_brightness());

    lvgl_port_unlock();

    gpio_config_t io = {};
    io.pin_bit_mask = 1ULL << GPIO_NUM_0;
    io.mode = GPIO_MODE_INPUT;
    io.pull_up_en = GPIO_PULLUP_ENABLE;
    gpio_config(&io);

    ESP_LOGI(TAG, "UI 初始化完成 %dx%d · %d 页", lv_disp_get_hor_res(NULL),
             lv_disp_get_ver_res(NULL), PAGE_COUNT);
}
