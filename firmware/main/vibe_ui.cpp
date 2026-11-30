#include "vibe_ui.h"

#include <stdio.h>
#include <string.h>
#include <string>
#include <algorithm>
#include <vector>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_timer.h"
#include "esp_log.h"

#include "lvgl.h"
#include "lv_port.h"
#include "vibe_link.h"
#include "vibe_board.h"

extern "C" {
extern const lv_font_t vf_12;
extern const lv_font_t vf_16;
extern const lv_font_t vf_24;
}

static const char *TAG = "vibe.ui";

/* ---------------- 设计变量（对齐 HTML 原型） ---------------- */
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
#define C_GRAY      0x8B949E
#define C_DARK      0x0B0E13
#define C_ALERT_TOP 0xF7A54A
#define C_ALERT_BOT 0xC9630F
#define C_FOCUS_BG  0x1C2530

#define W            480
#define H            320
#define STATUS_H     26
#define QUOTA_H      30
#define LEFT_W       176
#define LEFT_H       (H - STATUS_H - QUOTA_H)
#define CARD_W       (LEFT_W - 12)
#define CARD_H       54

typedef struct {
    lv_obj_t *root;
    lv_obj_t *bar;
    lv_obj_t *name;
    lv_obj_t *badge;
    lv_obj_t *project;
} card_t;

typedef struct {
    lv_obj_t *root;
    lv_obj_t *label;
    lv_obj_t *track;
    lv_obj_t *fill;
    lv_obj_t *pct;
} quota_item_t;

static lv_obj_t *s_screen;
static lv_obj_t *s_settings;
static lv_obj_t *s_notifications;
static lv_obj_t *s_notification_badge;
static lv_obj_t *s_notification_status;
static lv_obj_t *s_notification_rows[4];
static lv_obj_t *s_notification_bars[4];
static lv_obj_t *s_notification_titles[4];
static lv_obj_t *s_notification_bodies[4];
static lv_obj_t *s_notification_apps[4];
static lv_obj_t *s_brightness_slider;
static lv_obj_t *s_brightness_label;
static lv_obj_t *s_usage_label;
static lv_obj_t *s_settings_usage;
static lv_obj_t *s_dot_usb;
static lv_obj_t *s_lbl_usb;
static lv_obj_t *s_lbl_clock;
static lv_obj_t *s_batt_body;
static lv_obj_t *s_batt_fill;
static lv_obj_t *s_lbl_batt;

static card_t s_cards[VIBE_MAX_AGENTS];

static lv_obj_t *s_lbl_focus_kicker;
static lv_obj_t *s_lbl_focus_name;
static lv_obj_t *s_lbl_focus_project;
static lv_obj_t *s_pill;
static lv_obj_t *s_pill_dot;
static lv_obj_t *s_lbl_pill;
static lv_obj_t *s_kv_label[4];
static lv_obj_t *s_kv_value[4];
static lv_obj_t *s_btn;
static lv_obj_t *s_lbl_btn;

static quota_item_t s_quota[3];

static lv_obj_t *s_alert;
static lv_obj_t *s_alert_kicker;
static lv_obj_t *s_alert_sub;
static lv_obj_t *s_alert_title;
static lv_obj_t *s_alert_icon;
static lv_obj_t *s_alert_flash;

static lv_obj_t *s_offline;
static lv_obj_t *s_offline_title;
static lv_obj_t *s_offline_sub;
static lv_obj_t *s_tp_dot;
static lv_obj_t *s_tp_label;

static int         s_focus_idx;
static std::string s_muted_key;
static std::string s_last_sig;
static bool        s_last_link;
static char        s_last_clock[8] = "--:--";
static int         s_last_batt = -2;
static bool        s_last_chg;
static bool        s_booted;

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

static void toggle_settings(void)
{
    if (lv_obj_has_flag(s_settings, LV_OBJ_FLAG_HIDDEN)) {
        if (s_notifications) lv_obj_add_flag(s_notifications, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_settings, LV_OBJ_FLAG_HIDDEN);
        lv_obj_move_foreground(s_settings);
    } else {
        lv_obj_add_flag(s_settings, LV_OBJ_FLAG_HIDDEN);
    }
}

static void toggle_notifications(void)
{
    if (lv_obj_has_flag(s_notifications, LV_OBJ_FLAG_HIDDEN)) {
        lv_obj_add_flag(s_settings, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_notifications, LV_OBJ_FLAG_HIDDEN);
        lv_obj_move_foreground(s_notifications);
    } else {
        lv_obj_add_flag(s_notifications, LV_OBJ_FLAG_HIDDEN);
    }
}

