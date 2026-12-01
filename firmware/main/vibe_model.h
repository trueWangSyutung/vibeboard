// VibeBoard 设备端数据模型 —— 与 Wire Protocol v2 一一对应
#pragma once

#include <stdint.h>
#include <stddef.h>
#include <string>
#include <vector>
#include <map>

#define VIBE_MAX_AGENTS 12   // 设备端卡片槽位上限
#define VIBE_MAX_NEWS   10   // 资讯列表槽位
#define VIBE_MAX_NOTICES 8   // 通知列表槽位
#define VIBE_MAX_LINE   6144 // 单行报文上限（含资讯标题，比 v1 放大）

enum class VibeStatus {
    Idle = 0,
    Working,
    NeedsYou,
    Error,
    Done,
};

struct VibeAgent {
    std::string id;
    std::string name;
    std::string project;
    std::string meta;
    std::string action;
    std::string model;
    VibeStatus  status = VibeStatus::Idle;
};

struct VibeNotice {
    std::string app;
    std::string title;
    std::string body;
    int64_t     ts = 0;      // 通知到达时间（Unix 秒），用来判断“新”
};

struct VibeNews {
    int         id = 0;
    std::string title;
    std::string cat;
    std::string source;
    int64_t     ts = 0;
};

struct VibeWeather {
    bool        ok = false;
    int         temp = 0;
    int         hum = 0;
    std::string desc;
    std::string city;
    std::string wind;
};

struct VibeSnapshot {
    int    version = 2;
    int64_t ts = 0;
    uint64_t tokens = 0;
    uint64_t calls = 0;
    std::string usage_date;
    int notification_count = -1;
    int notification_unread = 0;
    std::vector<VibeNotice> notifications;
    std::vector<VibeAgent> agents;
    std::vector<VibeNews> news;
    VibeWeather weather;
    std::map<std::string, int> quota;   // 平台 -> 百分比
};

// 资讯正文（按需下发，独立于周期快照）
struct VibeNewsDetail {
    bool        valid = false;
    int         id = 0;
    std::string title;
    std::string cat;
    std::string source;
    std::string body;
    int64_t     ts = 0;
};

// 二进制帧头：kind = photo.begin / ota.begin，后面紧跟 len 字节原始数据
struct VibeBlob {
    bool        valid = false;
    std::string kind;
    int         w = 0;
    int         h = 0;
    uint32_t    len = 0;
    uint32_t    crc = 0;
};

// 解析一条 JSON Lines 报文；成功时写入 out 并返回 true
bool vibe_parse_snapshot(const char *json, size_t len, VibeSnapshot *out);
bool vibe_parse_detail(const char *json, size_t len, VibeNewsDetail *out);
bool vibe_parse_blob(const char *json, size_t len, VibeBlob *out);

// PC → 设备的指令：{"kind":"page.set","p":1} / {"kind":"photo.clear"} / {"kind":"reboot"}
struct VibeCmd {
    bool        valid = false;
    std::string kind;
    int         p = 0;
};
bool vibe_parse_cmd(const char *json, size_t len, VibeCmd *out);

VibeStatus  vibe_status_from_str(const char *s);
const char *vibe_status_id(VibeStatus s);       // idle / working / ...
const char *vibe_status_label(VibeStatus s);    // IDLE / WORKING / ...
const char *vibe_status_cn(VibeStatus s);       // 空闲 / 工作中 / ...
uint32_t    vibe_status_color(VibeStatus s);    // 0xRRGGBB
