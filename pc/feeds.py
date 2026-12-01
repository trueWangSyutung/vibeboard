#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""资讯与天气。

屏幕上的「资讯」「时钟」两页需要的外部数据都在这里取：RSS 标题列表、
正文摘要、以及本地天气。源清单、刷新频率、城市坐标来自 feed_config
（%APPDATA%\\VibeBoard\\feeds.json），界面上改完立刻生效。

只用标准库（urllib + ElementTree），失败就静默降级——网络不通时设备
只是没有新闻，不影响状态推送。
"""

import html
import json
import re
import threading
import time
import urllib.error
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

import feed_config

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VibeBoard/1.4"

# 兼容旧代码：默认源的三元组列表
FEEDS = [(s["name"], s["url"], s["cat"]) for s in feed_config.DEFAULT_SOURCES]

WEATHER_TEXT = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴",
    45: "雾", 48: "雾凇",
    51: "小毛雨", 53: "毛毛雨", 55: "浓毛雨",
    56: "冻毛雨", 57: "冻毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "强阵雨", 82: "暴雨",
    85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷暴",
}

WIND_DIR = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]

NEWS_LIMIT = 10          # 快照里带的条数（设备一页 10 行）
KEEP_NEWS = 24           # 内存里留多少条，够详情页回查
DETAIL_BYTES = 2600      # 正文上限（UTF-8 字节），保证整行不超 4KB

DEFAULT_CITY = {"name": "北京", "lat": 39.9042, "lon": 116.4074}


# ----------------------------------------------------------------- 工具

def _fetch(url, timeout=12):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\u3000]+")


def _plain(text):
    """HTML 片段 → 纯文本段落。"""
    if not text:
        return ""
    s = html.unescape(text)
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</(p|div|li|h\d)>", "\n", s)
    s = _TAG_RE.sub("", s)
    s = html.unescape(s)
    lines = []
    for line in s.split("\n"):
        line = _WS_RE.sub(" ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _trim_bytes(text, limit=DETAIL_BYTES):
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    cut = data[:limit].decode("utf-8", "ignore")
    # 尽量停在句末，读起来不会突然断掉
    for mark in ("。", "！", "？", "\n", "；"):
        pos = cut.rfind(mark)
        if pos >= limit // 2:
            return cut[:pos + 1]
    return cut


def _text(node, *names):
    for name in names:
        found = node.find(name)
        if found is not None and found.text:
            return found.text.strip()
    return ""


def _when(node):
    raw = _text(node, "pubDate", "{http://purl.org/dc/elements/1.1/}date")
    if raw:
        try:
            return int(parsedate_to_datetime(raw).timestamp())
        except Exception:
            pass
    raw = raw or _text(node, "{http://www.w3.org/2005/Atom}updated",
                       "{http://www.w3.org/2005/Atom}published")
    if raw:
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S"):
            try:
                return int(time.mktime(time.strptime(raw[:19], fmt[:len(raw[:19])])))
            except Exception:
                continue
    return int(time.time())


def _short(text, limit):
    text = " ".join(text.split())
    return text[:limit]


def _parse_rss(source, cat, raw, max_age):
    import xml.etree.ElementTree as ET

    out = []
    root = ET.fromstring(raw)
    items = root.findall(".//item")
    if not items:   # atom
        items = root.findall(".//{http://www.w3.org/2005/Atom}entry")
    now = time.time()
    for it in items:
        title = _plain(_text(it, "title", "{http://www.w3.org/2005/Atom}title"))
        if not title:
            continue
        # atom 的 link 在属性里
        link = _text(it, "link")
        if not link:
            for a in it.findall("{http://www.w3.org/2005/Atom}link"):
                if a.get("rel", "alternate") == "alternate":
                    link = a.get("href", "")
                    break
        body = _plain(_text(it, "description", "summary",
                            "{http://www.w3.org/2005/Atom}summary",
                            "{http://purl.org/rss/1.0/modules/content/}encoded",
                            "{http://www.w3.org/2005/Atom}content"))
        ts = _when(it)
        if max_age and now - ts > max_age:
            continue
        out.append({"source": source, "cat": cat, "title": _short(title, 90),
                    "link": link, "body": body, "ts": ts})
    return out


# ----------------------------------------------------------------- 主体

class Feeds:
    """新闻 + 天气。后台线程定时刷新，对外只读。"""

    def __init__(self, cfg=None):
        self.cfg = feed_config.normalize(cfg) if cfg else feed_config.load()
        self.news = []           # [{id,title,cat,source,ts,link,body}]
        self.weather = {}        # {temp,desc,city,wind,hum,at}
        self.error = ""
        self.news_ok = False
        self.weather_ok = False
        self.at = 0.0
        self.weather_at = 0.0
        self.sources = {}        # {url: {name,ok,n,err,at}}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._next_id = 1
        self._place = self._place_of(self.cfg)

    # -- 配置 ----------------------------------------------------------
    @staticmethod
    def _place_of(cfg):
        w = cfg.get("weather") or {}
        return {"name": w.get("city") or DEFAULT_CITY["name"],
                "lat": float(w.get("lat", DEFAULT_CITY["lat"])),
                "lon": float(w.get("lon", DEFAULT_CITY["lon"]))}

    def config(self):
        with self._lock:
            return json.loads(json.dumps(self.cfg, ensure_ascii=False))

    def apply(self, cfg, persist=True):
        """界面保存后调用：洗一遍、落地、立刻按新配置抓一次。"""
        clean = feed_config.normalize(cfg)
        if persist:
            clean = feed_config.save(clean)
        with self._lock:
            self.cfg = clean
            self._place = self._place_of(clean)
        return clean

    def _sources(self):
        with self._lock:
            return [dict(s) for s in self.cfg["news"]["sources"] if s.get("on")]

    # -- 抓取 ----------------------------------------------------------
    def refresh_news(self):
        cfg = self.config()
        if not cfg["news"]["on"]:
            return False
        max_age = int(cfg["news"]["keep_hours"]) * 3600
        merged = []
        seen = set()
        errors = []
        stats = {}
        for src in cfg["news"]["sources"]:
            if not src.get("on"):
                continue
            name, url, cat = src["name"], src["url"], src["cat"]
            try:
                raw = _fetch(url)
                rows = _parse_rss(name, cat, raw, max_age)
                stats[url] = {"name": name, "ok": True, "n": len(rows),
                              "err": "", "at": int(time.time())}
            except Exception as e:
                stats[url] = {"name": name, "ok": False, "n": 0,
                              "err": str(e)[:90], "at": int(time.time())}
                errors.append("%s: %s" % (name, e))
                continue
            for row in rows:
                key = row["title"][:24]
                if key in seen:
                    continue
                seen.add(key)
                merged.append(row)
        if not merged:
            with self._lock:
                self.sources.update(stats)
                self.error = "；".join(errors)[:200] or "没有可用资讯"
            return False
        merged.sort(key=lambda r: r["ts"], reverse=True)
        merged = merged[:KEEP_NEWS]

        with self._lock:
            by_title = {n["title"]: n["id"] for n in self.news}
            for row in merged:
                row["id"] = by_title.get(row["title"]) or self._next_id
                if row["id"] == self._next_id:
                    self._next_id += 1
            self.news = merged
            self.news_ok = True
            self.at = time.time()
            self.sources.update(stats)
            self.error = "" if not errors else "；".join(errors)[:200]
        return True

    def refresh_weather(self):
        cfg = self.config()
        if not cfg["weather"]["on"]:
            return False
        place = self._place_of(cfg)
        url = ("https://api.open-meteo.com/v1/forecast?latitude=%.4f&longitude=%.4f"
               "&current=temperature_2m,relative_humidity_2m,weather_code,"
               "wind_speed_10m,wind_direction_10m&timezone=Asia%%2FShanghai"
               % (place["lat"], place["lon"]))
        try:
            data = json.loads(_fetch(url).decode("utf-8"))
            cur = data["current"]
        except Exception as e:
            with self._lock:
                self.error = str(e)[:200]
            return False

        code = int(cur.get("weather_code") or 0)
        deg = float(cur.get("wind_direction_10m") or 0)
        speed = float(cur.get("wind_speed_10m") or 0)
        level = max(1, min(12, int(round(speed / 5.0)))) if speed > 0.5 else 0
        wind = "%s风" % WIND_DIR[int((deg % 360) / 45 + 0.5) % 8]
        if level:
            wind += " %d 级" % level
        with self._lock:
            self._place = place
            self.weather = {
                "temp": int(round(float(cur.get("temperature_2m") or 0))),
                "desc": WEATHER_TEXT.get(code, "未知"),
                "city": place["name"],
                "wind": wind,
                "hum": int(cur.get("relative_humidity_2m") or 0),
                "at": int(time.time()),
            }
            self.weather_ok = True
            self.weather_at = time.time()
        return True

    # -- 对外 ----------------------------------------------------------
    def snapshot(self, limit=None):
        with self._lock:
            if limit is None:
                limit = min(NEWS_LIMIT, int(self.cfg["news"].get("count") or NEWS_LIMIT))
            items = [{"id": n["id"], "title": _short(n["title"], 44),
                      "cat": n["cat"], "source": n["source"][:10], "ts": n["ts"]}
                     for n in self.news[:limit]]
            return {"count": len(self.news), "items": items,
                    "at": int(self.at), "ok": self.news_ok}

    def weather_frame(self):
        with self._lock:
            return dict(self.weather)

    def detail(self, news_id, limit=DETAIL_BYTES):
        with self._lock:
            row = next((n for n in self.news if n["id"] == news_id), None)
            if not row:
                return None
            body = row["body"] or row["title"]
            return {
                "v": 2, "kind": "news.detail", "id": row["id"],
                "title": _short(row["title"], 90),
                "cat": row["cat"], "source": row["source"][:10],
                "ts": row["ts"], "link": row["link"][:120],
                "body": _trim_bytes(body, limit),
            }

    def find(self, news_id):
        with self._lock:
            return next((n for n in self.news if n["id"] == news_id), None)

    def state(self):
        with self._lock:
            cfg = json.loads(json.dumps(self.cfg, ensure_ascii=False))
            items = [{"id": n["id"], "title": _short(n["title"], 60),
                      "cat": n["cat"], "source": n["source"][:10], "ts": n["ts"]}
                     for n in self.news[:12]]
            return {
                "news": len(self.news), "news_ok": self.news_ok,
                "weather": dict(self.weather), "weather_ok": self.weather_ok,
                "at": int(self.at), "weather_at": int(self.weather_at),
                "error": self.error, "city": self._place["name"],
                "items": items, "sources": {k: dict(v) for k, v in self.sources.items()},
                "cfg": cfg,
                "next_news": max(0, cfg["news"]["interval"] * 60 - (time.time() - self.at)),
            }

    # -- 线程 ----------------------------------------------------------
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="feeds", daemon=True)
        self._thread.start()

    def _intervals(self):
        cfg = self.cfg
        return (max(60, int(cfg["news"]["interval"]) * 60),
                max(120, int(cfg["weather"]["interval"]) * 60))

    def _loop(self):
        last_news = 0.0
        last_weather = 0.0
        while not self._stop.is_set():
            now = time.time()
            news_gap, weather_gap = self._intervals()
            if now - last_news > news_gap:
                last_news = now
                try:
                    self.refresh_news()
                except Exception:
                    pass
            if now - last_weather > weather_gap:
                last_weather = now
                try:
                    self.refresh_weather()
                except Exception:
                    pass
            self._stop.wait(30)

    def stop(self):
        self._stop.set()


def test_source(url, limit=3):
    """界面上「测试」用：能不能取到、取到几条。"""
    url = str(url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return {"ok": False, "error": "地址要以 http:// 或 https:// 开头"}
    try:
        rows = _parse_rss("test", "资讯", _fetch(url, timeout=10), 0)
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}
    if not rows:
        return {"ok": False, "error": "没有解析到条目，确认是 RSS / Atom 地址"}
    return {"ok": True, "n": len(rows),
            "titles": [r["title"][:40] for r in rows[:limit]]}


_default = None


def default():
    global _default
    if _default is None:
        _default = Feeds()
    return _default


if __name__ == "__main__":
    f = Feeds()
    print("cfg:", feed_config.summary(f.cfg))
    print("weather:", f.refresh_weather(), f.weather_frame())
    print("news:", f.refresh_news(), len(f.news))
    for n in f.news[:6]:
        print("  %2d [%-6s] %s" % (n["id"], n["cat"], n["title"][:48]))
    if f.news:
        d = f.detail(f.news[0]["id"])
        print("detail bytes:", len(json.dumps(d, ensure_ascii=False).encode()))
        print(d["body"][:200])
