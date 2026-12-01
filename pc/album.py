#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""相册：把照片裁成小屏尺寸、压成 RGB565，存一份副本在应用目录，再推给设备。

为什么先存副本：
- 设备端不解码、不缩放，收到 480×294 的 16 位像素就能直接贴到时钟页；
- 切换照片时不用每次都重新解码原图（一张手机照片可能 4000×3000），
  界面预览和设备推送都读副本，几百毫秒的卡顿就直接消失了；
- 副本放在应用目录里（%APPDATA%\\VibeBoard\\album），换目录、重装都不会丢。

配置存在 feeds.json 的 album 段里（桌面端界面读写，服务端按它轮播）。
"""

import hashlib
import json
import os
import random
import time
from pathlib import Path

import feed_config
import paths

W, H = 480, 294
EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff"}
MAX_KEEP = 64          # 副本最多留这么多张，超了从旧的开始删


def default():
    return dict(feed_config.defaults()["album"])


def scan(folder, limit=3000):
    """列出目录里的图片（不递归，按名称排序）。"""
    if not folder:
        return []
    root = Path(folder)
    if not root.is_dir():
        return []
    out = []
    try:
        for p in sorted(root.iterdir(), key=lambda x: x.name.lower()):
            if p.suffix.lower() in EXTS and p.is_file():
                out.append(p)
                if len(out) >= limit:
                    break
    except OSError:
        return []
    return out


# ------------------------------------------------------------------ 像素转换

def _rgb_to_565(im):
    """RGB → LVGL 的 RGB565。设备开了 LV_COLOR_16_SWAP，所以要高字节在前。"""
    raw = im.tobytes()
    out = bytearray((len(raw) // 3) * 2)
    j = 0
    for i in range(0, len(raw), 3):
        v = ((raw[i] & 0xF8) << 8) | ((raw[i + 1] & 0xFC) << 3) | (raw[i + 2] >> 3)
        out[j] = v >> 8
        out[j + 1] = v & 0xFF
        j += 2
    return bytes(out)


def crop_image(path, w=W, h=H):
    """等比缩放填满 + 居中裁切，返回 PIL 图（RGB）。"""
    from PIL import Image, ImageOps

    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    im = im.convert("RGB")

    iw, ih = im.size
    if iw <= 0 or ih <= 0:
        raise ValueError("图片尺寸异常")
    scale = max(w / float(iw), h / float(ih))
    nw = max(w, int(round(iw * scale)))
    nh = max(h, int(round(ih * scale)))
    if (nw, nh) != (iw, ih):
        im = im.resize((nw, nh), Image.LANCZOS)
    left = max(0, (nw - w) // 2)
    top = max(0, (nh - h) // 2)
    return im.crop((left, top, left + w, top + h))


def render(path, w=W, h=H):
    """等比缩放填满 + 居中裁切，返回 (w, h, rgb565_bytes)。"""
    im = crop_image(path, w, h)
    return w, h, _rgb_to_565(im)


def thumb(path, w, h):
    """等比填满的 RGB 缩略图（Pillow Image），给界面镜像用。"""
    from PIL import ImageOps, Image

    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    scale = max(w / float(max(1, im.width)), h / float(max(1, im.height)))
    nw, nh = max(w, int(im.width * scale)), max(h, int(im.height * scale))
    im = im.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - w) // 2, (nh - h) // 2
    return im.crop((left, top, left + w, top + h))


def preview_ppm(path, width=260):
    """给小界面预览用：P6 格式，Tk 能直接吃。"""
    from PIL import ImageOps, Image

    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    height = max(1, int(round(width * im.height / float(max(1, im.width)))))
    im = im.resize((width, height), Image.LANCZOS)
    return b"P6\n%d %d\n255\n" % (width, height) + im.tobytes()


# ------------------------------------------------------------------ 副本缓存

def cache_dir():
    d = paths.data_dir() / "album"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return d


def cache_key(path):
    """按「路径 + 修改时间 + 大小」算指纹，原图改了就会重新生成。"""
    p = Path(path)
    try:
        st = p.stat()
        tag = "%s|%d|%d" % (str(p.resolve()).lower(), int(st.st_mtime), st.st_size)
    except OSError:
        tag = str(p)
    return hashlib.sha1(tag.encode("utf-8")).hexdigest()[:16]


def ensure_copy(path):
    """把照片裁好压好，存成应用目录里的一份副本。

    返回 {key, name, w, h, size, raw, png, fresh}；fresh 表示这次是新生成的。
    """
    p = Path(path)
    key = cache_key(p)
    d = cache_dir()
    raw = d / (key + ".vb565")
    png = d / (key + ".png")
    meta_path = d / (key + ".json")

    meta = None
    if raw.is_file() and png.is_file() and meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
            if raw.stat().st_size != meta.get("w", 0) * meta.get("h", 0) * 2:
                meta = None
        except (OSError, ValueError):
            meta = None
    if meta:
        meta.update({"raw": str(raw), "png": str(png), "fresh": False,
                     "path": str(p)})
        return meta

    im = crop_image(p)
    data = _rgb_to_565(im)
    tmp = raw.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, raw)
    im.save(png, "PNG", optimize=True)

    meta = {"key": key, "name": p.name, "src": str(p), "w": W, "h": H,
            "size": len(data), "created": time.time()}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    _prune()
    meta.update({"raw": str(raw), "png": str(png), "fresh": True, "path": str(p)})
    return meta


def load_copy(key):
    """按 key 读回副本 (w, h, bytes)；没有就返回 None。"""
    d = cache_dir()
    raw = d / (key + ".vb565")
    meta_path = d / (key + ".json")
    if not raw.is_file() or not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text("utf-8"))
        return meta["w"], meta["h"], raw.read_bytes()
    except (OSError, ValueError, KeyError):
        return None


def copy_png(key):
    p = cache_dir() / (key + ".png")
    return p if p.is_file() else None


def cached_items():
    """所有副本，新的在前。"""
    d = cache_dir()
    out = []
    try:
        for f in d.glob("*.json"):
            try:
                m = json.loads(f.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            m["raw"] = str(d / (m.get("key", "") + ".vb565"))
            m["png"] = str(d / (m.get("key", "") + ".png"))
            out.append(m)
    except OSError:
        return []
    out.sort(key=lambda m: m.get("created") or 0, reverse=True)
    return out


def _prune(keep=MAX_KEEP):
    items = cached_items()
    for m in items[keep:]:
        for suffix in (".vb565", ".png", ".json"):
            try:
                os.remove(cache_dir() / (m.get("key", "") + suffix))
            except OSError:
                pass


def cache_info():
    items = cached_items()
    total = 0
    for m in items:
        try:
            total += os.path.getsize(m["raw"])
        except OSError:
            pass
    return {"dir": str(cache_dir()), "count": len(items),
            "bytes": total, "items": items}


# ------------------------------------------------------------------ 轮播

class Album:

    def __init__(self, cfg=None):
        self._cfg = feed_config.normalize(cfg or feed_config.load())["album"]
        self._cache = {}         # path -> (mtime, key, (w, h, bytes))
        self._last = ""          # 上次推过的文件名
        self._showing = {}       # 当前上屏的那份副本信息

    # -- 配置 ----------------------------------------------------------
    def config(self):
        return dict(self._cfg)

    def apply(self, cfg):
        """只改 album 段，news/weather 原样保留。"""
        full = feed_config.load()
        if isinstance(cfg, dict) and "album" in cfg:
            cfg = cfg["album"]
        if isinstance(cfg, dict):
            merged = dict(full)
            merged["album"] = dict(cfg, last=self._cfg.get("last", ""))
            full = feed_config.save(merged)
        self._cfg = dict(full["album"])
        return self.config()

    def folder(self):
        return self._cfg.get("folder") or ""

    def files(self):
        return scan(self.folder())

    # -- 选图 ----------------------------------------------------------
    def next_path(self, path=None):
        if path:
            p = Path(path)
            return p if p.is_file() else None
        items = self.files()
        if not items:
            return None
        order = self._cfg.get("order") or "next"
        last = self._cfg.get("last") or ""
        if order == "shuffle":
            pool = [p for p in items if p.name != last] or items
            return random.choice(pool)
        for i, p in enumerate(items):
            if p.name == last:
                return items[(i + 1) % len(items)]
        return items[0]

    # -- 取帧：优先用应用目录里的副本 ----------------------------------
    def frame(self, path):
        """返回 (w, h, bytes)；顺手生成/命中副本。"""
        key = str(path)
        try:
            mtime = os.path.getmtime(key)
        except OSError:
            mtime = 0
        hit = self._cache.get(key)
        if hit and hit[0] == mtime:
            self._showing = hit[1]
            return hit[2][0], hit[2][1], hit[2][2]

        try:
            meta = ensure_copy(path)
        except Exception:
            # 副本生成失败就退回到直接渲染
            w, h, data = render(path)
            self._showing = {"key": "", "name": Path(path).name, "w": w, "h": h,
                             "size": len(data), "png": ""}
            return w, h, data

        data = Path(meta["raw"]).read_bytes()
        info = {"key": meta["key"], "name": meta["name"], "w": meta["w"],
                "h": meta["h"], "size": meta["size"], "png": meta["png"],
                "fresh": meta.get("fresh")}
        if len(self._cache) > 4:
            self._cache.clear()
        self._cache[key] = (mtime, info, (info["w"], info["h"], data))
        self._showing = info
        return info["w"], info["h"], data

    def showing(self):
        return dict(self._showing)

    def mark(self, name):
        self._last = name
        cfg = feed_config.load()
        cfg["album"]["last"] = name
        feed_config.save(cfg)
        self._cfg["last"] = name

    def state(self):
        items = self.files()
        info = cache_info()
        return {
            "on": bool(self._cfg.get("on")),
            "folder": self.folder(),
            "count": len(items),
            "interval": self._cfg.get("interval"),
            "order": self._cfg.get("order"),
            "last": self._last or self._cfg.get("last") or "",
            "ok": bool(items) if self.folder() else False,
            "error": "" if self.folder() else "还没有选相册目录",
            "cache_dir": info["dir"],
            "cached": info["count"],
            "cache_bytes": info["bytes"],
            "photo": self._showing.get("name") or "",
            "photo_key": self._showing.get("key") or "",
            "photo_png": self._showing.get("png") or "",
        }


def _selftest():
    import sys
    cfg = feed_config.load()
    a = Album(cfg)
    print("folder", a.folder(), "count", len(a.files()))
    print("cache", cache_info()["dir"], cache_info()["count"], "份")
    if len(sys.argv) > 1:
        m = ensure_copy(sys.argv[1])
        print("copy", m["key"], m["w"], m["h"], m["size"], "bytes;", m["png"])


if __name__ == "__main__":
    _selftest()
