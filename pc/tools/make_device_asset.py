#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把设备照片处理成界面用的透明 PNG，并定位屏幕区域。

用法（需要 Pillow）：
    python tools/make_device_asset.py <输入图> [输出目录]

输出：
    assets/device.png    去白底、裁切到设备的透明 PNG
    assets/device.json   屏幕区域（相对 PNG 的像素坐标）
    assets/_debug.png    带红框的调试图
"""

import json
import sys
from pathlib import Path

from PIL import Image

THRESH = 244          # 视为“白底”的通道阈值
SCREEN_MIN = 34       # 屏幕内容的亮度/饱和度门槛（用于找屏幕边界）


def main():
    src = Path(sys.argv[1])
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / "assets"
    out_dir.mkdir(parents=True, exist_ok=True)

    im = Image.open(src).convert("RGB")
    w, h = im.size
    px = im.load()

    # ---- 1. 找设备外框（非白区域） ----
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if min(r, g, b) < THRESH:
                if x < min_x: min_x = x
                if y < min_y: min_y = y
                if x > max_x: max_x = x
                if y > max_y: max_y = y

    pad = 4
    min_x = max(0, min_x - pad)
    min_y = max(0, min_y - pad)
    max_x = min(w - 1, max_x + pad)
    max_y = min(h - 1, max_y + pad)
    print(f"设备外框: {min_x},{min_y} - {max_x},{max_y}  ({max_x-min_x+1}x{max_y-min_y+1})")

    # ---- 2. 从纯黑边框向内扫，四处边界取中位数 ----
    def lum(x, y):
        r, g, b = px[x, y]
        return max(r, g, b)

    def edge(fixed, axis, step, start, stop, need=4, th=14):
        """从边框侧向内走，连续 need 个非黑像素处就是屏幕边缘。"""
        run = 0
        i = start
        while i != stop:
            v = lum(i, fixed) if axis == "x" else lum(fixed, i)
            if v > th:
                run += 1
                if run >= need:
                    return i - 3 * step
            else:
                run = 0
            i += step
        return None

    def median(vals):
        vals = sorted(v for v in vals if v is not None)
        return vals[len(vals) // 2]

    hspan = max_y - min_y
    vspan = max_x - min_x
    ys = [min_y + int(hspan * f) for f in (0.28, 0.36, 0.44, 0.52, 0.6, 0.68, 0.76)]
    xs = [min_x + int(vspan * f) for f in (0.25, 0.34, 0.43, 0.52, 0.61, 0.7, 0.79)]

    sx0 = median([edge(y, "x", 1, min_x + 3, min_x + vspan // 2) for y in ys])
    sx1 = median([edge(y, "x", -1, max_x - 3, min_x + vspan // 2) for y in ys])
    sy0 = median([edge(x, "y", 1, min_y + 3, min_y + hspan // 2) for x in xs])
    sy1 = median([edge(x, "y", -1, max_y - 3, min_y + hspan // 2) for x in xs])
    print(f"四边: L{sx0} R{sx1} T{sy0} B{sy1}")
    print(f"屏幕区域: {sx0},{sy0} - {sx1},{sy1}  ({sx1-sx0+1}x{sy1-sy0+1})  "
          f"比例 {(sx1-sx0+1)/(sy1-sy0+1):.3f}")

    # ---- 3. 裁切 + 白底转透明 ----
    crop = im.crop((min_x, min_y, max_x + 1, max_y + 1))
    cw, ch = crop.size
    rgba = Image.new("RGBA", (cw, ch))
    cp, np_ = crop.load(), rgba.load()
    for y in range(ch):
        for x in range(cw):
            r, g, b = cp[x, y]
            m = min(r, g, b)
            if m >= 250:
                a = 0
            elif m <= 240:
                a = 255
            else:
                a = int(255 * (250 - m) / 10)
            np_[x, y] = (r, g, b, a)

    rgba.save(out_dir / "device.png")

    rect = {"x": sx0 - min_x, "y": sy0 - min_y,
            "w": sx1 - sx0 + 1, "h": sy1 - sy0 + 1}
    (out_dir / "device.json").write_text(
        json.dumps({"image": "device.png", "size": [cw, ch], "screen": rect,
                    "aspect": 480 / 320}, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 4. 调试图 ----
    dbg = rgba.copy()
    from PIL import ImageDraw
    d = ImageDraw.Draw(dbg)
    d.rectangle([rect["x"], rect["y"], rect["x"] + rect["w"], rect["y"] + rect["h"]],
                outline=(255, 0, 0), width=2)
    dbg.save(out_dir / "_debug.png")
    print("已输出:", out_dir)


if __name__ == "__main__":
    main()
