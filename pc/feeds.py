#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""资讯与天气。

屏幕上的「新闻」「时钟」两页需要的外部数据都在这里取：RSS 标题列表、
正文摘要、以及本地天气。只用标准库（urllib + ElementTree），失败就静默
降级——网络不通时设备只是没有新闻，不影响状态推送。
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

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VibeBoard/1.4"

# 源 / 分类；顺序即优先级，同一标题只留最先出现的那条
FEEDS = [
    ("IT之家", "https://www.ithome.com/rss/", "科技"),
    ("少数派", "https://sspai.com/feed", "数字生活"),
    ("开源中国", "https://www.oschina.net/news/rss", "开源"),
    ("Hackaday", "https://hackaday.com/feed/", "硬件"),
]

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

NEWS_LIMIT = 10          # 快照里带的条数
DETAIL_BYTES = 2600      # 正文上限（UTF-8 字节），保证整行不超 4KB
MAX_AGE = 3 * 86400      # 超过三天的旧闻直接丢掉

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
    for parse in (parsedate_to_datetime,):
        if not raw:
            break
        try:
            return int(parse(raw).timestamp())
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


def _parse_rss(source, cat, raw):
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
        if now - ts > MAX_AGE:
            continue
        out.append({"source": source, "cat": cat, "title": _short(title, 90),
                    "link": link, "body": body, "ts": ts})
    return out


# ----------------------------------------------------------------- 主体

class Feeds:
    """新闻 + 天气。后台线程定时刷新，对外只读。"""

    def __init__(self, news_interval=600, weather_interval=900):
        self.news = []           # [{id,title,cat,source,ts,link,body}]
        self.weather = {}        # {temp,desc,city,wind,hum,at}
        self.error = ""
        self.news_ok = False
        self.weather_ok = False
        self.at = 0.0
        self._news_interval = news_interval
        self._weather_interval = weather_interval
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._next_id = 1
        self._place = self._load_place()

    # -- 配置 ----------------------------------------------------------
    def _load_place(self):
        place = dict(DEFAULT_CITY)
        try:
            import paths
            cfg = paths.data_dir() / "app.json"
        except Exception:
            cfg = Path.home() / ".vibeboard" / "app.json"
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            w = data.get("weather") or {}
            if w.get("city"):
                place["name"] = str(w["city"])[:12]
            if isinstance(w.get("lat"), (int, float)):
                place["lat"] = float(w["lat"])
            if isinstance(w.get("lon"), (int, float)):
                place["lon"] = float(w["lon"])
        except Exception:
            pass
        return place

    # -- 抓取 ----------------------------------------------------------
    def refresh_news(self):
        merged = []
        seen = set()
        errors = []
        for source, url, cat in FEEDS:
            try:
                raw = _fetch(url)
                rows = _parse_rss(source, cat, raw)
            except Exception as e:
                errors.append("%s: %s" % (source, e))
                continue
            for row in rows:
                key = row["title"][:24]
                if key in seen:
                    continue
                seen.add(key)
                merged.append(row)
        if not merged:
            with self._lock:
                self.error = "；".join(errors)[:200] or "没有可用资讯"
            return False
        merged.sort(key=lambda r: r["ts"], reverse=True)
        merged = merged[:24]

        with self._lock:
            by_title = {n["title"]: n["id"] for n in self.news}
            for row in merged:
                row["id"] = by_title.get(row["title"]) or self._next_id
                if row["id"] == self._next_id:
                    self._next_id += 1
            self.news = merged
            self.news_ok = True
            self.at = time.time()
            self.error = "" if not errors else "；".join(errors)[:200]
        return True

    def refresh_weather(self):
        place = self._place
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
            self.weather = {
                "temp": int(round(float(cur.get("temperature_2m") or 0))),
                "desc": WEATHER_TEXT.get(code, "未知"),
                "city": place["name"],
                "wind": wind,
                "hum": int(cur.get("relative_humidity_2m") or 0),
                "at": int(time.time()),
            }
            self.weather_ok = True
        return True

    # -- 对外 ----------------------------------------------------------
    def snapshot(self, limit=NEWS_LIMIT):
        with self._lock:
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
            return {
                "news": len(self.news), "news_ok": self.news_ok,
                "weather": dict(self.weather), "weather_ok": self.weather_ok,
                "at": int(self.at), "error": self.error,
                "city": self._place["name"],
            }

    # -- 线程 ----------------------------------------------------------
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="feeds", daemon=True)
        self._thread.start()

    def _loop(self):
        last_news = 0.0
        last_weather = 0.0
        while not self._stop.is_set():
            now = time.time()
            if now - last_news > self._news_interval:
                last_news = now
                try:
                    self.refresh_news()
                except Exception:
                    pass
            if now - last_weather > self._weather_interval:
                last_weather = now
                try:
                    self.refresh_weather()
                except Exception:
                    pass
            self._stop.wait(30)

    def stop(self):
        self._stop.set()


_default = None


def default():
    global _default
    if _default is None:
        _default = Feeds()
    return _default


if __name__ == "__main__":
    f = Feeds()
    print("weather:", f.refresh_weather(), f.weather_frame())
    print("news:", f.refresh_news(), len(f.news))
    for n in f.news[:6]:
        print("  %2d [%-6s] %s" % (n["id"], n["cat"], n["title"][:48]))
    if f.news:
        d = f.detail(f.news[0]["id"])
        print("detail bytes:", len(json.dumps(d, ensure_ascii=False).encode()))
        print(d["body"][:200])
