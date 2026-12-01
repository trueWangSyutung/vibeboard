#include "vibe_model.h"

#include <string.h>
#include <strings.h>
#include "cJSON.h"

static std::string json_str(const cJSON *obj, const char *key)
{
    const cJSON *it = cJSON_GetObjectItemCaseSensitive(obj, key);
    if (cJSON_IsString(it) && it->valuestring) {
        return std::string(it->valuestring);
    }
    if (cJSON_IsNumber(it)) {
        char buf[32];
        snprintf(buf, sizeof(buf), "%d", it->valueint);
        return std::string(buf);
    }
    return std::string();
}

bool vibe_parse_snapshot(const char *json, size_t len, VibeSnapshot *out)
{
    if (!json || !out) return false;

    cJSON *root = cJSON_ParseWithLength(json, len);
    if (!root) return false;
    if (!cJSON_IsObject(root)) {
        cJSON_Delete(root);
        return false;
    }

    VibeSnapshot snap;

    const cJSON *v = cJSON_GetObjectItemCaseSensitive(root, "v");
    if (cJSON_IsNumber(v)) snap.version = v->valueint;

    const cJSON *ts = cJSON_GetObjectItemCaseSensitive(root, "ts");
    if (cJSON_IsNumber(ts)) snap.ts = (int64_t)ts->valuedouble;

    const cJSON *agents = cJSON_GetObjectItemCaseSensitive(root, "agents");
    if (!cJSON_IsArray(agents)) {
        cJSON_Delete(root);
        return false;
    }
    const cJSON *usage = cJSON_GetObjectItemCaseSensitive(root, "usage");
    if (cJSON_IsObject(usage)) {
        snap.usage_date = json_str(usage, "date");
        const cJSON *tokens = cJSON_GetObjectItemCaseSensitive(usage, "tokens");
        const cJSON *calls = cJSON_GetObjectItemCaseSensitive(usage, "calls");
        if (cJSON_IsNumber(tokens) && tokens->valuedouble >= 0 && tokens->valuedouble <= 9007199254740991.0) {
            snap.tokens = (uint64_t)tokens->valuedouble;
        }
        if (cJSON_IsNumber(calls) && calls->valuedouble >= 0 && calls->valuedouble <= 9007199254740991.0) {
            snap.calls = (uint64_t)calls->valuedouble;
        }
    }
    const cJSON *notifications = cJSON_GetObjectItemCaseSensitive(root, "notifications");
    const cJSON *count = cJSON_GetObjectItemCaseSensitive(notifications, "count");
    const cJSON *unread = cJSON_GetObjectItemCaseSensitive(notifications, "unread");
    if (cJSON_IsNumber(unread) && unread->valueint > 0) {
        snap.notification_unread = unread->valueint;
    }
    if (cJSON_IsNumber(count) && count->valueint >= 0) {
        snap.notification_count = count->valueint;
        const cJSON *items = cJSON_GetObjectItemCaseSensitive(notifications, "items");
        if (cJSON_IsArray(items)) {
            const cJSON *item;
            cJSON_ArrayForEach(item, items) {
                if ((int)snap.notifications.size() >= VIBE_MAX_NOTICES) break;
                VibeNotice notice;
                notice.app = json_str(item, "app");
                if (notice.app.empty()) continue;
                notice.title = json_str(item, "title");
                notice.body  = json_str(item, "body");
                const cJSON *nts = cJSON_GetObjectItemCaseSensitive(item, "ts");
                if (cJSON_IsNumber(nts)) notice.ts = (int64_t)nts->valuedouble;
                snap.notifications.push_back(std::move(notice));
            }
        }
    }

    const cJSON *weather = cJSON_GetObjectItemCaseSensitive(root, "weather");
    if (cJSON_IsObject(weather)) {
        snap.weather.desc = json_str(weather, "desc");
        snap.weather.city = json_str(weather, "city");
        snap.weather.wind = json_str(weather, "wind");
        const cJSON *temp = cJSON_GetObjectItemCaseSensitive(weather, "temp");
        const cJSON *hum  = cJSON_GetObjectItemCaseSensitive(weather, "hum");
        if (cJSON_IsNumber(temp)) snap.weather.temp = temp->valueint;
        if (cJSON_IsNumber(hum))  snap.weather.hum  = hum->valueint;
        snap.weather.ok = !snap.weather.desc.empty();
    }

    const cJSON *news = cJSON_GetObjectItemCaseSensitive(root, "news");
    const cJSON *news_items = cJSON_GetObjectItemCaseSensitive(news, "items");
    if (cJSON_IsArray(news_items)) {
        const cJSON *item;
        cJSON_ArrayForEach(item, news_items) {
            if ((int)snap.news.size() >= VIBE_MAX_NEWS) break;
            VibeNews n;
            const cJSON *nid = cJSON_GetObjectItemCaseSensitive(item, "id");
            if (cJSON_IsNumber(nid)) n.id = nid->valueint;
            n.title  = json_str(item, "title");
            n.cat    = json_str(item, "cat");
            n.source = json_str(item, "source");
            const cJSON *nts = cJSON_GetObjectItemCaseSensitive(item, "ts");
            if (cJSON_IsNumber(nts)) n.ts = (int64_t)nts->valuedouble;
            if (n.title.empty()) continue;
            snap.news.push_back(std::move(n));
        }
    }

    if (cJSON_IsArray(agents)) {
        const cJSON *item = nullptr;
        cJSON_ArrayForEach(item, agents) {
            if ((int)snap.agents.size() >= VIBE_MAX_AGENTS) break;
            if (!cJSON_IsObject(item)) continue;

            VibeAgent a;
            a.id      = json_str(item, "id");
            a.name    = json_str(item, "name");
            a.project = json_str(item, "project");
            a.meta    = json_str(item, "meta");
            a.action  = json_str(item, "action");
            a.model   = json_str(item, "model");
            a.status  = vibe_status_from_str(json_str(item, "status").c_str());
            if (a.name.empty()) a.name = "Agent";
            if (a.project.empty()) a.project = "-";
            snap.agents.push_back(std::move(a));
        }
    }

    const cJSON *quota = cJSON_GetObjectItemCaseSensitive(root, "quota");
    if (cJSON_IsObject(quota)) {
        const cJSON *q = nullptr;
        cJSON_ArrayForEach(q, quota) {
            if (cJSON_IsNumber(q) && q->string) {
                int pct = q->valueint;
                if (pct < 0) pct = 0;
                if (pct > 100) pct = 100;
                snap.quota[q->string] = pct;
            }
        }
    }

    cJSON_Delete(root);
    *out = std::move(snap);
    return true;
}