static void fill_rect(lv_obj_t *o, int x, int y, int w, int h, uint32_t color, int radius, lv_opa_t opa)
{
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_bg_color(o, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(o, opa, 0);
    lv_obj_set_style_radius(o, radius, 0);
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
    if (pct > 80) return C_RED;
    if (pct > 55) return C_ORANGE;
    return C_GREEN;
}

/* ---------------- 结构搭建 ---------------- */
static void build_statusbar(void)
{
    lv_obj_t *bar = new_obj(s_screen);
    fill_rect(bar, 0, 0, W, STATUS_H, C_PANEL, 0, LV_OPA_COVER);
    lv_obj_set_style_border_width(bar, 1, 0);
    lv_obj_set_style_border_color(bar, lv_color_hex(C_BORDER), 0);
    lv_obj_set_style_border_side(bar, LV_BORDER_SIDE_BOTTOM, 0);

    s_dot_usb = new_obj(bar);
    fill_rect(s_dot_usb, 10, 10, 6, 6, C_GREEN, 3, LV_OPA_COVER);

    s_lbl_usb = new_label(bar, &vf_12, C_MUTED, "USB");
    lv_obj_set_pos(s_lbl_usb, 20, 5);

    lv_obj_t *settings = new_obj(bar);
    fill_rect(settings, 300, 2, 52, 22, C_PANEL2, 4, LV_OPA_COVER);
    lv_obj_add_flag(settings, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(settings, [](lv_event_t *) { toggle_settings(); }, LV_EVENT_CLICKED, nullptr);
    lv_obj_center(new_label(settings, &vf_12, C_TEXT, "设置"));

    lv_obj_t *notifications = new_obj(bar);
    fill_rect(notifications, 109, 2, 80, 22, C_PANEL2, 4, LV_OPA_COVER);
    lv_obj_add_flag(notifications, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(notifications, [](lv_event_t *) { toggle_notifications(); },
                        LV_EVENT_CLICKED, nullptr);
    s_notification_badge = new_label(notifications, &vf_12, C_TEXT, "通知");
    lv_obj_center(s_notification_badge);

    s_lbl_clock = new_label(bar, &vf_16, C_TEXT, "--:--");
    lv_obj_set_style_text_letter_space(s_lbl_clock, 1, 0);
    lv_obj_align(s_lbl_clock, LV_ALIGN_TOP_MID, 0, 4);

    s_lbl_batt = new_label(bar, &vf_12, C_MUTED, "");
    lv_obj_align(s_lbl_batt, LV_ALIGN_TOP_RIGHT, -10, 5);

    s_batt_body = new_obj(bar);
    lv_obj_set_size(s_batt_body, 18, 9);
    lv_obj_align(s_batt_body, LV_ALIGN_TOP_RIGHT, -42, 8);
    lv_obj_set_style_border_width(s_batt_body, 1, 0);
    lv_obj_set_style_border_color(s_batt_body, lv_color_hex(C_MUTED), 0);
    lv_obj_set_style_radius(s_batt_body, 2, 0);

    s_batt_fill = new_obj(s_batt_body);
    fill_rect(s_batt_fill, 2, 2, 10, 5, C_GREEN, 1, LV_OPA_COVER);

    lv_obj_t *cap = new_obj(bar);
    fill_rect(cap, W - 24, 10, 2, 5, C_MUTED, 1, LV_OPA_COVER);
}

static void build_agent_column(void)
{
    lv_obj_t *col = new_obj(s_screen);
    fill_rect(col, 0, STATUS_H, LEFT_W, LEFT_H, C_LEFT, 0, LV_OPA_COVER);
    lv_obj_set_style_border_width(col, 1, 0);
    lv_obj_set_style_border_color(col, lv_color_hex(C_BORDER), 0);
    lv_obj_set_style_border_side(col, LV_BORDER_SIDE_RIGHT, 0);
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
        lv_obj_set_style_border_width(c, 1, 0);
        lv_obj_set_style_border_color(c, lv_color_hex(C_BORDER), 0);
        lv_obj_add_flag(c, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_flag(c, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_event_cb(c, [](lv_event_t *e) {
            s_focus_idx = (int)(intptr_t)lv_event_get_user_data(e);
            s_last_sig.clear();
        }, LV_EVENT_CLICKED, (void *)(intptr_t)i);

        lv_obj_t *bar = new_obj(c);
        fill_rect(bar, 0, 0, 3, CARD_H, C_GRAY, 7, LV_OPA_COVER);

        lv_obj_t *name = new_label(c, &vf_16, C_TEXT, "Agent");
        lv_obj_set_pos(name, 12, 8);
        lv_obj_set_width(name, 96);
        lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);

        lv_obj_t *badge = new_label(c, &vf_12, C_DARK, "IDLE");
        lv_obj_set_style_bg_color(badge, lv_color_hex(C_GRAY), 0);
        lv_obj_set_style_bg_opa(badge, LV_OPA_COVER, 0);
        lv_obj_set_style_radius(badge, 3, 0);
        lv_obj_set_style_pad_left(badge, 4, 0);
        lv_obj_set_style_pad_right(badge, 4, 0);
        lv_obj_set_style_pad_top(badge, 1, 0);
        lv_obj_set_style_pad_bottom(badge, 1, 0);
        lv_obj_align(badge, LV_ALIGN_TOP_RIGHT, -8, 8);

        lv_obj_t *project = new_label(c, &vf_12, C_DIM, "");
        lv_obj_set_pos(project, 12, 32);
        lv_obj_set_width(project, CARD_W - 24);
        lv_label_set_long_mode(project, LV_LABEL_LONG_DOT);

        s_cards[i].root = c;
        s_cards[i].bar = bar;
        s_cards[i].name = name;
        s_cards[i].badge = badge;
        s_cards[i].project = project;
    }
}

static void build_focus_panel(void)
{
    const int x = LEFT_W + 14;
    const int w = W - x - 12;

    s_lbl_focus_kicker = new_label(s_screen, &vf_12, C_DIM, "FOCUS");
    lv_obj_set_style_text_letter_space(s_lbl_focus_kicker, 3, 0);
    lv_obj_set_pos(s_lbl_focus_kicker, x, STATUS_H + 10);

    s_lbl_focus_name = new_label(s_screen, &vf_24, C_TEXT, "等待 Agent");
    lv_obj_set_pos(s_lbl_focus_name, x, STATUS_H + 26);
    lv_obj_set_width(s_lbl_focus_name, w);
    lv_label_set_long_mode(s_lbl_focus_name, LV_LABEL_LONG_DOT);

    s_lbl_focus_project = new_label(s_screen, &vf_12, C_MUTED, "USB CDC 已就绪");
    lv_obj_set_pos(s_lbl_focus_project, x, STATUS_H + 58);
    lv_obj_set_width(s_lbl_focus_project, w);
    lv_label_set_long_mode(s_lbl_focus_project, LV_LABEL_LONG_DOT);

    s_pill = new_obj(s_screen);
    lv_obj_set_style_bg_color(s_pill, lv_color_hex(C_GRAY), 0);
    lv_obj_set_style_bg_opa(s_pill, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(s_pill, 6, 0);
    lv_obj_set_style_pad_left(s_pill, 10, 0);
    lv_obj_set_style_pad_right(s_pill, 10, 0);
    lv_obj_set_style_pad_top(s_pill, 4, 0);
    lv_obj_set_style_pad_bottom(s_pill, 4, 0);
    lv_obj_set_style_pad_column(s_pill, 6, 0);
    lv_obj_set_flex_flow(s_pill, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(s_pill, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_size(s_pill, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_pos(s_pill, x, STATUS_H + 78);

    s_pill_dot = new_obj(s_pill);
    fill_rect(s_pill_dot, 0, 0, 6, 6, C_DARK, 3, LV_OPA_COVER);

    s_lbl_pill = new_label(s_pill, &vf_16, C_DARK, "IDLE");

    static const char *kv_names[4] = {"状态", "运行", "操作", "模型"};
    for (int i = 0; i < 4; i++) {
        s_kv_label[i] = new_label(s_screen, &vf_12, C_MUTED, kv_names[i]);
        lv_obj_set_pos(s_kv_label[i], x, STATUS_H + 112 + i * 22);

        s_kv_value[i] = new_label(s_screen, &vf_12, C_TEXT, "-");
        lv_obj_set_pos(s_kv_value[i], x + 60, STATUS_H + 112 + i * 22);
        lv_obj_set_width(s_kv_value[i], w - 60);
        lv_obj_set_style_text_align(s_kv_value[i], LV_TEXT_ALIGN_RIGHT, 0);
        lv_label_set_long_mode(s_kv_value[i], LV_LABEL_LONG_DOT);
    }

    s_btn = lv_btn_create(s_screen);
    lv_obj_remove_style_all(s_btn);
    lv_obj_set_pos(s_btn, x, H - QUOTA_H - 40);
    lv_obj_set_size(s_btn, w, 32);
    lv_obj_set_style_bg_color(s_btn, lv_color_hex(C_PANEL2), 0);
    lv_obj_set_style_bg_opa(s_btn, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(s_btn, 7, 0);
    lv_obj_set_style_border_width(s_btn, 1, 0);
    lv_obj_set_style_border_color(s_btn, lv_color_hex(C_BORDER), 0);
    lv_obj_add_event_cb(s_btn, [](lv_event_t *) {
        // 本地静音：把当前所有 needs_you 记为已读（不影响 PC 端状态）
        VibeSnapshot snap;
        int64_t last;
        uint32_t pkts;
        if (vibe_bus_get(&snap, &last, &pkts)) {
            std::string key;
            for (auto &a : snap.agents) {
                if (a.status == VibeStatus::NeedsYou) key += a.id + ",";
            }
            if (!key.empty()) s_muted_key = key;
        }
        s_last_sig.clear();
    }, LV_EVENT_CLICKED, NULL);

    s_lbl_btn = new_label(s_btn, &vf_16, C_TEXT, "静音提醒");
    lv_obj_center(s_lbl_btn);
}

static void build_quota_bar(void)
{
    lv_obj_t *bar = new_obj(s_screen);
    fill_rect(bar, 0, H - QUOTA_H, W, QUOTA_H, C_PANEL, 0, LV_OPA_COVER);
    lv_obj_set_style_border_width(bar, 1, 0);
    lv_obj_set_style_border_color(bar, lv_color_hex(C_BORDER), 0);
    lv_obj_set_style_border_side(bar, LV_BORDER_SIDE_TOP, 0);
    s_usage_label = new_label(bar, &vf_12, C_TEXT, "");
    lv_obj_align(s_usage_label, LV_ALIGN_LEFT_MID, 14, 0);

    const int slot_w = 150;
    const int start_x = 16;
    for (int i = 0; i < 3; i++) {
        int x = start_x + i * (slot_w + 8);

        quota_item_t *q = &s_quota[i];
        q->root = new_obj(bar);
        fill_rect(q->root, x, 8, slot_w, 14, C_PANEL, 0, LV_OPA_TRANSP);
        lv_obj_add_flag(q->root, LV_OBJ_FLAG_HIDDEN);

        q->label = new_label(q->root, &vf_12, C_MUTED, "");
        lv_obj_set_pos(q->label, 0, 0);
        lv_obj_set_width(q->label, 44);
        lv_label_set_long_mode(q->label, LV_LABEL_LONG_DOT);

        q->track = new_obj(q->root);
        fill_rect(q->track, 46, 5, 60, 5, 0x30363D, 2, LV_OPA_COVER);

        q->fill = new_obj(q->track);
        fill_rect(q->fill, 0, 0, 30, 5, C_GREEN, 2, LV_OPA_COVER);

        q->pct = new_label(q->root, &vf_12, C_TEXT, "0%");
        lv_obj_set_pos(q->pct, 112, 0);
    }
}

static void apply_brightness(int value)
{
    vibe_board_set_brightness(value);
    lv_label_set_text_fmt(s_brightness_label, "屏幕亮度 %d%%", value);
}

static void build_settings(void)
{
    s_settings = new_obj(s_screen);
    fill_rect(s_settings, 0, 0, W, H, C_SCREEN, 0, LV_OPA_COVER);
    lv_obj_add_flag(s_settings, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_HIDDEN);
    lv_obj_t *title = new_label(s_settings, &vf_24, C_TEXT, "设置");
    lv_obj_set_pos(title, 20, 15);
    lv_obj_t *back = new_obj(s_settings);
    fill_rect(back, 392, 12, 70, 34, C_PANEL2, 6, LV_OPA_COVER);
    lv_obj_add_flag(back, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_center(new_label(back, &vf_16, C_TEXT, "返回"));
    lv_obj_add_event_cb(back, [](lv_event_t *) { toggle_settings(); }, LV_EVENT_CLICKED, nullptr);

    s_brightness_label = new_label(s_settings, &vf_16, C_TEXT, "");
    lv_obj_set_pos(s_brightness_label, 24, 76);
    lv_label_set_text_fmt(s_brightness_label, "屏幕亮度 %u%%", (unsigned)vibe_board_brightness());
    s_brightness_slider = lv_slider_create(s_settings);
    lv_obj_set_pos(s_brightness_slider, 28, 119);
    lv_obj_set_size(s_brightness_slider, 410, 16);
    lv_slider_set_range(s_brightness_slider, 10, 100);
    lv_slider_set_value(s_brightness_slider, vibe_board_brightness(), LV_ANIM_OFF);
    lv_obj_add_event_cb(s_brightness_slider, [](lv_event_t *) {
        apply_brightness(lv_slider_get_value(s_brightness_slider));
    }, LV_EVENT_VALUE_CHANGED, nullptr);
    lv_obj_add_event_cb(s_brightness_slider, [](lv_event_t *) {
        vibe_board_save_brightness();
    }, LV_EVENT_RELEASED, nullptr);
    lv_obj_t *help = new_label(s_settings, &vf_12, C_MUTED, "短按 BOOT 调亮度  长按 BOOT 查看通知");
    lv_obj_set_pos(help, 24, 153);
    s_settings_usage = new_label(s_settings, &vf_16, C_TEXT, "等待用量数据");
    lv_obj_set_pos(s_settings_usage, 24, 214);
}

static void build_notifications(void)
{
    s_notifications = new_obj(s_screen);
    fill_rect(s_notifications, 0, 0, W, H, C_SCREEN, 0, LV_OPA_COVER);
    lv_obj_add_flag(s_notifications, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_HIDDEN);
    lv_obj_t *title = new_label(s_notifications, &vf_24, C_TEXT, "Windows 通知");
    lv_obj_set_pos(title, 20, 15);
    lv_obj_t *back = new_obj(s_notifications);
    fill_rect(back, 392, 12, 70, 34, C_PANEL2, 6, LV_OPA_COVER);
    lv_obj_add_flag(back, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_center(new_label(back, &vf_16, C_TEXT, "返回"));
    lv_obj_add_event_cb(back, [](lv_event_t *) { toggle_notifications(); },
                        LV_EVENT_CLICKED, nullptr);
    s_notification_status = new_label(s_notifications, &vf_16, C_MUTED, "等待通知同步");
    lv_obj_set_pos(s_notification_status, 20, 57);
    for (int i = 0; i < 4; ++i) {
        lv_obj_t *row = new_obj(s_notifications);
        fill_rect(row, 20, 82 + i * 56, 440, 54, C_PANEL, 5, LV_OPA_COVER);

        lv_obj_t *bar = new_obj(row);
        fill_rect(bar, 0, 0, 4, 54, C_ORANGE, 0, LV_OPA_COVER);
        lv_obj_add_flag(bar, LV_OBJ_FLAG_HIDDEN);

        lv_obj_t *title = new_label(row, &vf_16, C_TEXT, "");
        lv_obj_set_pos(title, 16, 7);
        lv_obj_set_width(title, 306);
        lv_label_set_long_mode(title, LV_LABEL_LONG_DOT);

        lv_obj_t *body = new_label(row, &vf_12, C_MUTED, "");
        lv_obj_set_pos(body, 16, 31);
        lv_obj_set_width(body, 306);
        lv_label_set_long_mode(body, LV_LABEL_LONG_DOT);

        lv_obj_t *app = new_label(row, &vf_12, C_DIM, "");
        lv_obj_set_pos(app, 330, 9);
        lv_obj_set_width(app, 96);
        lv_obj_set_style_text_align(app, LV_TEXT_ALIGN_RIGHT, 0);
        lv_label_set_long_mode(app, LV_LABEL_LONG_DOT);

        s_notification_rows[i]   = row;
        s_notification_bars[i]   = bar;
        s_notification_titles[i] = title;
        s_notification_bodies[i] = body;
        s_notification_apps[i]   = app;
    }
}

static const int64_t NOTICE_NEW_WINDOW = 120;   // 秒：新通知高亮时长

static bool notice_is_new(const VibeSnapshot &snap, const VibeNotice &n)
{
    if (n.ts <= 0 || snap.ts <= 0) return false;
    const int64_t age = snap.ts - n.ts;
    return age >= -5 && age <= NOTICE_NEW_WINDOW;
}

static void render_notifications(const VibeSnapshot &snap, bool connected)
{
    const int count = connected ? snap.notification_count : -1;

    int fresh = 0;
    if (count >= 0) {
        for (const auto &n : snap.notifications) {
            if (notice_is_new(snap, n)) fresh++;
        }
        lv_label_set_text_fmt(s_notification_badge, fresh > 0 ? "通知 %d*" : "通知 %d", count);
        if (fresh > 0) {
            lv_label_set_text_fmt(s_notification_status, "通知中心 · %d 条 · %d 条新", count, fresh);
            lv_obj_set_style_text_color(s_notification_status, lv_color_hex(C_ORANGE), 0);
        } else {
            lv_label_set_text_fmt(s_notification_status, "通知中心 · %d 条", count);
            lv_obj_set_style_text_color(s_notification_status, lv_color_hex(C_MUTED), 0);
        }
    } else {
        lv_label_set_text(s_notification_badge, "通知");
        lv_label_set_text(s_notification_status, connected ? "通知同步未开启" : "等待 PC 连接");
        lv_obj_set_style_text_color(s_notification_status, lv_color_hex(C_MUTED), 0);
    }

    for (size_t i = 0; i < 4; ++i) {
        lv_obj_t *row = s_notification_rows[i];
        if (count < 0 || i >= snap.notifications.size()) {
            lv_obj_add_flag(row, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        const VibeNotice &n = snap.notifications[i];
        const bool is_new = notice_is_new(snap, n);

        lv_label_set_text(s_notification_titles[i], n.title.empty() ? n.app.c_str() : n.title.c_str());
        lv_label_set_text(s_notification_bodies[i], n.body.c_str());
        lv_label_set_text(s_notification_apps[i], n.title.empty() ? "" : n.app.c_str());

        lv_obj_set_style_bg_color(row, lv_color_hex(is_new ? C_FOCUS_BG : C_PANEL), 0);
        lv_obj_set_style_text_color(s_notification_titles[i],
                                    lv_color_hex(is_new ? C_ORANGE : C_TEXT), 0);
        if (is_new) {
            lv_obj_clear_flag(s_notification_bars[i], LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_add_flag(s_notification_bars[i], LV_OBJ_FLAG_HIDDEN);
        }
        lv_obj_clear_flag(row, LV_OBJ_FLAG_HIDDEN);
    }
}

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
        s_muted_key = "";
        VibeSnapshot snap;
        int64_t last;
        uint32_t pkts;
        if (vibe_bus_get(&snap, &last, &pkts)) {
            std::string key;
            for (auto &a : snap.agents) {
                if (a.status == VibeStatus::NeedsYou) key += a.id + ",";
            }
            s_muted_key = key;
        }
        lv_obj_add_flag(s_alert, LV_OBJ_FLAG_HIDDEN);
        s_last_sig.clear();
    }, LV_EVENT_CLICKED, NULL);

    s_alert_flash = new_obj(s_alert);
    lv_obj_set_pos(s_alert_flash, 0, 0);
    lv_obj_set_size(s_alert_flash, W, H);
    lv_obj_set_style_bg_color(s_alert_flash, lv_color_white(), 0);
    lv_obj_set_style_bg_opa(s_alert_flash, LV_OPA_TRANSP, 0);
    // 装饰层不能吃掉点击，否则「点击屏幕消警」失效
    lv_obj_clear_flag(s_alert_flash, LV_OBJ_FLAG_CLICKABLE);

    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, s_alert_flash);
    lv_anim_set_values(&a, 0, 34);
    lv_anim_set_time(&a, 800);
    lv_anim_set_playback_time(&a, 800);
    lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    lv_anim_set_exec_cb(&a, [](void *var, int32_t v) {
        lv_obj_set_style_bg_opa((lv_obj_t *)var, (lv_opa_t)v, 0);
    });
    lv_anim_start(&a);

    s_alert_icon = new_obj(s_alert);
    lv_obj_set_size(s_alert_icon, 40, 40);
    lv_obj_align(s_alert_icon, LV_ALIGN_TOP_MID, 0, 34);
    lv_obj_set_style_border_width(s_alert_icon, 3, 0);
    lv_obj_set_style_border_color(s_alert_icon, lv_color_hex(0x1A1206), 0);
    lv_obj_set_style_radius(s_alert_icon, 20, 0);
    lv_obj_t *bang = new_label(s_alert_icon, &lv_font_montserrat_24, 0x1A1206, "!");
    lv_obj_center(bang);
    lv_obj_clear_flag(s_alert_icon, LV_OBJ_FLAG_CLICKABLE);

    s_alert_kicker = new_label(s_alert, &vf_12, 0x4A2E0B, "");
    lv_obj_set_style_text_letter_space(s_alert_kicker, 2, 0);
    lv_obj_align(s_alert_kicker, LV_ALIGN_TOP_MID, 0, 84);

    s_alert_title = new_label(s_alert, &lv_font_montserrat_48, 0x1A1206, "NEEDS YOU");
    lv_obj_align(s_alert_title, LV_ALIGN_TOP_MID, 0, 106);

    s_alert_sub = new_label(s_alert, &vf_16, 0x4A2E0B, "等待权限确认");
    lv_obj_align(s_alert_sub, LV_ALIGN_TOP_MID, 0, 176);

    lv_obj_t *hint = new_label(s_alert, &vf_12, 0x5A3A12, "点击屏幕消警 · BOOT 静音");
    lv_obj_align(hint, LV_ALIGN_BOTTOM_MID, 0, -14);
}

static void build_offline(void)
{
    s_offline = new_obj(s_screen);
    lv_obj_set_pos(s_offline, 0, 0);
    lv_obj_set_size(s_offline, W, H);
    lv_obj_set_style_bg_color(s_offline, lv_color_hex(0x21334A), 0);
    lv_obj_set_style_bg_opa(s_offline, LV_OPA_COVER, 0);
    lv_obj_add_flag(s_offline, LV_OBJ_FLAG_HIDDEN);
    // 这一层是全屏的：必须可点，才能在没接 PC 时做触摸自检
    lv_obj_add_flag(s_offline, LV_OBJ_FLAG_CLICKABLE);

    s_offline_title = new_label(s_offline, &vf_24, C_TEXT, "等待 PC 连接");
    lv_obj_align(s_offline_title, LV_ALIGN_CENTER, 0, -14);

    s_offline_sub = new_label(s_offline, &vf_12, C_TEXT, "USB CDC · 0 字节");
    lv_obj_align(s_offline_sub, LV_ALIGN_CENTER, 0, 18);

    s_tp_label = new_label(s_offline, &vf_12, C_TEXT, "触摸自检：点一下屏幕");
    lv_obj_align(s_tp_label, LV_ALIGN_BOTTOM_MID, 0, -12);

    s_tp_dot = new_obj(s_offline);
    lv_obj_set_size(s_tp_dot, 10, 10);
    lv_obj_set_style_radius(s_tp_dot, 5, 0);
    lv_obj_set_style_bg_color(s_tp_dot, lv_color_hex(C_GREEN), 0);
    lv_obj_set_style_bg_opa(s_tp_dot, LV_OPA_COVER, 0);
    lv_obj_add_flag(s_tp_dot, LV_OBJ_FLAG_HIDDEN);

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

/* ---------------- 渲染 ---------------- */
static void render_status(bool link_ok, bool charging, int batt, const char *clock)
{
    lv_obj_set_style_bg_color(s_dot_usb, lv_color_hex(link_ok ? C_GREEN : C_RED), 0);
    lv_obj_set_style_text_color(s_lbl_usb, lv_color_hex(link_ok ? C_MUTED : C_DIM), 0);
    lv_label_set_text(s_lbl_clock, clock);

    if (batt >= 0) {
        lv_label_set_text_fmt(s_lbl_batt, "%d%%", batt);
        int fill_w = (batt * 13) / 100;
        if (fill_w < 1) fill_w = 1;
        lv_obj_set_width(s_batt_fill, fill_w);
        lv_obj_set_style_bg_color(s_batt_fill, lv_color_hex(quota_color(batt)), 0);
    } else {
        lv_label_set_text(s_lbl_batt, charging ? "USB" : "--");
        lv_obj_set_width(s_batt_fill, 13);
        lv_obj_set_style_bg_color(s_batt_fill, lv_color_hex(C_DIM), 0);
    }
}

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
        lv_obj_align(c->badge, LV_ALIGN_TOP_RIGHT, -8, 8);
    }
}

static void render_focus(const VibeSnapshot &snap)
{
    bool has = !snap.agents.empty() && s_focus_idx >= 0 && s_focus_idx < (int)snap.agents.size();
    if (!has) {
        lv_label_set_text(s_lbl_focus_name, "等待 Agent");
        lv_label_set_text(s_lbl_focus_project, "USB CDC 已就绪");
        lv_label_set_text(s_lbl_pill, "IDLE");
        lv_obj_set_style_bg_color(s_pill, lv_color_hex(C_GRAY), 0);
        for (int i = 0; i < 4; i++) {
            lv_label_set_text(s_kv_value[i], i == 0 ? "空闲" : "-");
        }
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

static std::string needy_key(const VibeSnapshot &snap)
{
    std::vector<std::string> keys;
    for (auto &a : snap.agents) {
        if (a.status == VibeStatus::NeedsYou) {
            keys.push_back(a.id.empty() ? a.name : a.id);
        }
    }
    std::sort(keys.begin(), keys.end());
    std::string out;
    for (auto &k : keys) out += k + ",";
    return out;
}

static int first_needy(const VibeSnapshot &snap)
{
    for (size_t i = 0; i < snap.agents.size(); i++) {
        if (snap.agents[i].status == VibeStatus::NeedsYou) return (int)i;
    }
    return -1;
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

    int idx = first_needy(snap);
    if (idx < 0) return;
    const VibeAgent &a = snap.agents[idx];

    lv_label_set_text_fmt(s_alert_kicker, "%s · %s",
                          upper_ascii(a.name).c_str(), upper_ascii(a.project).c_str());
    lv_label_set_text(s_alert_sub, a.action.empty() ? "等待权限确认" : a.action.c_str());
}

static void render_quota(const VibeSnapshot &snap)
{
    int i = 0;
    for (auto &kv : snap.quota) {
        if (i >= 3) break;
        quota_item_t *q = &s_quota[i];
        lv_obj_clear_flag(q->root, LV_OBJ_FLAG_HIDDEN);
        lv_label_set_text(q->label, upper_ascii(kv.first).c_str());
        lv_obj_set_width(q->fill, (kv.second * 60) / 100);
        lv_obj_set_style_bg_color(q->fill, lv_color_hex(quota_color(kv.second)), 0);
        lv_label_set_text_fmt(q->pct, "%d%%", kv.second);
        i++;
    }
    for (; i < 3; i++) {
        lv_obj_add_flag(s_quota[i].root, LV_OBJ_FLAG_HIDDEN);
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
    VibeSnapshot snap;
    int64_t last_rx_ms = 0;
    uint32_t packets = 0;
    vibe_bus_get(&snap, &last_rx_ms, &packets);

    int64_t now_ms = esp_timer_get_time() / 1000;
    bool link_ok = (last_rx_ms > 0) && (now_ms - last_rx_ms < 3000);

    if (snap.agents.empty()) {
        s_focus_idx = 0;
    } else if (s_focus_idx >= (int)snap.agents.size()) {
        s_focus_idx = 0;
    }

    // 一旦出现新的 needs_you 组合，自动重新弹提醒
    std::string nk = needy_key(snap);
    if (nk.empty()) {
        s_muted_key.clear();
    }
    bool alert_show = link_ok && !nk.empty() && nk != s_muted_key;

    // 状态栏时间/电量低频更新
    static int64_t last_clock_ms = 0;
    if (now_ms - last_clock_ms > 1000) {
        vibe_board_clock(s_last_clock, sizeof(s_last_clock));
        last_clock_ms = now_ms;
    }
    static int64_t last_batt_ms = 0;
    if (now_ms - last_batt_ms > 5000) {
        bool chg = false;
        int pct = vibe_board_battery(&chg);
        s_last_batt = pct;
        s_last_chg = chg;
        last_batt_ms = now_ms;
    }

    // 物理 BOOT 键（GPIO0）消警
    static int64_t pressed_at = 0;
    static bool long_press = false;
    bool btn = gpio_get_level(GPIO_NUM_0);
    if (!btn) {
        if (!pressed_at) pressed_at = now_ms;
        if (!long_press && now_ms - pressed_at >= 900) {
            if (!lv_obj_has_flag(s_settings, LV_OBJ_FLAG_HIDDEN) ||
                !lv_obj_has_flag(s_notifications, LV_OBJ_FLAG_HIDDEN)) {
                toggle_notifications();
            } else {
                toggle_settings();
            }
            long_press = true;
        }
    } else if (pressed_at) {
        if (!long_press) {
            if (!lv_obj_has_flag(s_settings, LV_OBJ_FLAG_HIDDEN)) {
                int level = vibe_board_brightness();
                level = level >= 100 ? 10 : std::min(100, level + 10);
                lv_slider_set_value(s_brightness_slider, level, LV_ANIM_OFF);
                apply_brightness(level);
                vibe_board_save_brightness();
            } else if (!lv_obj_has_flag(s_notifications, LV_OBJ_FLAG_HIDDEN)) {
                toggle_notifications();
            } else if (alert_show) {
                s_muted_key = nk;
            } else if (snap.agents.size() > 1) {
                s_focus_idx = (s_focus_idx + 1) % snap.agents.size();
                lv_obj_scroll_to_view(s_cards[s_focus_idx].root, LV_ANIM_ON);
            }
        }
        pressed_at = 0;
        long_press = false;
    }

    // 构建签名，避免无意义的整屏重绘
    std::string sig;
    sig.reserve(512);
    sig += link_ok ? "L1" : "L0";
    sig += snap.ts ? "S1" : "S0";
    sig += snap.usage_date + "|" + std::to_string(snap.tokens) + "|" + std::to_string(snap.calls);
    sig += "|" + std::to_string(snap.notification_count);
    for (const auto &entry : snap.notifications) {
        sig += "\x1f" + entry.app + "\x1f" + entry.title + "\x1f" + entry.body
             + "\x1f" + std::to_string(entry.ts);
    }
    sig += "|";
    sig += std::to_string(s_focus_idx);
    sig += "|";
    sig += alert_show ? "A1" : "A0";
    sig += "|";
    sig += s_last_clock;
    sig += "|";
    sig += std::to_string(s_last_batt);
    sig += std::to_string(s_last_chg ? 1 : 0);
    for (auto &a : snap.agents) {
        sig += a.id + "\x1f" + a.name + "\x1f" + a.project + "\x1f" +
               a.meta + "\x1f" + a.action + "\x1f" + a.model + "\x1f" +
               vibe_status_id(a.status) + "\x1e";
    }
    for (auto &kv : snap.quota) {
        sig += kv.first + ":" + std::to_string(kv.second) + ";";
    }

    if (sig == s_last_sig) return;
    s_last_sig = sig;

    render_status(link_ok, s_last_chg, s_last_batt, s_last_clock);
    render_notifications(snap, link_ok);
    if (!link_ok && snap.ts) lv_label_set_text(s_lbl_usb, "离线记录");
    render_cards(snap);
    render_focus(snap);
    render_quota(snap);
    char usage[112];
    snprintf(usage, sizeof(usage), "%s  Token %llu  工具调用 %llu 次",
             snap.usage_date.c_str(), (unsigned long long)snap.tokens, (unsigned long long)snap.calls);
    lv_label_set_text(s_settings_usage, snap.usage_date.empty() ? "等待用量数据" : usage);
    lv_label_set_text(s_usage_label, snap.usage_date.empty() || !snap.quota.empty() ? "" : usage);
    render_alert(snap, alert_show);
    render_offline(!link_ok && !snap.ts, packets);
    if (!lv_obj_has_flag(s_settings, LV_OBJ_FLAG_HIDDEN)) lv_obj_move_foreground(s_settings);
    if (!lv_obj_has_flag(s_notifications, LV_OBJ_FLAG_HIDDEN)) lv_obj_move_foreground(s_notifications);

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

    build_statusbar();
    build_agent_column();
    build_focus_panel();
    build_quota_bar();
    build_alert();
    build_offline();
    build_settings();
    build_notifications();

    lv_timer_create([](lv_timer_t *) { vibe_ui_refresh(); }, 200, NULL);

    // 上电时先绘制待连接页，再点亮背光，避免显示面板 RAM 中的残留数据。
    render_offline(true, 0);
    lv_refr_now(NULL);
    vibe_board_set_brightness(vibe_board_brightness());

    lvgl_port_unlock();

    // BOOT 键（GPIO0）作为物理消警键
    gpio_config_t io = {};
    io.pin_bit_mask = 1ULL << GPIO_NUM_0;
    io.mode = GPIO_MODE_INPUT;
    io.pull_up_en = GPIO_PULLUP_ENABLE;
    gpio_config(&io);

    ESP_LOGI(TAG, "UI 初始化完成 %dx%d", lv_disp_get_hor_res(NULL), lv_disp_get_ver_res(NULL));
}
