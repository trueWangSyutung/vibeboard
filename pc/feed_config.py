#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""资讯与天气的本地配置。

小屏上的「资讯」「时钟」两页看什么、看哪儿，全在这里定：RSS 源清单、
刷新频率、显示条数、保留时长，以及天气的城市与坐标。配置落在
%APPDATA%\\VibeBoard\\feeds.json，桌面端界面读写它，后台服务按它抓取。

不依赖任何第三方库；任何一项写坏了都退回默认值，不会让小屏黑掉。
"""

import json
import time
from pathlib import Path

VERSION = 2

# 源 / 分类；顺序即优先级，同一标题只留最先出现的那条
DEFAULT_SOURCES = [
    {"name": "IT之家", "url": "https://www.ithome.com/rss/", "cat": "科技", "on": True},
    {"name": "少数派", "url": "https://sspai.com/feed", "cat": "数字生活", "on": True},
    {"name": "开源中国", "url": "https://www.oschina.net/news/rss", "cat": "开源", "on": True},
    {"name": "Hackaday", "url": "https://hackaday.com/feed/", "cat": "硬件", "on": True},
]

# 城市预设（点一下就填好坐标，也可以手改经纬度）
CITY_PRESETS = [
    ("北京", 39.9042, 116.4074),
    ("上海", 31.2304, 121.4737),
    ("广州", 23.1291, 113.2644),
    ("深圳", 22.5431, 114.0579),
    ("杭州", 30.2741, 120.1551),
    ("成都", 30.5728, 104.0668),
    ("重庆", 29.5630, 106.5516),
    ("武汉", 30.5928, 114.3055),
    ("西安", 34.3416, 108.9398),
    ("南京", 32.0603, 118.7969),
    ("苏州", 31.2989, 120.5853),
    ("天津", 39.3434, 117.3616),
    ("长沙", 28.2282, 112.9388),
    ("青岛", 36.0671, 120.3826),
    ("厦门", 24.4798, 118.0894),
    ("郑州", 34.7466, 113.6254),
    ("合肥", 31.8206, 117.2272),
    ("大连", 38.9140, 121.6147),
    ("昆明", 24.8801, 102.8329),
    ("哈尔滨", 45.8038, 126.5349),
    ("中国香港", 22.3193, 114.1694),
    ("中国澳门", 22.1987, 113.5439),
    ("中国台北", 25.0330, 121.5654),
    ("东京", 35.6762, 139.6503),
    ("新加坡", 1.3521, 103.8198),
    ("纽约", 40.7128, -74.0060),
    ("旧金山", 37.7749, -122.4194),
    ("伦敦", 51.5074, -0.1278),
    ("柏林", 52.5200, 13.4050),
    ("悉尼", -33.8688, 151.2093),
]

CITY_NAMES = [c[0] for c in CITY_PRESETS]

NEWS_INTERVAL_CHOICES = (5, 10, 15, 30)     # 分钟
ALBUM_INTERVAL_CHOICES = (5, 15, 30, 60, 180)   # 分钟
WEATHER_INTERVAL_CHOICES = (15, 30, 60, 120)
COUNT_CHOICES = (6, 8, 10)                  # 小屏一页最多 10 行
KEEP_CHOICES = (24, 72, 168)                # 小时

MAX_SOURCES = 12


def defaults():
    return {
        "version": VERSION,
        "news": {
            "on": True,
            "interval": 10,
            "count": 10,
            "keep_hours": 72,
            "sources": [dict(s) for s in DEFAULT_SOURCES],
        },
        "weather": {
            "on": True,
            "interval": 15,
            "city": "北京",
            "lat": 39.9042,
            "lon": 116.4074,
        },
        "album": {
            "on": False,          # 默认关：时钟页保持纯色，不打扰
            "folder": "",
            "interval": 30,       # 分钟
            "order": "next",      # next 顺序 / shuffle 随机
            "last": "",
        },
    }


def path():
    try:
        import paths
        base = paths.data_dir()
    except Exception:
        base = Path.home() / ".vibeboard"
    return base / "feeds.json"


# ----------------------------------------------------------------- 清洗

def _int(value, fallback, lo, hi):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(lo, min(hi, n))


def _float(value, fallback, lo, hi):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return fallback
    return max(lo, min(hi, n))


def _clip(text, limit, fallback=""):
    s = str(text or "").strip()
    return s[:limit] if s else fallback


def normalize_source(row):
    if not isinstance(row, dict):
        return None
    url = _clip(row.get("url"), 300)
    if not url.lower().startswith(("http://", "https://")):
        return None
    name = _clip(row.get("name"), 10) or _host(url)
    return {
        "name": name,
        "url": url,
        "cat": _clip(row.get("cat"), 6, "资讯"),
        "on": bool(row.get("on", True)),
    }


def _host(url):
    try:
        return url.split("//", 1)[1].split("/", 1)[0].replace("www.", "")[:10]
    except Exception:
        return "资讯源"


def nearest_city(name):
    for city, lat, lon in CITY_PRESETS:
        if city == name:
            return city, lat, lon
    return None


def normalize(cfg):
    """把外部传进来的配置洗成可信结构。"""
    base = defaults()
    if not isinstance(cfg, dict):
        return base

    news = cfg.get("news") if isinstance(cfg.get("news"), dict) else {}
    weather = cfg.get("weather") if isinstance(cfg.get("weather"), dict) else {}

    base["news"]["on"] = bool(news.get("on", True))
    base["news"]["interval"] = _int(news.get("interval"), 10, 2, 180)
    base["news"]["count"] = _int(news.get("count"), 10, 4, 10)
    base["news"]["keep_hours"] = _int(news.get("keep_hours"), 72, 6, 720)

    rows = news.get("sources")
    if isinstance(rows, list):
        cleaned = []
        seen = set()
        for row in rows:
            item = normalize_source(row)
            if not item or item["url"] in seen:
                continue
            seen.add(item["url"])
            cleaned.append(item)
        base["news"]["sources"] = cleaned[:MAX_SOURCES]

    base["weather"]["on"] = bool(weather.get("on", True))
    base["weather"]["interval"] = _int(weather.get("interval"), 15, 5, 360)
    city = _clip(weather.get("city"), 12, "北京")
    hit = nearest_city(city)
    base["weather"]["city"] = city
    base["weather"]["lat"] = round(_float(weather.get("lat"),
                                          hit[1] if hit else 39.9042, -90, 90), 4)
    base["weather"]["lon"] = round(_float(weather.get("lon"),
                                          hit[2] if hit else 116.4074, -180, 180), 4)

    album = cfg.get("album") if isinstance(cfg.get("album"), dict) else {}
    base["album"]["on"] = bool(album.get("on", False))
    base["album"]["folder"] = _clip(album.get("folder"), 260, "")
    base["album"]["interval"] = _int(album.get("interval"), 30, 2, 1440)
    base["album"]["order"] = "shuffle" if str(album.get("order")) == "shuffle" else "next"
    base["album"]["last"] = _clip(album.get("last"), 260, "")
    return base


def load():
    try:
        raw = json.loads(path().read_text(encoding="utf-8"))
    except Exception:
        return defaults()
    return normalize(raw)


def save(cfg):
    cfg = normalize(cfg)
    cfg["updated"] = int(time.time())
    p = path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
    except Exception:
        pass
    return cfg


def reset():
    return save(defaults())


def summary(cfg=None):
    """给界面看的一句话。"""
    cfg = cfg or load()
    on = sum(1 for s in cfg["news"]["sources"] if s["on"])
    bits = []
    x = cfg["news"]
    y = cfg["weather"]
    bits.append(("资讯 %d 个源 · 每 %d 分钟" % (on, x["interval"])) if x["on"]
                else "资讯已关闭")
    bits.append(("天气 %s · 每 %d 分钟" % (y["city"], y["interval"])) if y["on"]
                else "天气已关闭")
    z = cfg["album"]
    if z.get("on"):
        bits.append("相册每 %d 分钟" % z["interval"])
    else:
        bits.append("相册已关闭")
    return " · ".join(bits)


if __name__ == "__main__":
    c = load()
    print(json.dumps(c, ensure_ascii=False, indent=2))
    print(summary(c), "→", path())