bool vibe_parse_detail(const char *json, size_t len, VibeNewsDetail *out)
{
    if (!json || !out) return false;
    cJSON *root = cJSON_ParseWithLength(json, len);
    if (!root || !cJSON_IsObject(root)) {
        cJSON_Delete(root);
        return false;
    }

    VibeNewsDetail d;
    const std::string kind = json_str(root, "kind");
    if (kind != "news.detail") {
        cJSON_Delete(root);
        return false;
    }
    const cJSON *id = cJSON_GetObjectItemCaseSensitive(root, "id");
    if (cJSON_IsNumber(id)) d.id = id->valueint;
    d.title  = json_str(root, "title");
    d.cat    = json_str(root, "cat");
    d.source = json_str(root, "source");
    d.body   = json_str(root, "body");
    const cJSON *ts = cJSON_GetObjectItemCaseSensitive(root, "ts");
    if (cJSON_IsNumber(ts)) d.ts = (int64_t)ts->valuedouble;
    d.valid = true;

    cJSON_Delete(root);
    *out = std::move(d);
    return true;
}

bool vibe_parse_blob(const char *json, size_t len, VibeBlob *out)
{
    if (!json || !out) return false;
    cJSON *root = cJSON_ParseWithLength(json, len);
    if (!root || !cJSON_IsObject(root)) {
        cJSON_Delete(root);
        return false;
    }
    VibeBlob b;
    b.kind = json_str(root, "kind");
    if (b.kind == "photo.end" || b.kind == "ota.end") {
        cJSON_Delete(root);
        out->kind = b.kind;          // 结束标记，交给上层忽略
        out->valid = false;
        return true;
    }
    if (b.kind != "photo.begin" && b.kind != "ota.begin") {
        cJSON_Delete(root);
        return false;
    }
    const cJSON *w = cJSON_GetObjectItemCaseSensitive(root, "w");
    const cJSON *h = cJSON_GetObjectItemCaseSensitive(root, "h");
    const cJSON *n = cJSON_GetObjectItemCaseSensitive(root, "len");
    const cJSON *c = cJSON_GetObjectItemCaseSensitive(root, "crc");
    b.w = cJSON_IsNumber(w) ? w->valueint : 0;
    b.h = cJSON_IsNumber(h) ? h->valueint : 0;
    b.len = cJSON_IsNumber(n) ? (uint32_t)n->valuedouble : 0;
    b.crc = cJSON_IsNumber(c) ? (uint32_t)c->valuedouble : 0;
    b.valid = b.len > 0;
    cJSON_Delete(root);
    const bool ok = b.valid;
    *out = std::move(b);
    return ok;
}

