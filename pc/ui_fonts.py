#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按平台挑字体、图标字形和 DPI 基准。

Windows 用雅黑 + Segoe Fluent 图标；macOS 用苹方 + SF；Linux 用思源/Noto。
侧栏图标在 Windows 上是 Segoe 的私有区码位，别的系统没有这些字形，
换成一套通用几何字符，免得显示成方框。
"""

import sys

WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")

# Tk 的 scaling 是「每点多少像素」，这里给各平台一个相当于 100% 的基准值
DP_BASE = 2.0 if MAC else 1.3333

_FAMILY = {
    "win32": ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei"),
    "darwin": ("PingFang SC", "Hiragino Sans GB", "Heiti SC", "Helvetica Neue"),
    "linux": ("Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei",
              "Noto Sans SC", "DejaVu Sans"),
}

_DISPLAY = {
    "win32": ("Segoe UI Variable Display", "Segoe UI", "Microsoft YaHei UI"),
    "darwin": ("SF Pro Display", "Helvetica Neue", "PingFang SC"),
    "linux": ("Noto Sans CJK SC", "DejaVu Sans", "Liberation Sans"),
}

_ICON = {
    "win32": ("Segoe Fluent Icons", "Segoe MDL2 Assets", "Segoe UI Symbol"),
    "darwin": ("Apple Symbols", "Menlo", "Helvetica"),
    "linux": ("DejaVu Sans", "Noto Sans Symbols2", "Liberation Sans"),
}


def key():
    if WIN:
        return "win32"
    if MAC:
        return "darwin"
    return "linux"


def _families(root):
    """Tk 里真实可用的字体族（拿不到就返回空集合）。"""
    try:
        import tkinter.font as tkfont
        if root is None:
            return set()
        return {f.lower() for f in tkfont.families(root)}
    except Exception:
        return set()


def _pick(cands, root):
    have = _families(root)
    if not have:
        return cands[0]
    for name in cands:
        if name.lower() in have:
            return name
    return cands[-1]


def family(root=None):
    return _pick(_FAMILY[key()], root)


def display(root=None):
    return _pick(_DISPLAY[key()], root)


def icon_font(root=None):
    return _pick(_ICON[key()], root)


# Windows 私有区码位 -> 各平台都画得出来的几何字符
_GLYPH = {
    "\uE80F": "\u25A6",   # 概览  ▦
    "\uE716": "\u25C8",   # 智能体 ◈
    "\uE7F4": "\u25A3",   # 设备  ▣
    "\uE7C3": "\u2630",   # 资讯  ☰
    "\uE91B": "\u25A7",   # 相册  ▧
    "\uE713": "\u2699",   # 设置  ⚙
}


def glyph(cp):
    """Windows 原样返回码位，其它平台换成通用字符。"""
    if WIN:
        return cp
    return _GLYPH.get(cp, "\u2022")
