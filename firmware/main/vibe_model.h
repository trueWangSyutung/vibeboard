// VibeBoard 设备端数据模型 —— 与 Wire Protocol v1 一一对应
#pragma once

#include <stdint.h>
#include <stddef.h>
#include <string>
#include <vector>
#include <map>

#define VIBE_MAX_AGENTS 12   // 设备端卡片槽位上限
#define VIBE_MAX_LINE   4096 // 协议建议的最大行长度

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

struct VibeSnapshot {
    int    version = 1;
    int64_t ts = 0;
    uint64_t tokens = 0;
    uint64_t calls = 0;
    std::string usage_date;
    int notification_count = -1;
    std::vector<VibeNotice> notifications;
    std::vector<VibeAgent> agents;
    std::map<std::string, int> quota;   // 平台 -> 百分比
};

// 解析一条 JSON Lines 报文；成功时写入 out 并返回 true
bool vibe_parse_snapshot(const char *json, size_t len, VibeSnapshot *out);

VibeStatus  vibe_status_from_str(const char *s);
const char *vibe_status_id(VibeStatus s);       // idle / working / ...
const char *vibe_status_label(VibeStatus s);    // IDLE / WORKING / ...
const char *vibe_status_cn(VibeStatus s);       // 空闲 / 工作中 / ...
uint32_t    vibe_status_color(VibeStatus s);    // 0xRRGGBB