bool vibe_parse_cmd(const char *json, size_t len, VibeCmd *out)
{
    if (!json || !out) return false;
    cJSON *root = cJSON_ParseWithLength(json, len);
    if (!root || !cJSON_IsObject(root)) {
        cJSON_Delete(root);
        return false;
    }
    VibeCmd c;
    c.kind = json_str(root, "kind");
    const cJSON *p = cJSON_GetObjectItemCaseSensitive(root, "p");
    if (cJSON_IsNumber(p)) c.p = p->valueint;
    c.valid = !c.kind.empty();
    cJSON_Delete(root);
    const bool ok = c.valid;
    *out = std::move(c);
    return ok;
}

VibeStatus vibe_status_from_str(const char *s)
{
    if (!s) return VibeStatus::Idle;
    if (strcasecmp(s, "working") == 0)   return VibeStatus::Working;
    if (strcasecmp(s, "needs_you") == 0) return VibeStatus::NeedsYou;
    if (strcasecmp(s, "error") == 0)     return VibeStatus::Error;
    if (strcasecmp(s, "done") == 0)      return VibeStatus::Done;
    return VibeStatus::Idle;
}

const char *vibe_status_id(VibeStatus s)
{
    switch (s) {
    case VibeStatus::Working:  return "working";
    case VibeStatus::NeedsYou: return "needs_you";
    case VibeStatus::Error:    return "error";
    case VibeStatus::Done:     return "done";
    default:                   return "idle";
    }
}

const char *vibe_status_label(VibeStatus s)
{
    switch (s) {
    case VibeStatus::Working:  return "WORKING";
    case VibeStatus::NeedsYou: return "NEEDS YOU";
    case VibeStatus::Error:    return "ERROR";
    case VibeStatus::Done:     return "DONE";
    default:                   return "IDLE";
    }
}

const char *vibe_status_cn(VibeStatus s)
{
    switch (s) {
    case VibeStatus::Working:  return "工作中";
    case VibeStatus::NeedsYou: return "等待确认";
    case VibeStatus::Error:    return "出错";
    case VibeStatus::Done:     return "已完成";
    default:                   return "空闲";
    }
}

uint32_t vibe_status_color(VibeStatus s)
{
    switch (s) {
    case VibeStatus::Working:  return 0x3FB950; // 绿
    case VibeStatus::NeedsYou: return 0xF0883E; // 橙
    case VibeStatus::Error:    return 0xF85149; // 红
    case VibeStatus::Done:     return 0xA371F7; // 紫
    default:                   return 0x8B949E; // 灰
    }
}
