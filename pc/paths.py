#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行路径。

打包成 exe 之后，代码和素材在 PyInstaller 的临时目录里（只读、会变），
用户数据不能写在那儿，所以分成两套目录：

- res_dir()  只读资源：assets/ 、随包的文件
- app_dir()  exe 所在目录（方便用户找到主程序）
- data_dir() 可写数据：agents.json / app.json / logs / service.json
"""

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "VibeBoard"


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def res_dir():
    """随程序分发的只读资源所在目录。"""
    if is_frozen():
        base = getattr(sys, "_MEIPASS", None)
        if base:
            return Path(base)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def app_dir():
    """主程序所在目录（非打包时就是脚本目录）。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_dir():
    """用户数据目录，保证存在。"""
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if base:
        d = Path(base) / APP_NAME
    else:
        d = Path.home() / ("." + APP_NAME.lower())
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = Path.home() / ("." + APP_NAME.lower())
        d.mkdir(parents=True, exist_ok=True)
    return d


def log_dir():
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def assets_dir():
    """先找随包的，再找 exe 旁边的（方便用户替换设备图）。"""
    for d in (res_dir() / "assets", app_dir() / "assets"):
        if d.exists():
            return d
    return res_dir() / "assets"


def migrate(*names):
    """首次运行时，把旧的同目录配置文件搬到 data_dir。"""
    tgt_dir = data_dir()
    for name in names:
        dst = tgt_dir / name
        if dst.exists():
            continue
        for src in (app_dir() / name, res_dir() / name):
            try:
                if src.exists() and src.resolve() != dst.resolve():
                    shutil.copy2(src, dst)
                    break
            except OSError:
                continue
