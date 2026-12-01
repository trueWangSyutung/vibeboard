#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VibeBoard 桌面端。

- 自动读取本机 AI Agent 的真实会话数据（无需 hook）
- 实时把状态同步到桌上那块小屏
- Fluent 风格界面，支持浅色 / 深色 / 跟随系统

数据与串口都交给后台服务（vibe_service.py），关掉这个窗口小屏仍在刷新。
启动：双击 VibeBoard.exe，或 python vibe_launcher.py
"""

import json
import logging
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox

import paths

HERE = paths.app_dir()
ASSETS = paths.assets_dir()
CFG_FILE = paths.data_dir() / "app.json"

sys.path.insert(0, str(paths.app_dir()))
sys.path.insert(0, str(paths.res_dir()))

import agent_hub                                        # noqa: E402
import feed_config                                      # noqa: E402
import notify_center                                    # noqa: E402
import service_client                                   # noqa: E402
import ui_fonts                                         # noqa: E402
import ui_kit                                           # noqa: E402
import vibe_core                                        # noqa: E402
from ui_kit import (Badge, Card, Divider, FButton, Field, IconButton,  # noqa: E402
                    ScrollArea, Segmented, Select, Switch, Theme, dp,
                    ellipsize_text, font, rounded_rect, text_width)

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except Exception:
    HAS_PIL = False

APP_NAME = "VibeBoard"
APP_VER = "1.6.0"

log = logging.getLogger("vibe.gui")

FONT = ui_fonts.family()
FONT_DISPLAY = ui_fonts.display()


def _apply_fonts(root):
    """Tk 起来之后再定一次字体。

    模块导入时还没有 root，只能按平台猜；有 root 才能问系统到底装了什么。
    """
    global FONT, FONT_DISPLAY, ICONS
    FONT = ui_fonts.family(root)
    FONT_DISPLAY = ui_fonts.display(root)
    ICONS = ui_fonts.icon_font(root)
    ui_kit.FONT_FAMILY = FONT
    ui_kit.FONT_LATIN = FONT_DISPLAY

STATUS_TEXT = vibe_core.STATUS_TEXT


# ---------------------------------------------------------------- 小工具

def load_json(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(p, data):
    try:
        Path(p).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def system_dark():
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
                return int(v) == 0
        except Exception:
            return False
    if sys.platform == "darwin":
        try:
            import subprocess
            out = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                                 capture_output=True, text=True, timeout=2)
            return out.returncode == 0 and "dark" in out.stdout.lower()
        except Exception:
            return False
    # Linux：GNOME 的 color-scheme / 旧的 gtk-theme 都试一下
    try:
        import subprocess
        for args in (["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                     ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"]):
            out = subprocess.run(args, capture_output=True, text=True, timeout=2)
            if out.returncode == 0 and "dark" in out.stdout.lower():
                return True
    except Exception:
        pass
    return False


def set_titlebar_dark(win, dark):
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
    except Exception:
        pass


def ellipsize(text, fnt, width):
    if width <= 8:
        return ""
    f = tkfont.Font(font=fnt)
    if f.measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi) // 2
        if f.measure(text[:mid] + "…") <= width:
            lo = mid + 1
        else:
            hi = mid
    return text[: max(0, lo - 1)] + "…"


def ago(ts):
    if not ts:
        return "—"
    d = time.time() - ts
    if d < 60:
        return "刚刚"
    if d < 3600:
        return f"{int(d // 60)} 分钟前"
    if d < 86400:
        return f"{int(d // 3600)} 小时前"
    return time.strftime("%m-%d", time.localtime(ts))


def icon_font():
    # Windows 有 Segoe 图标字体才用 Fluent 图标；其它平台走通用符号
    if sys.platform == "win32" and os.path.exists(
            os.path.join(os.environ.get("WINDIR", r"C:\\Windows"), "Fonts", "SegoeIcons.ttf")):
        return "Segoe Fluent Icons"
    return ui_fonts.icon_font()


# ---------------------------------------------------------------- 屏幕预览

SCREEN_BG = "#0B0F16"
SCREEN_INK = "#E8EEF6"
SCREEN_DIM = "#8C97A6"
SCREEN_LINE = "#1C2532"


SCREEN_TABS = ("看板", "时钟", "通知", "新闻", "设置")


def draw_screen(cv, x, y, w, h, agents, connected, pulse=0.0, tag="scr",
                page=0, weather=None, news=None, notifs=None, photo_img=None):
    """按设备真实页面画镜像：顶栏 + 五个 Tab + 当前页内容。"""
    cv.create_rectangle(x, y, x + w, y + h, fill=SCREEN_BG, outline="", tags=tag)

    pad = max(5, w * 0.032)
    f_top = max(6, int(h * 0.046))
    f_name = max(7, int(h * 0.058))
    f_sub = max(6, int(h * 0.044))
    top_h = max(10, h * 0.082)

    # 顶栏 + Tab
    cv.create_rectangle(x, y, x + w, y + top_h, fill="#0E141E", outline="", tags=tag)
    cv.create_text(x + pad, y + top_h * 0.5, anchor="w", text="VibeBoard",
                   fill=SCREEN_INK, font=(FONT, f_top, "bold"), tags=tag)
    tab_x0 = x + w * 0.33
    tab_w = (x + w - pad - tab_x0) / len(SCREEN_TABS)
    for i, name in enumerate(SCREEN_TABS):
        tx = tab_x0 + i * tab_w + tab_w / 2
        on = (i == page)
        cv.create_text(tx, y + top_h * 0.46, text=name,
                       fill=SCREEN_INK if on else "#5B6675",
                       font=(FONT, f_sub, "bold" if on else "normal"), tags=tag)
        if on:
            cv.create_rectangle(tx - tab_w * 0.26, y + top_h - max(1, h * 0.008),
                                tx + tab_w * 0.26, y + top_h,
                                fill="#58A6FF", outline="", tags=tag)

    body_y = y + top_h
    body_h = h - top_h

    if page == 1:
        if photo_img is not None:
            cv.create_image(x, body_y, anchor="nw", image=photo_img, tags=tag)
            cv.create_rectangle(x, body_y, x + w, body_y + body_h,
                                fill="#000000", outline="", stipple="gray50", tags=tag)
        _draw_clock_body(cv, x, body_y, w, body_h, weather, tag, pad, f_name, f_sub)
    elif page == 2:
        _draw_notif_body(cv, x, body_y, w, body_h, notifs, tag, pad, f_name, f_sub)
    elif page == 3:
        _draw_news_body(cv, x, body_y, w, body_h, news, tag, pad, f_name, f_sub)
    elif page == 4:
        _draw_settings_body(cv, x, body_y, w, body_h, tag, pad, f_name, f_sub)
    else:
        _draw_board_body(cv, x, body_y, w, body_h, agents, connected, tag, pad,
                         f_name, f_sub)


def _draw_board_body(cv, x, y, w, h, agents, connected, tag, pad, f_name, f_sub):
    foot_h = h * 0.13
    needs = [a for a in agents if a["status"] == "needs_you"]
    body_y, body_h = y, h - foot_h

    if needs:
        bar = min(h * 0.2, h * 0.24)
        cv.create_rectangle(x, body_y, x + w, body_y + bar, fill="#F0A020",
                            outline="", tags=tag)
        cv.create_text(x + pad, body_y + bar * 0.54, anchor="w",
                       text="!  %d 个任务在等你" % len(needs), fill="#1A1206",
                       font=(FONT, f_sub, "bold"), tags=tag)
        body_y += bar
        body_h -= bar

    rows = agents[:3]
    if not rows:
        cv.create_text(x + w / 2, y + h * 0.38, text="暂无会话",
                       fill=SCREEN_DIM, font=(FONT, f_name), tags=tag)
        cv.create_text(x + w / 2, y + h * 0.56, text="开始对话后会亮起来",
                       fill="#5B6675", font=(FONT, f_sub), tags=tag)
    else:
        rh = min(body_h / max(1, len(rows)), h * 0.26)
        for i, a in enumerate(rows):
            ry = body_y + i * rh
            col = {"working": "#4ADE80", "needs_you": "#F0A020",
                   "error": "#F87171", "done": "#8FA6FF",
                   "idle": "#6B7684"}.get(a["status"], "#6B7684")
            cv.create_rectangle(x + pad, ry + rh * 0.2, x + pad + max(2, w * 0.009),
                                ry + rh * 0.8, fill=col, outline="", tags=tag)
            nx = x + pad + max(6, w * 0.026)
            cv.create_text(nx, ry + rh * 0.34, anchor="w", text=a["name"],
                           fill=SCREEN_INK, font=(FONT, f_name, "bold"), tags=tag)
            cv.create_text(x + w - pad, ry + rh * 0.34, anchor="e",
                           text=STATUS_TEXT.get(a["status"], ""), fill=col,
                           font=(FONT, f_sub, "bold"), tags=tag)
            if rh > h * 0.17:
                cv.create_text(nx, ry + rh * 0.68, anchor="w",
                               text=ellipsize(a["action"] or a["project"],
                                              (FONT, f_sub), w - pad * 2 - 18),
                               fill=SCREEN_DIM, font=(FONT, f_sub), tags=tag)

    cv.create_line(x, y + h - foot_h, x + w, y + h - foot_h,
                   fill=SCREEN_LINE, tags=tag)
    cv.create_text(x + pad, y + h - foot_h * 0.5, anchor="w",
                   text="已同步" if connected else "未连接",
                   fill="#4ADE80" if connected else "#6B7684",
                   font=(FONT, f_sub), tags=tag)
    cv.create_text(x + w - pad, y + h - foot_h * 0.5, anchor="e",
                   text="%d 个会话" % len(agents), fill="#5B6675",
                   font=(FONT, f_sub), tags=tag)


def _draw_clock_body(cv, x, y, w, h, weather, tag, pad, f_name, f_sub):
    wx = weather or {}
    now = time.localtime()
    week = "日一二三四五六"[now.tm_wday]
    cv.create_text(x + pad, y + h * 0.06, anchor="w",
                   text="%d月%d日  星期%s" % (now.tm_mon, now.tm_mday, week),
                   fill=SCREEN_INK, font=(FONT, f_sub), tags=tag)

    big = max(12, int(h * 0.36))
    cv.create_text(x + pad, y + h * 0.14, anchor="nw",
                   text=time.strftime("%H:%M"), fill="#F0F6FC",
                   font=(FONT, big, "bold"), tags=tag)
    cv.create_text(x + w - pad, y + h * 0.34, anchor="e",
                   text=time.strftime("%S"), fill="#8C97A6",
                   font=(FONT, max(7, int(h * 0.11))), tags=tag)

    line_y = y + h * 0.7
    cv.create_line(x + pad, line_y, x + w - pad, line_y, fill=SCREEN_LINE, tags=tag)
    if wx:
        cv.create_text(x + pad, line_y + h * 0.13, anchor="w",
                       text="%s %s°C" % (wx.get("desc") or "", wx.get("temp", "--")),
                       fill=SCREEN_INK, font=(FONT, f_name, "bold"), tags=tag)
        sub = " ".join(x for x in (wx.get("city"), wx.get("wind")) if x)
        cv.create_text(x + pad, line_y + h * 0.26, anchor="w",
                       text=ellipsize(sub, (FONT, f_sub), w - pad * 2),
                       fill=SCREEN_DIM, font=(FONT, f_sub), tags=tag)
    else:
        cv.create_text(x + pad, line_y + h * 0.13, anchor="w",
                       text="等待天气", fill=SCREEN_DIM, font=(FONT, f_sub), tags=tag)


def _draw_notif_body(cv, x, y, w, h, notifs, tag, pad, f_name, f_sub):
    n = notifs or {}
    items = list(n.get("items") or [])[:3]
    cv.create_text(x + pad, y + h * 0.08, anchor="w", text="通知中心",
                   fill=SCREEN_INK, font=(FONT, f_name, "bold"), tags=tag)
    cv.create_text(x + w - pad, y + h * 0.08, anchor="e",
                   text="%d 条" % int(n.get("count") or 0), fill="#58A6FF",
                   font=(FONT, f_sub), tags=tag)
    if not items:
        cv.create_text(x + w / 2, y + h * 0.55, text="暂无通知",
                       fill="#5B6675", font=(FONT, f_sub), tags=tag)
        return
    for i, it in enumerate(items):
        ry = y + h * (0.2 + i * 0.26)
        cv.create_text(x + pad, ry, anchor="w",
                       text=ellipsize(it.get("app") or "", (FONT, f_sub), w * 0.3),
                       fill="#58A6FF", font=(FONT, f_sub, "bold"), tags=tag)
        cv.create_text(x + pad, ry + h * 0.11, anchor="w",
                       text=ellipsize(it.get("title") or it.get("body") or "",
                                      (FONT, f_sub), w - pad * 2),
                       fill=SCREEN_INK, font=(FONT, f_sub), tags=tag)


def _draw_news_body(cv, x, y, w, h, news, tag, pad, f_name, f_sub):
    n = news or {}
    items = list(n.get("items") or [])[:4]
    cv.create_text(x + pad, y + h * 0.06, anchor="w", text="资讯",
                   fill=SCREEN_INK, font=(FONT, f_name, "bold"), tags=tag)
    cv.create_text(x + w - pad, y + h * 0.06, anchor="e",
                   text="%d 条" % int(n.get("count") or 0), fill="#58A6FF",
                   font=(FONT, f_sub), tags=tag)
    if not items:
        cv.create_text(x + w / 2, y + h * 0.55, text="还没有资讯",
                       fill="#5B6675", font=(FONT, f_sub), tags=tag)
        return
    for i, it in enumerate(items):
        ry = y + h * (0.17 + i * 0.2)
        cv.create_text(x + pad, ry, anchor="w", text=it.get("cat") or "资讯",
                       fill="#58A6FF", font=(FONT, f_sub), tags=tag)
        cv.create_text(x + pad + w * 0.14, ry, anchor="w",
                       text=ellipsize(it.get("title") or "", (FONT, f_sub),
                                      w - pad * 2 - w * 0.14),
                       fill=SCREEN_INK, font=(FONT, f_sub), tags=tag)


def _draw_settings_body(cv, x, y, w, h, tag, pad, f_name, f_sub):
    cv.create_text(x + pad, y + h * 0.08, anchor="w", text="设置",
                   fill=SCREEN_INK, font=(FONT, f_name, "bold"), tags=tag)
    rows = ("屏幕亮度", "新通知高亮", "Micro SD 卡", "USB 串口", "固件版本")
    for i, name in enumerate(rows):
        ry = y + h * (0.24 + i * 0.14)
        cv.create_text(x + pad, ry, anchor="w", text=name,
                       fill=SCREEN_INK, font=(FONT, f_sub), tags=tag)
        val = ("70%" if i == 0 else "开" if i == 1 else "已挂载" if i == 2
               else "在线" if i == 3 else APP_VER)
        cv.create_text(x + w - pad, ry, anchor="e", text=val,
                       fill="#8C97A6", font=(FONT, f_sub), tags=tag)


class DeviceView(tk.Canvas):
    """设备实拍图 + 屏幕内的实时画面。"""

    def __init__(self, parent, theme, min_width=320):
        super().__init__(parent, bg=theme.card, highlightthickness=0, bd=0,
                         height=dp(210))
        self.theme = theme
        self.min_width = dp(min_width)
        self.agents = []
        self.connected = False
        self.pulse = 0.0
        self.page = 0
        self.weather = {}
        self.news = {}
        self.notifs = {}
        self.dev_photo = None       # (文件夹, 文件名)：镜像时钟页时贴上去
        self._mirror_photo = None
        self._photo = None
        self._cache = {}
        self._pil = None
        self._meta = load_json(ASSETS / "device.json", {})
        if HAS_PIL and (ASSETS / "device.png").exists():
            try:
                self._pil = Image.open(ASSETS / "device.png").convert("RGBA")
            except Exception:
                self._pil = None
        self.bind("<Configure>", lambda e: self.render())

    def set_bg(self, color):
        self.configure(bg=color)
        self.render()

    def update_data(self, agents, connected, pulse=0.0, page=0,
                    weather=None, news=None, notifs=None, photo=None):
        self.agents = agents
        self.connected = connected
        self.pulse = pulse
        self.page = int(page or 0)
        self.weather = weather or {}
        self.news = news or {}
        self.notifs = notifs or {}
        self.dev_photo = photo
        self.render()

    def _photo_img(self, w, h):
        """时钟页的镜像图：读应用目录里的副本，换图才重算。"""
        if not self.dev_photo or not HAS_PIL:
            return None
        folder, name = self.dev_photo[0], self.dev_photo[1]
        png = self.dev_photo[2] if len(self.dev_photo) > 2 else ""
        key = (png or name, w, h)
        if getattr(self, "_photo_key", None) == key:
            return self._mirror_photo
        try:
            import album as album_mod
            src = Path(png) if (png and os.path.isfile(png)) else Path(folder) / name
            im = album_mod.thumb(src, max(1, w), max(1, h))
            self._mirror_photo = ImageTk.PhotoImage(im)
            self._photo_key = key
            return self._mirror_photo
        except Exception:
            return None

    def _img_for(self, w, h):
        key = (w, h)
        if key in self._cache:
            return self._cache[key]
        if self._pil is None:
            return None
        img = self._pil.resize((max(1, w), max(1, h)), Image.LANCZOS)
        ph = ImageTk.PhotoImage(img)
        if len(self._cache) > 6:
            self._cache.clear()
        self._cache[key] = ph
        return ph

    def render(self):
        w = self.winfo_width()
        if w <= 1:
            return
        self.delete("all")
        margin = dp(12)
        meta = self._meta or {}
        iw, ih = (meta.get("size") or [1242, 821])
        tw = max(dp(160), w - margin * 2)
        th = int(tw * ih / iw)

        # 画布比图片高时垂直居中（设备页会撑满卡片）
        h = self.winfo_height()
        oy = max(margin, (h - th) // 2) if h > th + margin else margin
        ox = (w - tw) // 2

        if self._pil is not None:
            self._photo = self._img_for(tw, th)
            self.create_image(ox, oy, anchor="nw", image=self._photo)
            scr = meta.get("screen") or {}
            k = tw / iw
            sw = scr.get("w", iw) * k
            sh = scr.get("h", ih) * k
            draw_screen(self, ox + scr.get("x", 0) * k, oy + scr.get("y", 0) * k,
                        sw, sh, self.agents, self.connected, self.pulse,
                        page=self.page, weather=self.weather,
                        news=self.news, notifs=self.notifs,
                        photo_img=self._photo_img(int(sw), int(sh * (294 / 320.0))))
        else:
            self.create_rectangle(1, oy, w - 1, oy + th, fill="#0A0A0A",
                                  outline="", width=0)
            sw, sh = tw - dp(32), th - dp(32)
            draw_screen(self, margin + dp(16), oy + dp(16), sw, sh,
                        self.agents, self.connected, self.pulse, page=self.page,
                        weather=self.weather, news=self.news, notifs=self.notifs,
                        photo_img=self._photo_img(int(sw), int(sh * (294 / 320.0))))

        # 非拉伸场景（概览卡片）按宽度定高，避免出现大片空白
        if not self._expanding():
            need = th + margin * 2
            if abs(int(self["height"]) - need) > 2:
                self.configure(height=need)

    def _expanding(self):
        try:
            return str(self.pack_info().get("expand", "0")) not in ("0", "", "False")
        except Exception:
            return False


# ---------------------------------------------------------------- 导航项

class NavItem(tk.Canvas):
    def __init__(self, parent, theme, glyph, text, command, active=False):
        self.theme = theme
        self.glyph = glyph
        self.text = text
        self._cmd = command
        self.active = active
        self._hover = False
        self._h = dp(42)
        super().__init__(parent, height=self._h, bg=theme.bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Configure>", lambda e: self._draw(e.width))
        self.bind("<Enter>", lambda e: (setattr(self, "_hover", True), self._draw()))
        self.bind("<Leave>", lambda e: (setattr(self, "_hover", False), self._draw()))
        self.bind("<Button-1>", lambda e: self._cmd())

    def _draw(self, w=None):
        w = w or self.winfo_width()
        if w <= 1:
            return
        self.delete("all")
        t = self.theme
        h = self._h
        if self.active:
            fill = t.card if not t.dark else "#2C2C2C"
            rounded_rect(self, 2, 2, w - 2, h - 2, dp(7), fill=fill,
                         outline=t.border if not t.dark else "")
            self.create_rectangle(2, h / 2 - dp(8), 2 + dp(3), h / 2 + dp(8),
                                  fill=t.accent, outline="")
        elif self._hover:
            rounded_rect(self, 2, 2, w - 2, h - 2, dp(7),
                         fill=t.hover if not t.dark else "#262626")

        fg = t.text if self.active else t.text2
        self.create_text(dp(20), h / 2, text=self.glyph, fill=fg,
                         font=(ICONS, dp(11)))
        self.create_text(dp(46), h / 2, text=self.text, anchor="w", fill=fg,
                         font=(FONT, 10, "bold" if self.active else "normal"))


# ---------------------------------------------------------------- 主窗口

class App(tk.Tk):

    def __init__(self):
        super().__init__()
        _apply_fonts(self)
        self.cfg = load_json(CFG_FILE, {}) or {}
        self.geometry(self.cfg.get("geometry") or "1200x790")
        self.minsize(dp(1010), dp(700))
        self.title(f"{APP_NAME} · AI 状态屏")

        self.page = self.cfg.get("page") or "overview"
        self.theme_name = self.cfg.get("theme") or "auto"
        self.theme = Theme(dark=self._resolve_dark())

        # 数据与串口都归后台服务管；界面只是它的一个客户端
        self.svc = service_client.ServiceClient()
        self.svc.ensure_async()
        self.store = self.svc
        self.hub = self.svc
        self.link = self.svc.link

        self._last_sig = None
        self._agent_sig = None
        self._page_built = None
        self._pulse = 0.0
        self._hint_shown = set()

        self._set_icon()
        self._build()
        self.after(120, self._after_build)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- 主题 ----------------------------------------------------------
    def _set_icon(self):
        try:
            ico = ASSETS / "app.ico"
            if ico.exists():
                self.iconbitmap(default=str(ico))
        except Exception:
            pass
        try:
            png = ASSETS / "app.png"
            if png.exists():
                self._icon_img = tk.PhotoImage(file=str(png))
                self.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def _resolve_dark(self):
        if self.theme_name == "dark":
            return True
        if self.theme_name == "light":
            return False
        return system_dark()

    def set_theme(self, name):
        self.theme_name = name
        self.theme = Theme(dark=self._resolve_dark())
        self._save_cfg()
        self._rebuild()

    # -- 骨架 ----------------------------------------------------------
    def _build(self):
        t = self.theme
        self.configure(bg=t.bg)
        set_titlebar_dark(self, t.dark)

        for w in self.winfo_children():
            w.destroy()

        root = tk.Frame(self, bg=t.bg)
        root.pack(fill="both", expand=True)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        self.sidebar = tk.Frame(root, bg=t.bg, width=dp(228))
        self.sidebar.grid(row=0, column=0, sticky="nsw")
        self.sidebar.pack_propagate(False)
        self._build_sidebar()

        self.main = tk.Frame(root, bg=t.bg)
        self.main.grid(row=0, column=1, sticky="nsew")
        self._build_main()

    def _rebuild(self):
        self._last_sig = None
        self._agent_sig = None
        self._page_built = None
        self._build()
        self.after(120, self._after_build)

    def _after_build(self):
        self._render_page()
        if not getattr(self, "_polling", False):
            self._polling = True
            self._poll()

    def _build_sidebar(self):
        t = self.theme
        bar = self.sidebar

        brand = tk.Frame(bar, bg=t.bg)
        brand.pack(fill="x", padx=dp(18), pady=(dp(22), dp(18)))

        logo = tk.Canvas(brand, width=dp(34), height=dp(34), bg=t.bg,
                         highlightthickness=0, bd=0)
        logo.pack(side="left")
        rounded_rect(logo, 0, 0, dp(34), dp(34), dp(9), fill=t.accent)
        logo.create_text(dp(17), dp(18), text="V", fill=t.on_accent,
                         font=(FONT, 14, "bold"))

        box = tk.Frame(brand, bg=t.bg)
        box.pack(side="left", padx=(dp(10), 0))
        tk.Label(box, text=APP_NAME, bg=t.bg, fg=t.text,
                 font=(FONT, 12, "bold")).pack(anchor="w")
        tk.Label(box, text="AI 状态屏", bg=t.bg, fg=t.text3,
                 font=(FONT, 8)).pack(anchor="w")

        nav = tk.Frame(bar, bg=t.bg)
        nav.pack(fill="x", padx=dp(12))
        self.nav_items = {}
        for key, glyph, label in (
            ("overview", "\uE80F", "概览"),
            ("agents", "\uE716", "智能体"),
            ("device", "\uE7F4", "设备"),
            ("feeds", "\uE7C3", "资讯"),
            ("album", "\uE91B", "相册"),
            ("settings", "\uE713", "设置"),
        ):
            glyph = ui_fonts.glyph(glyph)
            item = NavItem(nav, t, glyph, label,
                           lambda k=key: self._switch_page(k), key == self.page)
            item.pack(fill="x", pady=dp(1))
            self.nav_items[key] = item

        foot = tk.Frame(bar, bg=t.bg)
        foot.pack(side="bottom", fill="x", padx=dp(18), pady=dp(18))

        box = Card(foot, t, fill=t.card, radius=10, pad=(12))
        box.pack(fill="x")
        inner = box.body
        row = tk.Frame(inner, bg=t.card)
        row.pack(fill="x")
        self.lamp = tk.Canvas(row, width=dp(10), height=dp(10), bg=t.card,
                              highlightthickness=0, bd=0)
        self.lamp.pack(side="left", pady=dp(3))
        self.lamp_dot = self.lamp.create_oval(1, 1, dp(9), dp(9), fill=t.text3, outline="")
        self.lbl_link = tk.Label(row, text="正在连接设备", bg=t.card, fg=t.text2,
                                 font=(FONT, 9))
        self.lbl_link.pack(side="left", padx=(dp(7), 0))
        self.lbl_link_sub = tk.Label(inner, text="自动同步中", bg=t.card, fg=t.text3,
                                     font=(FONT, 8))
        self.lbl_link_sub.pack(anchor="w", pady=(dp(4), 0))
        tk.Label(foot, text=f"v{APP_VER}", bg=t.bg, fg=t.text3,
                 font=(FONT, 8)).pack(anchor="w", pady=(dp(10), 0))

    def _build_main(self):
        t = self.theme
        self.main.columnconfigure(0, weight=1)
        self.main.rowconfigure(1, weight=1)

        head = tk.Frame(self.main, bg=t.bg)
        head.grid(row=0, column=0, sticky="ew", padx=(dp(8), dp(24)))

        titles = tk.Frame(head, bg=t.bg)
        titles.pack(side="left", pady=(dp(14), dp(10)))
        self.lbl_title = tk.Label(titles, text="概览", bg=t.bg, fg=t.text,
                                  font=(FONT, 18, "bold"))
        self.lbl_title.pack(anchor="w")
        self.lbl_sub = tk.Label(titles, text="", bg=t.bg, fg=t.text3, font=(FONT, 9))
        self.lbl_sub.pack(anchor="w", pady=(dp(2), 0))

        tools = tk.Frame(head, bg=t.bg)
        tools.pack(side="right", pady=(dp(14), dp(10)))

        self.btn_theme = IconButton(tools, t, "\uE706" if t.dark else "\uE708",
                                    self._toggle_theme, size=34)
        self.btn_theme.pack(side="right", padx=(dp(6), 0))
        self.btn_add = FButton(tools, t, "添加智能体", self._open_add_dialog,
                               variant="accent", icon="+", height=32)
        self.btn_add.pack(side="right", padx=(0, dp(8)))

        self.body = tk.Frame(self.main, bg=t.bg)
        self.body.grid(row=1, column=0, sticky="nsew", padx=(dp(8), dp(24)),
                       pady=(0, dp(18)))

    # -- 页面切换 ------------------------------------------------------
    def _switch_page(self, key):
        if key == self.page:
            return
        self.page = key
        self._save_cfg()
        for k, item in self.nav_items.items():
            item.active = (k == key)
            item._draw()
        self._render_page()

    def _render_page(self):
        if not self.body.winfo_exists():
            return
        if getattr(self, "_feed_tick", None):
            try:
                self.after_cancel(self._feed_tick)
            except Exception:
                pass
            self._feed_tick = None
        for w in self.body.winfo_children():
            w.destroy()
        self._page_built = self.page
        self._last_sig = None
        self._agent_sig = None
        title, sub = {
            "overview": ("概览", "所有 AI 智能体的实时状态"),
            "agents": ("智能体", "添加并管理要监听的 AI 工具"),
            "device": ("设备", "桌面小屏正在显示的内容"),
            "feeds": ("资讯与天气", "新闻源、刷新频率和天气位置都在电脑上配置"),
            "album": ("相册与固件", "把照片推到时钟页做背景，也能就地升级固件"),
            "settings": ("设置", "外观与数据来源"),
        }[self.page]
        self.lbl_title.configure(text=title)
        self.lbl_sub.configure(text=sub)
        self.btn_add.pack_forget()
        if self.page in ("overview", "agents"):
            self.btn_add.pack(side="right", padx=(0, dp(8)))

        if self.page == "overview":
            self._page_overview()
        elif self.page == "agents":
            self._page_agents()
        elif self.page == "device":
            self._page_device()
        elif self.page == "feeds":
            self._page_feeds()
        elif self.page == "album":
            self._page_album()
        else:
            self._page_settings()
        self._refresh(hard=True)

    # -- 概览 ----------------------------------------------------------
    def _page_overview(self):
        t = self.theme
        wrap = tk.Frame(self.body, bg=t.bg)
        wrap.pack(fill="both", expand=True)

        left = tk.Frame(wrap, bg=t.bg)
        left.pack(side="left", fill="both", expand=True)
        right = tk.Frame(wrap, bg=t.bg, width=dp(366))
        right.pack(side="right", fill="y", padx=(dp(14), 0))
        right.pack_propagate(False)

        # 三个统计卡
        stats = tk.Frame(left, bg=t.bg)
        stats.pack(fill="x")
        self.stat_widgets = {}
        for i, (key, label, color_key) in enumerate((
            ("working", "运行中", "working"),
            ("needs_you", "等待你", "needs_you"),
            ("completed", "本次完成", "done"),
        )):
            card = Card(stats, t, fill=t.card, radius=12, pad=(14))
            card.pack(side="left", fill="both", expand=True,
                      padx=(0 if i == 0 else dp(10), 0))
            card.configure(height=dp(96))
            card.pack_propagate(False)
            inner = card.body
            num = tk.Label(inner, text="0", bg=t.card, fg=t.text,
                           font=(FONT, 22, "bold"))
            num.pack(anchor="w")
            row = tk.Frame(inner, bg=t.card)
            row.pack(anchor="w", pady=(dp(2), 0))
            dot = tk.Canvas(row, width=dp(8), height=dp(8), bg=t.card,
                            highlightthickness=0, bd=0)
            dot.pack(side="left", pady=dp(2))
            dot.create_oval(0, 0, dp(8), dp(8), fill=t.status_color(color_key), outline="")
            tk.Label(row, text=label, bg=t.card, fg=t.text2,
                     font=(FONT, 9)).pack(side="left", padx=(dp(6), 0))
            self.stat_widgets[key] = num

        # 会话列表
        card = Card(left, t, fill=t.card, radius=12, pad=(16))
        card.pack(fill="both", expand=True, pady=(dp(14), 0))
        head = tk.Frame(card.body, bg=t.card)
        head.pack(fill="x")
        tk.Label(head, text="正在进行的会话", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        self.lbl_sessions = tk.Label(head, text="", bg=t.card, fg=t.text3, font=(FONT, 9))
        self.lbl_sessions.pack(side="right")

        self.agent_list = ScrollArea(card.body, t, bg=t.card)
        self.agent_list.pack(fill="both", expand=True, pady=(dp(10), 0))
        self.agent_rows = tk.Frame(self.agent_list.inner, bg=t.card)
        self.agent_rows.pack(fill="both", expand=True)

        self.empty_box = tk.Frame(self.agent_rows, bg=t.card)
        tk.Label(self.empty_box, text="还没有任何会话", bg=t.card, fg=t.text2,
                 font=(FONT, 11, "bold")).pack(pady=(dp(26), dp(4)))
        tk.Label(self.empty_box,
                 text="在任意 AI 编辑器里开始对话，这里会自动出现。\n也可以到「智能体」里手动添加要监听的工具。",
                 bg=t.card, fg=t.text3, font=(FONT, 9), justify="center").pack()

        # 动态
        feed_card = Card(left, t, fill=t.card, radius=12, pad=(16))
        feed_card.pack(fill="x", pady=(dp(14), 0))
        fh = tk.Frame(feed_card.body, bg=t.card)
        fh.pack(fill="x")
        tk.Label(fh, text="最近动态", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        self.feed_box = tk.Frame(feed_card.body, bg=t.card)
        self.feed_box.pack(fill="x", pady=(dp(8), 0))

        # 右列：设备
        dev_card = Card(right, t, fill=t.card, radius=12, pad=(14))
        dev_card.pack(fill="x")
        dh = tk.Frame(dev_card.body, bg=t.card)
        dh.pack(fill="x")
        tk.Label(dh, text="桌面小屏", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        self.badge_dev = Badge(dh, t, "未连接", t.text3, size=8, height=20)
        self.badge_dev.pack(side="right")

        self.dev_view = DeviceView(dev_card.body, t)
        self.dev_view.pack(fill="x", pady=(dp(6), 0))

        self.lbl_dev_hint = tk.Label(dev_card.body, text="", bg=t.card, fg=t.text3,
                                     font=(FONT, 9), wraplength=dp(320),
                                     justify="left", anchor="w")
        self.lbl_dev_hint.pack(fill="x", pady=(dp(4), dp(2)))

        # 右列：提示
        tip = Card(right, t, fill=t.card, radius=12, pad=(16))
        tip.pack(fill="x", pady=(dp(14), 0))
        tk.Label(tip.body, text="小提示", bg=t.card, fg=t.text,
                 font=(FONT, 10, "bold")).pack(anchor="w")
        tk.Label(tip.body,
                 text="· 状态会自动出现，不需要在编辑器里装插件。\n"
                      "· 屏幕亮橙色时，说明有任务在等你确认。\n"
                      "· 点小屏上的某张卡片，右侧会固定显示它。\n"
                      "· 关掉窗口后，托盘图标仍会继续同步。",
                 bg=t.card, fg=t.text2, font=(FONT, 9), justify="left").pack(anchor="w",
                                                                             pady=(dp(6), 0))

    # -- 智能体页 ------------------------------------------------------
    def _page_agents(self):
        t = self.theme
        wrap = tk.Frame(self.body, bg=t.bg)
        wrap.pack(fill="both", expand=True)

        card = Card(wrap, t, fill=t.card, radius=12, pad=(16))
        card.pack(fill="both", expand=True)

        head = tk.Frame(card.body, bg=t.card)
        head.pack(fill="x")
        tk.Label(head, text="已监听的智能体", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        FButton(head, t, "重新扫描", self._rescan, variant="standard",
                height=28, size=9, padx=10).pack(side="right")
        tk.Label(card.body, text="会话数据全部来自本机文件，不上传任何内容。",
                 bg=t.card, fg=t.text3, font=(FONT, 9)).pack(anchor="w", pady=(dp(2), dp(8)))

        area = ScrollArea(card.body, t, bg=t.card)
        area.pack(fill="both", expand=True)
        box = tk.Frame(area.inner, bg=t.card)
        box.pack(fill="both", expand=True)

        if not self.hub.agents:
            tk.Label(box, text="还没有添加智能体", bg=t.card, fg=t.text2,
                     font=(FONT, 11, "bold")).pack(pady=(dp(30), dp(6)))
            FButton(box, t, "添加第一个", self._open_add_dialog, variant="accent",
                    icon="+").pack()
            return

        running = self.hub.presence()
        for i, a in enumerate(self.hub.agents):
            if i:
                Divider(box, t).pack(fill="x", pady=dp(2))
            self._agent_row(box, a, a.platform in running)

        tk.Label(card.body, text="找不到自己的工具？点右上角「添加智能体」，选「自定义」并指向它写会话文件的目录。",
                 bg=t.card, fg=t.text3, font=(FONT, 8), wraplength=dp(700),
                 justify="left").pack(anchor="w", pady=(dp(8), 0))

    def _agent_row(self, parent, a, is_running):
        t = self.theme
        row = tk.Frame(parent, bg=t.card)
        row.pack(fill="x", pady=dp(6))

        n_sessions, last = self.hub.file_stats(a)
        exists = Path(a.path).exists()

        av = tk.Canvas(row, width=dp(38), height=dp(38), bg=t.card,
                       highlightthickness=0, bd=0)
        av.pack(side="left", pady=dp(2))
        color = {"codex": "#10A37F", "claude": "#D97757", "kimi": "#7C6BF5",
                 "qwen": "#4B7BEC", "trae": "#E4573D", "qoder": "#2F9E8F",
                 "cursor": "#5B5FC7"}.get(a.platform, t.accent)
        rounded_rect(av, 0, 0, dp(38), dp(38), dp(10), fill=color)
        av.create_text(dp(19), dp(20), text=(a.name or "A")[:1].upper(),
                       fill="#FFFFFF", font=(FONT, 12, "bold"))

        right = tk.Frame(row, bg=t.card)
        right.pack(side="right")
        IconButton(right, t, "\uE74D", lambda aid=a.id: self._remove_agent(aid),
                   size=30).pack(side="right", padx=(dp(6), 0))
        sw = Switch(right, t, a.enabled, lambda v, aid=a.id: self._toggle_agent(aid, v))
        sw.pack(side="right", pady=dp(8))

        mid = tk.Frame(row, bg=t.card)
        mid.pack(side="left", fill="x", expand=True, padx=(dp(12), dp(8)))

        line1 = tk.Frame(mid, bg=t.card)
        line1.pack(fill="x")
        tk.Label(line1, text=a.name, bg=t.card, fg=t.text,
                 font=(FONT, 10, "bold")).pack(side="left")

        if not exists:
            Badge(line1, t, "目录不存在", t.critical, size=8, height=19).pack(side="left",
                                                                             padx=(dp(8), 0))
        elif not a.enabled:
            Badge(line1, t, "已暂停", t.text3, size=8, height=19).pack(side="left",
                                                                     padx=(dp(8), 0))
        elif is_running:
            Badge(line1, t, "正在运行", t.success, size=8, height=19).pack(side="left",
                                                                        padx=(dp(8), 0))
        elif n_sessions:
            Badge(line1, t, "已监听", t.accent, size=8, height=19).pack(side="left",
                                                                     padx=(dp(8), 0))

        sub = ellipsize(a.path, (FONT, 8), dp(430))
        if n_sessions:
            sub += f"   ·   {n_sessions} 个会话   ·   最近 {ago(last)}"
        tk.Label(mid, text=sub, bg=t.card, fg=t.text3, font=(FONT, 8),
                 anchor="w").pack(fill="x")

    def _toggle_agent(self, aid, value):
        self.hub.update(aid, enabled=value)

    def _remove_agent(self, aid):
        self.hub.remove(aid)
        self._agent_sig = None
        self._render_page()

    def _rescan(self):
        self.hub.discover(add_missing=True)
        self._agent_sig = None
        self._render_page()

    # -- 设备页 --------------------------------------------------------
    def _page_device(self):
        t = self.theme
        wrap = tk.Frame(self.body, bg=t.bg)
        wrap.pack(fill="both", expand=True)

        left = tk.Frame(wrap, bg=t.bg)
        left.pack(side="left", fill="both", expand=True)
        right = tk.Frame(wrap, bg=t.bg, width=dp(300))
        right.pack(side="right", fill="y", padx=(dp(16), 0))
        right.pack_propagate(False)

        card = Card(left, t, fill=t.card, radius=12, pad=(18))
        card.pack(fill="both", expand=True)
        head = tk.Frame(card.body, bg=t.card)
        head.pack(fill="x")
        tk.Label(head, text="屏幕实时画面", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        self.badge_dev2 = Badge(head, t, "未连接", t.text3, size=8, height=20)
        self.badge_dev2.pack(side="right")

        self.dev_view = DeviceView(card.body, t)
        self.dev_view.pack(fill="both", expand=True, pady=(dp(8), 0))

        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x", pady=(dp(6), 0))
        tk.Label(row, text="让小屏翻到：", bg=t.card, fg=t.text3,
                 font=(FONT, 9)).pack(side="left")
        for i, name in enumerate(("看板", "时钟", "通知", "新闻", "设置")):
            FButton(row, t, name, lambda n=i: self.svc.device_page(n), height=26,
                    size=8).pack(side="left", padx=(dp(5), 0))
        tk.Label(card.body,
                 text="屏幕内容与设备上显示的完全一致，这里只是镜像。",
                 bg=t.card, fg=t.text3, font=(FONT, 9)).pack(anchor="w",
                                                              pady=(dp(6), 0))

        info = Card(right, t, fill=t.card, radius=12, pad=(16))
        info.pack(fill="x")
        tk.Label(info.body, text="连接", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, dp(8)))
        self.dev_state_lbl = tk.Label(info.body, text="", bg=t.card, fg=t.text2,
                                      font=(FONT, 9), justify="left", anchor="w",
                                      wraplength=dp(250))
        self.dev_state_lbl.pack(fill="x")
        FButton(info.body, t, "重新检测设备", self._reconnect, variant="standard",
                height=30, size=9).pack(anchor="w", pady=(dp(10), 0))

        notices = Card(right, t, fill=t.card, radius=12, pad=16)
        notices.pack(fill="x", pady=(dp(14), 0))
        head = tk.Frame(notices.body, bg=t.card)
        head.pack(fill="x")
        tk.Label(head, text="Windows 通知", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        self.dev_notice_dot = Badge(head, t, "", t.text3)
        self.dev_notice_dot.pack(side="right")
        self.dev_notice_lbl = tk.Label(notices.body, text="正在读取…", bg=t.card, fg=t.text2,
                                       font=(FONT, 9), anchor="w", justify="left")
        self.dev_notice_lbl.pack(fill="x", pady=(dp(5), dp(4)))
        self.notice_lines = []
        for _ in range(3):
            lab = tk.Label(notices.body, text="", bg=t.card, fg=t.text3, font=(FONT, 9),
                           anchor="w", justify="left")
            lab.pack(fill="x", pady=dp(1))
            self.notice_lines.append(lab)
        FButton(notices.body, t, "查看全部", self._open_notifications,
                height=30, size=9).pack(anchor="w", pady=(dp(8), 0))

        spec = Card(right, t, fill=t.card, radius=12, pad=(16))
        spec.pack(fill="x", pady=(dp(14), 0))
        tk.Label(spec.body, text="屏幕", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, dp(6)))
        self.spec_dev = {}
        for k, v in (("分辨率", "480 × 320"), ("刷新", "每秒同步一次"),
                     ("连接", "USB 自动识别"), ("序列号", "—"),
                     ("固件", "—"), ("分区", "—")):
            row = tk.Frame(spec.body, bg=t.card)
            row.pack(fill="x", pady=dp(3))
            tk.Label(row, text=k, bg=t.card, fg=t.text3, font=(FONT, 9)).pack(side="left")
            val = tk.Label(row, text=v, bg=t.card, fg=t.text2, font=(FONT, 9))
            val.pack(side="right")
            self.spec_dev[k] = val

    def _reconnect(self):
        self.svc.reconnect()

    def _open_notifications(self):
        NotifDialog(self)

    def _refresh_notices(self):
        t = self.theme
        n = self.svc.notifications or {}
        items = n.get("items") or []
        count = int(n.get("count") or 0)
        unread = int(n.get("unread") or 0)
        try:
            if n.get("ok"):
                text = (f"已在后台读取{n.get('source') or '系统通知'} · 共 {count} 条"
                        + (f"，{unread} 条未读" if unread else ""))
                self.dev_notice_dot.set_text("已同步", t.success)
                self.dev_notice_lbl.configure(fg=t.text2)
            else:
                text = "暂时读不到通知中心，稍后重试\n" + (n.get("error") or "")
                self.dev_notice_dot.set_text("未同步", t.text3)
                self.dev_notice_lbl.configure(fg=t.text3)
            self.dev_notice_lbl.configure(text=text)
            for i, lab in enumerate(self.notice_lines):
                if i < len(items):
                    it = items[i]
                    title = it.get("title") or it.get("body") or ""
                    lab.configure(text=f"{it.get('app','')} · {ellipsize(title, (FONT, 9), dp(220))}",
                                  fg=t.text2)
                else:
                    lab.configure(text="", fg=t.card)
        except Exception:
            pass

    # -- 资讯与天气 ----------------------------------------------------
    def _page_feeds(self):
        """新闻源、刷新节奏、天气位置——都在电脑上配，小屏只负责显示。"""
        t = self.theme
        cfg, _state = self.svc.feeds_config()
        if not cfg or "news" not in cfg:
            cfg = feed_config.defaults()
        cfg = feed_config.normalize(cfg)
        self._feed_work = cfg
        self._feed_sources = [dict(s) for s in cfg["news"]["sources"]]

        wrap = tk.Frame(self.body, bg=t.bg)
        wrap.pack(fill="both", expand=True)

        self._feed_actions(wrap)

        area = ScrollArea(wrap, t)
        area.pack(fill="both", expand=True)
        host = area.inner

        host.columnconfigure(0, weight=1)
        host.columnconfigure(1, minsize=dp(336))
        left = tk.Frame(host, bg=t.bg)
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(host, bg=t.bg)
        right.grid(row=0, column=1, sticky="new", padx=(dp(14), 0))

        self._feed_left(left)
        self._feed_right(right)
        self._update_feed_status()
        self._feeds_poll()

    # ---- 底部操作条
    def _feed_actions(self, parent):
        t = self.theme
        bar = tk.Frame(parent, bg=t.bg)
        bar.pack(fill="x", pady=(0, dp(10)))
        FButton(bar, t, "保存并刷新", self._save_feeds, variant="accent",
                height=34).pack(side="left")
        FButton(bar, t, "立即抓取", self._now_refresh, height=34).pack(
            side="left", padx=(dp(8), 0))
        FButton(bar, t, "恢复默认", self._reset_feeds, height=34).pack(
            side="left", padx=(dp(8), 0))
        self.feed_hint = tk.Label(bar, text="改动后点「保存并刷新」，小屏下一帧就按新配置走",
                                  bg=t.bg, fg=t.text3, font=(FONT, 9))
        self.feed_hint.pack(side="left", padx=(dp(14), 0))

    def _hint(self, text, color=None):
        try:
            self.feed_hint.configure(text=text, fg=color or self.theme.text3)
        except Exception:
            pass

    # ---- 左栏：新闻源
    def _feed_left(self, parent):
        t = self.theme
        news = self._feed_work["news"]

        card = Card(parent, t, fill=t.card, radius=12, pad=(18))
        card.pack(fill="x")

        head = tk.Frame(card.body, bg=t.card)
        head.pack(fill="x")
        tk.Label(head, text="新闻源", bg=t.card, fg=t.text,
                 font=(FONT, 12, "bold")).pack(side="left")
        self.feed_badge = Badge(head, t, "读取中…", t.text3, size=8, height=20)
        self.feed_badge.pack(side="right")

        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x", pady=(dp(8), 0))
        self.n_sw = Switch(row, t, news["on"], command=lambda v: self._feed_dirty())
        self.n_sw.pack(side="left")
        tk.Label(row, text="在资讯页显示这些内容（关掉后屏幕不再出现新闻）",
                 bg=t.card, fg=t.text2, font=(FONT, 9)).pack(side="left",
                                                              padx=(dp(10), 0))

        Divider(card.body, t).pack(fill="x", pady=(dp(12), dp(10)))

        self._src_box = tk.Frame(card.body, bg=t.card)
        self._src_box.pack(fill="x")
        self._render_sources()

        add = tk.Frame(card.body, bg=t.card)
        add.pack(fill="x", pady=(dp(12), 0))
        self.f_name = Field(add, t, width=96, height=30, placeholder="名称")
        self.f_name.pack(side="left")
        self.f_cat = Field(add, t, width=86, height=30, placeholder="分类")
        self.f_cat.pack(side="left", padx=(dp(8), 0))
        self.f_url = Field(add, t, width=240, height=30, placeholder="RSS / Atom 地址")
        self.f_url.pack(side="left", fill="x", expand=True, padx=(dp(8), 0))
        FButton(add, t, "添加", self._add_source, variant="accent", height=30,
                size=9).pack(side="left", padx=(dp(8), 0))
        FButton(add, t, "测试", self._test_source, height=30,
                size=9).pack(side="left", padx=(dp(6), 0))

        Divider(card.body, t).pack(fill="x", pady=(dp(14), dp(12)))

        rows = tk.Frame(card.body, bg=t.card)
        rows.pack(fill="x")
        self.n_iv = self._seg_row(rows, "刷新间隔",
                                  feed_config.NEWS_INTERVAL_CHOICES,
                                  "%d 分钟", news["interval"])
        self.n_count = self._seg_row(rows, "显示条数",
                                     feed_config.COUNT_CHOICES,
                                     "%d 条", news["count"])
        keep_labels = {24: "24 小时", 72: "3 天", 168: "7 天"}
        self.n_keep = self._seg_row(rows, "保留时长", feed_config.KEEP_CHOICES,
                                    None, news["keep_hours"], keep_labels)

    def _seg_row(self, parent, label, values, fmt, current, labels=None,
                 min_width=56):
        """一行「标签 + 分段选择」，返回 Segmented（用 .value 取序号）。"""
        t = self.theme
        row = tk.Frame(parent, bg=t.card)
        row.pack(fill="x", pady=(0, dp(10)))
        tk.Label(row, text=label, bg=t.card, fg=t.text2, font=(FONT, 9),
                 width=6, anchor="w").pack(side="left")
        if labels:
            options = [labels.get(v, str(v)) for v in values]
        else:
            options = [fmt % v for v in values]
        idx = (values.index(current) if current in values
               else min(range(len(values)), key=lambda i: abs(values[i] - current)))
        seg = Segmented(row, t, options, idx, height=28, min_width=min_width, size=9)
        seg.pack(side="left")
        return seg

    def _render_sources(self):
        t = self.theme
        box = self._src_box
        for w in box.winfo_children():
            w.destroy()
        self._src_sw = []

        if not self._feed_sources:
            tk.Label(box, text="还没有新闻源，在下面填地址加一个。", bg=t.card,
                     fg=t.text3, font=(FONT, 9)).pack(anchor="w", pady=dp(4))
            return

        stats = (self.svc.feeds or {}).get("sources") or {}
        for i, src in enumerate(self._feed_sources):
            if i:
                Divider(box, t).pack(fill="x")
            row = tk.Frame(box, bg=t.card)
            row.pack(fill="x", pady=dp(6))

            sw = Switch(row, t, src.get("on", True), width=38, height=20,
                        command=lambda v: self._feed_dirty())
            sw.pack(side="left", pady=dp(2))
            self._src_sw.append(sw)

            IconButton(row, t, "\uE711", lambda idx=i: self._del_source(idx),
                       size=26).pack(side="right", padx=(dp(8), 0))
            Badge(row, t, src.get("cat") or "资讯", t.text3, size=8,
                  height=20).pack(side="right", padx=(dp(8), 0))

            st = stats.get(src["url"]) or {}
            dot = tk.Canvas(row, width=dp(7), height=dp(7), bg=t.card,
                            highlightthickness=0, bd=0)
            dot.pack(side="left", padx=(dp(10), dp(6)))
            color = (t.text3 if not st else
                     (t.success if st.get("ok") else t.critical))
            dot.create_oval(0, 0, dp(7), dp(7), fill=color, outline="")

            tk.Label(row, text=src["name"], bg=t.card, fg=t.text,
                     font=(FONT, 9, "bold")).pack(side="left")
            url = tk.Label(row, text=src["url"], bg=t.card, fg=t.text3,
                           font=(FONT, 8), anchor="w")
            url.pack(side="left", fill="x", expand=True, padx=(dp(10), 0))
            url.bind("<Configure>",
                     lambda e, lab=url, full=src["url"]:
                     lab.configure(text=ellipsize_text((FONT, 8), full,
                                                       max(20, e.width - dp(4)))))

    def _feed_dirty(self):
        self._hint("有改动还没保存", self.theme.caution)

    def _del_source(self, idx):
        if 0 <= idx < len(self._feed_sources):
            gone = self._feed_sources.pop(idx)
            self._render_sources()
            self._hint(f"已移除「{gone['name']}」，点保存生效", self.theme.caution)

    def _add_source(self):
        url = self.f_url.get()
        if not url.lower().startswith(("http://", "https://")):
            self._hint("地址要形如 https://example.com/feed", self.theme.critical)
            return
        if any(s["url"] == url for s in self._feed_sources):
            self._hint("这个地址已经在列表里了", self.theme.caution)
            return
        if len(self._feed_sources) >= feed_config.MAX_SOURCES:
            self._hint("最多 %d 个源，先删掉一些" % feed_config.MAX_SOURCES,
                       self.theme.caution)
            return
        item = feed_config.normalize_source({
            "name": self.f_name.get(), "cat": self.f_cat.get(),
            "url": url, "on": True})
        if not item:
            self._hint("地址看起来不对", self.theme.critical)
            return
        self._feed_sources.append(item)
        self._render_sources()
        self.f_name.set("")
        self.f_cat.set("")
        self.f_url.set("")
        self._hint(f"已加入「{item['name']}」，点保存后开始抓取", self.theme.success)

    def _test_source(self):
        url = self.f_url.get()
        if not url:
            self._hint("先在地址栏填一个 RSS 地址再测试", self.theme.caution)
            return
        self._hint("正在测试这个地址…", self.theme.text3)

        def work():
            r = self.svc.test_feed(url)
            if r.get("ok"):
                head = r.get("titles") or []
                text = "能取到 %d 条，例如：%s" % (r.get("n", 0), head[0] if head else "")
                self.after(0, lambda: self._hint(text, self.theme.success))
            else:
                self.after(0, lambda: self._hint("测试失败：" + str(r.get("error"))[:80],
                                                 self.theme.critical))

        import threading
        threading.Thread(target=work, name="feed-test", daemon=True).start()

    # ---- 右栏：天气位置 + 当前内容
    def _feed_right(self, parent):
        t = self.theme
        w = self._feed_work["weather"]

        card = Card(parent, t, fill=t.card, radius=12, pad=(18))
        card.pack(fill="x")

        head = tk.Frame(card.body, bg=t.card)
        head.pack(fill="x")
        tk.Label(head, text="天气位置", bg=t.card, fg=t.text,
                 font=(FONT, 12, "bold")).pack(side="left")
        self.w_sw = Switch(head, t, w["on"], command=lambda v: self._feed_dirty())
        self.w_sw.pack(side="right")

        tk.Label(card.body, text="时钟页显示的天气按这里的位置取，"
                                 "选城市会填好经纬度，也可以直接改坐标。",
                 bg=t.card, fg=t.text2, font=(FONT, 9), justify="left",
                 wraplength=dp(290)).pack(anchor="w", pady=(dp(6), dp(10)))

        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x", pady=(0, dp(8)))
        tk.Label(row, text="城市", bg=t.card, fg=t.text2, font=(FONT, 9),
                 width=5, anchor="w").pack(side="left")
        self.w_city = Select(row, t, feed_config.CITY_NAMES, w["city"],
                             command=self._pick_city, width=200, height=30, size=9)
        self.w_city.pack(side="left", fill="x", expand=True)

        row2 = tk.Frame(card.body, bg=t.card)
        row2.pack(fill="x", pady=(0, dp(8)))
        tk.Label(row2, text="纬度", bg=t.card, fg=t.text2, font=(FONT, 9),
                 width=5, anchor="w").pack(side="left")
        self.w_lat = Field(row2, t, "%.4f" % w["lat"], width=92, height=30, size=9)
        self.w_lat.pack(side="left")
        tk.Label(row2, text="经度", bg=t.card, fg=t.text2, font=(FONT, 9)).pack(
            side="left", padx=(dp(10), dp(6)))
        self.w_lon = Field(row2, t, "%.4f" % w["lon"], width=92, height=30, size=9)
        self.w_lon.pack(side="left", fill="x", expand=True)

        self.w_iv = self._seg_row(card.body, "刷新",
                                  feed_config.WEATHER_INTERVAL_CHOICES,
                                  "%d 分钟", w["interval"],
                                  {15: "15 分", 30: "30 分", 60: "1 时", 120: "2 时"},
                                  min_width=42)

        card2 = Card(parent, t, fill=t.card, radius=12, pad=(18))
        card2.pack(fill="x", pady=(dp(14), 0))
        tk.Label(card2.body, text="小屏上现在的内容", bg=t.card, fg=t.text,
                 font=(FONT, 12, "bold")).pack(anchor="w")
        self.preview_box = tk.Frame(card2.body, bg=t.card)
        self.preview_box.pack(fill="x", pady=(dp(8), 0))

    def _pick_city(self, name):
        hit = feed_config.nearest_city(name)
        if hit:
            self.w_lat.set("%.4f" % hit[1])
            self.w_lon.set("%.4f" % hit[2])
        self._feed_dirty()

    # ---- 状态 / 预览
    def _feeds_poll(self):
        if self.page != "feeds" or not self.winfo_exists():
            return
        try:
            self._update_feed_status()
        except Exception:
            pass
        self._feed_tick = self.after(3000, self._feeds_poll)

    def _update_feed_status(self):
        t = self.theme
        st = self.svc.feeds or {}
        online = bool(st.get("cfg"))
        n = int(st.get("news") or 0)
        wx = st.get("weather") or {}
        err = st.get("error") or ""

        try:
            if not online:
                self.feed_badge.set_text("等待后台服务", t.text3)
            elif n:
                self.feed_badge.set_text("%d 条 · %s" % (n, ago(st.get("at"))), t.success)
            elif err:
                self.feed_badge.set_text("抓取失败", t.critical)
            else:
                self.feed_badge.set_text("还没抓取", t.text3)
        except Exception:
            pass

        box = getattr(self, "preview_box", None)
        if box is None or not box.winfo_exists():
            return
        for w in box.winfo_children():
            w.destroy()

        def line(label, value, color=None, bold=False):
            row = tk.Frame(box, bg=t.card)
            row.pack(fill="x", pady=dp(2))
            tk.Label(row, text=label, bg=t.card, fg=t.text3, font=(FONT, 8),
                     width=5, anchor="w").pack(side="left")
            lab = tk.Label(row, text=value, bg=t.card, fg=color or t.text2,
                           font=(FONT, 9, "bold" if bold else "normal"),
                           anchor="w", justify="left", wraplength=dp(220))
            lab.pack(side="left", fill="x", expand=True)
            return lab

        if wx:
            line("天气", "%s %s %s°C" % (wx.get("city") or "", wx.get("desc") or "",
                                        wx.get("temp", "—")), t.text, True)
            line("风力", wx.get("wind") or "—")
        else:
            line("天气", "还没有数据", t.text3)
        line("资讯", ("共 %d 条 · %s 更新" % (n, ago(st.get("at")))) if n else "还没有数据",
             t.text if n else t.text3)
        src = st.get("sources") or {}
        if src:
            bad = [v.get("name") for v in src.values() if not v.get("ok")]
            txt = "%d 个源 · %d 个正常" % (len(src), len(src) - len(bad))
            if bad:
                txt += "（%s 失败）" % "、".join(bad[:2])
            line("源", txt, t.text2 if not bad else t.caution)

        for it in (st.get("items") or [])[:3]:
            row = tk.Frame(box, bg=t.card)
            row.pack(fill="x", pady=dp(1))
            tk.Label(row, text="·", bg=t.card, fg=t.text3,
                     font=(FONT, 9)).pack(side="left", padx=(dp(2), dp(6)))
            title = ellipsize(it.get("title") or "", (FONT, 8), dp(248))
            tk.Label(row, text=title, bg=t.card, fg=t.text2,
                     font=(FONT, 8), anchor="w").pack(side="left", fill="x",
                                                       expand=True)
        if err:
            tk.Label(box, text=err[:120], bg=t.card, fg=t.critical,
                     font=(FONT, 8), anchor="w", justify="left",
                     wraplength=dp(290)).pack(fill="x", pady=(dp(6), 0))
        tk.Frame(box, bg=t.card, height=dp(2)).pack(fill="x")

    # ---- 保存 / 刷新 / 重置
    def _collect_feeds(self):
        cfg = self._feed_work
        news = cfg["news"]
        news["on"] = bool(self.n_sw.value)
        news["interval"] = feed_config.NEWS_INTERVAL_CHOICES[self.n_iv.value]
        news["count"] = feed_config.COUNT_CHOICES[self.n_count.value]
        news["keep_hours"] = feed_config.KEEP_CHOICES[self.n_keep.value]
        rows = []
        for src, sw in zip(self._feed_sources, self._src_sw):
            item = dict(src)
            item["on"] = bool(sw.value)
            rows.append(item)
        news["sources"] = rows

        w = cfg["weather"]
        w["on"] = bool(self.w_sw.value)
        w["interval"] = feed_config.WEATHER_INTERVAL_CHOICES[self.w_iv.value]
        w["city"] = (self.w_city.get() or "北京")[:12]
        for key, field in (("lat", self.w_lat), ("lon", self.w_lon)):
            try:
                w[key] = float(field.get())
            except (TypeError, ValueError):
                pass
        return cfg

    def _save_feeds(self):
        try:
            cfg = self._collect_feeds()
        except Exception as e:
            self._hint("配置没填完：%s" % e, self.theme.critical)
            return
        saved = self.svc.save_feeds(cfg)
        if saved:
            self._feed_work = saved
            self._feed_sources = [dict(s) for s in saved["news"]["sources"]]
            self._hint("已保存 · %s，正在按新配置抓取" % time.strftime("%H:%M"),
                       self.theme.success)
            self.after(1500, self._update_feed_status)
        else:
            self._hint("保存失败，确认后台服务在运行", self.theme.critical)

    def _now_refresh(self):
        if self.svc.refresh_feeds():
            self._hint("正在重新抓取资讯和天气…", self.theme.text3)
            self.after(2500, self._update_feed_status)
        else:
            self._hint("后台服务没响应", self.theme.critical)

    def _reset_feeds(self):
        if not messagebox.askyesno("恢复默认", "会把新闻源、刷新节奏和天气位置"
                                              "都还原成出厂设置，继续吗？", parent=self):
            return
        saved = self.svc.save_feeds(feed_config.defaults())
        if saved:
            self._feed_work = saved
            self._feed_sources = [dict(s) for s in saved["news"]["sources"]]
            self._hint("已恢复默认配置", self.theme.success)
        self.after(60, self._render_page)

    # -- 相册与固件 ----------------------------------------------------
    def _page_album(self):
        """相册轮播 + 串口固件升级：两件事都靠 USB 直传，不走网络。"""
        t = self.theme
        cfg, state = self.svc.album_config()
        cfg = dict(feed_config.defaults()["album"], **(cfg or {}))
        self._album_work = cfg
        self._album_state = state or {}
        self._fw_path = ""
        self._fw_pct = -1
        self._al_shown = None

        wrap = tk.Frame(self.body, bg=t.bg)
        wrap.pack(fill="both", expand=True)

        bar = tk.Frame(wrap, bg=t.bg)
        bar.pack(fill="x", pady=(0, dp(10)))
        FButton(bar, t, "保存设置", self._save_album, variant="accent",
                height=34).pack(side="left")
        FButton(bar, t, "换下一张", self._push_photo_now, height=34).pack(
            side="left", padx=(dp(8), 0))
        FButton(bar, t, "选一张照片…", self._pick_photo_file, height=34).pack(
            side="left", padx=(dp(8), 0))
        self.album_hint = tk.Label(
            bar, text="照片先裁成 480×294、压成 16 位色存一份副本，再传给小屏",
            bg=t.bg, fg=t.text3, font=(FONT, 9))
        self.album_hint.pack(side="left", padx=(dp(14), 0))

        area = ScrollArea(wrap, t)
        area.pack(fill="both", expand=True)
        host = area.inner
        host.columnconfigure(0, weight=1, minsize=dp(400))
        host.columnconfigure(1, weight=0, minsize=dp(340))
        left = tk.Frame(host, bg=t.bg)
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(host, bg=t.bg)
        right.grid(row=0, column=1, sticky="new", padx=(dp(14), 0))

        # 两栏各自兜住异常：一栏出错不至于整页塌成空白
        for builder, parent in ((self._album_left, left), (self._album_right, right)):
            try:
                builder(parent)
            except Exception:
                log.exception("相册页构建失败：%s", getattr(builder, "__name__", "?"))
        self._album_poll()

    def _album_hint(self, text, color=None):
        try:
            self.album_hint.configure(text=text, fg=color or self.theme.text3)
        except Exception:
            pass

    # ---- 左栏：轮播设置
    def _album_left(self, parent):
        t = self.theme
        cfg = self._album_work

        card = Card(parent, t, fill=t.card, radius=12, pad=(18))
        card.pack(fill="x")
        head = tk.Frame(card.body, bg=t.card)
        head.pack(fill="x")
        tk.Label(head, text="相册轮播", bg=t.card, fg=t.text,
                 font=(FONT, 12, "bold")).pack(side="left")
        self.album_badge = Badge(head, t, "未启用", t.text3, size=8, height=20)
        self.album_badge.pack(side="right")

        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x", pady=(dp(10), 0))
        self.al_sw = Switch(row, t, cfg["on"], command=lambda v: self._album_dirty())
        self.al_sw.pack(side="left")
        tk.Label(row, text="时钟页用照片做背景（平时只有时间与天气）",
                 bg=t.card, fg=t.text2, font=(FONT, 9)).pack(side="left", padx=(dp(10), 0))

        Divider(card.body, t).pack(fill="x", pady=(dp(12), dp(10)))

        tk.Label(card.body, text="照片目录", bg=t.card, fg=t.text2,
                 font=(FONT, 9)).pack(anchor="w")
        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x", pady=(dp(6), 0))
        self.al_path = Field(row, t, value=cfg["folder"], height=32,
                             placeholder="选一个放照片的文件夹")
        self.al_path.pack(side="left", fill="x", expand=True)
        # 路径长的时候把光标视角推到末尾，露出目录名而不是只剩盘符
        self.after(60, lambda: self.al_path.entry.xview_moveto(1.0))
        FButton(row, t, "选择…", self._pick_album_folder, height=32,
                size=9).pack(side="left", padx=(dp(8), 0))
        FButton(row, t, "打开", self._open_album_folder, height=32,
                size=9).pack(side="left", padx=(dp(6), 0))
        self.al_count = tk.Label(card.body, text="", bg=t.card, fg=t.text3,
                                 font=(FONT, 9))
        self.al_count.pack(anchor="w", pady=(dp(6), 0))

        Divider(card.body, t).pack(fill="x", pady=(dp(12), dp(10)))

        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x")
        tk.Label(row, text="副本缓存", bg=t.card, fg=t.text2, font=(FONT, 9),
                 width=8, anchor="w").pack(side="left")
        self.al_cache = tk.Label(row, text="读取中…", bg=t.card, fg=t.text3,
                                 font=(FONT, 9), anchor="w")
        self.al_cache.pack(side="left")
        FButton(row, t, "打开", self._open_cache_dir, height=26,
                size=8).pack(side="right")

        Divider(card.body, t).pack(fill="x", pady=(dp(12), dp(10)))

        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x")
        tk.Label(row, text="换图间隔", bg=t.card, fg=t.text2, font=(FONT, 9),
                 width=8, anchor="w").pack(side="left")
        vals = feed_config.ALBUM_INTERVAL_CHOICES
        idx = (vals.index(cfg["interval"]) if cfg["interval"] in vals
               else min(range(len(vals)), key=lambda i: abs(vals[i] - cfg["interval"])))
        self.al_interval = Segmented(row, t, ["%d 分钟" % v for v in vals], idx,
                                     command=lambda i: self._album_dirty(),
                                     height=30, min_width=64, size=9)
        self.al_interval.pack(side="left")

        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x", pady=(dp(10), 0))
        tk.Label(row, text="播放顺序", bg=t.card, fg=t.text2, font=(FONT, 9),
                 width=8, anchor="w").pack(side="left")
        self.al_order = Segmented(row, t, ["按文件名", "随机"], 
                                  1 if cfg["order"] == "shuffle" else 0,
                                  command=lambda i: self._album_dirty(),
                                  height=30, min_width=72, size=9)
        self.al_order.pack(side="left")

        note = ("选中的照片先裁成 480×294、转成 16 位色，存一份副本到应用目录，\n"
                "预览和小屏都读这份副本，切图不会再卡。竖图裁成横屏比例，\n"
                "带旋转信息的自动摆正。支持 JPG、PNG、WebP、BMP。")
        tk.Label(card.body, text=note, bg=t.card, fg=t.text3, font=(FONT, 9),
                 justify="left", wraplength=dp(430)).pack(anchor="w",
                                                          pady=(dp(12), 0))

    # ---- 右栏：预览 + 固件
    def _album_right(self, parent):
        t = self.theme
        card = Card(parent, t, fill=t.card, radius=12, pad=(16))
        card.pack(fill="x")
        head = tk.Frame(card.body, bg=t.card)
        head.pack(fill="x")
        tk.Label(head, text="小屏上现在这张", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        self.al_photo_badge = Badge(head, t, "—", t.text3, size=8, height=20)
        self.al_photo_badge.pack(side="right")
        self.al_preview = tk.Label(card.body, text="还没有推送过照片", bg=t.card,
                                   fg=t.text3, font=(FONT, 9), height=9)
        self.al_preview.pack(fill="x", pady=(dp(8), dp(6)))
        self.al_photo_info = tk.Label(card.body, text="", bg=t.card, fg=t.text2,
                                      font=(FONT, 9), anchor="w", justify="left")
        self.al_photo_info.pack(fill="x")

        fw = Card(parent, t, fill=t.card, radius=12, pad=(16))
        fw.pack(fill="x", pady=(dp(14), 0))
        tk.Label(fw.body, text="固件升级", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(anchor="w")
        self.fw_info = tk.Label(fw.body, text="读取中…", bg=t.card, fg=t.text2,
                                font=(FONT, 9), anchor="w", justify="left")
        self.fw_info.pack(fill="x", pady=(dp(6), dp(6)))
        self.fw_prog = tk.Label(fw.body, text="", bg=t.card, fg=t.accent,
                                font=(FONT, 9), anchor="w")
        self.fw_prog.pack(fill="x")

        row = tk.Frame(fw.body, bg=t.card)
        row.pack(fill="x", pady=(dp(8), 0))
        FButton(row, t, "选择 .bin…", self._pick_firmware, height=30,
                size=9).pack(side="left")
        FButton(row, t, "推送并升级", self._push_firmware, variant="accent",
                height=30, size=9).pack(side="left", padx=(dp(8), 0))
        tk.Label(fw.body,
                 text="走的是另一块 OTA 分区：升级失败仍会从当前分区启动，\n"
                      "整个过程约 40 秒（大部分时间在擦写 flash），期间小屏会显示进度。",
                 bg=t.card, fg=t.text3, font=(FONT, 8), justify="left").pack(
                     anchor="w", pady=(dp(8), 0))

    # ---- 相册操作
    def _album_dirty(self):
        self._album_hint("改动要记得点「保存设置」", self.theme.caution)

    def _pick_album_folder(self):
        p = filedialog.askdirectory(title="选择放照片的文件夹",
                                    initialdir=self._album_work.get("folder") or "")
        if not p:
            return
        self._album_work["folder"] = p
        self.al_path.set(p)
        self.after(30, lambda: self.al_path.entry.xview_moveto(1.0))
        self._album_dirty()

    def _open_album_folder(self):
        p = self._album_work.get("folder") or ""
        try:
            if p and os.path.isdir(p):
                paths.open_path(p)
            else:
                self._album_hint("目录还不存在，先选一个", self.theme.critical)
        except Exception:
            pass

    def _collect_album(self):
        cfg = dict(self._album_work)
        cfg["on"] = bool(self.al_sw.on)
        cfg["folder"] = self.al_path.get()
        cfg["interval"] = feed_config.ALBUM_INTERVAL_CHOICES[self.al_interval.value]
        cfg["order"] = "shuffle" if self.al_order.value == 1 else "next"
        return cfg

    def _save_album(self):
        cfg = self._collect_album()
        if cfg["on"] and not os.path.isdir(cfg["folder"] or ""):
            self._album_hint("相册目录无效，先选一个放照片的文件夹", self.theme.critical)
            return
        saved = self.svc.save_album(cfg)
        if saved:
            self._album_work = dict(saved)
            self._album_hint("已保存 · %s" % time.strftime("%H:%M"), self.theme.success)
            self._update_album_status()
        else:
            self._album_hint("保存失败，确认后台服务在运行", self.theme.critical)

    def _push_photo_now(self):
        cfg = self._collect_album()
        if not os.path.isdir(cfg["folder"] or ""):
            self._album_hint("先选一个放照片的文件夹", self.theme.critical)
            return
        self.svc.save_album(cfg)
        self._album_work = cfg
        if not self.svc.push_photo():
            self._album_hint("推送失败：设备没连上或服务没响应", self.theme.critical)
            return
        self._album_hint("已发给设备，正在换图…", self.theme.text3)
        self._al_shown = None
        self.after(1200, self._update_album_status)

    def _pick_photo_file(self):
        """挑一张照片：先裁好存副本，再推给设备。"""
        folder = self._album_work.get("folder") or ""
        p = filedialog.askopenfilename(
            title="选一张照片放到小屏上",
            initialdir=folder if os.path.isdir(folder) else "",
            filetypes=[("图片", "*.jpg *.jpeg *.png *.webp *.bmp *.gif *.tif *.tiff"),
                       ("所有文件", "*.*")])
        if not p:
            return
        self._album_hint("正在裁切、压缩并保存副本…", self.theme.text3)
        self.update_idletasks()
        if not self.svc.push_photo(p):
            self._album_hint("推送失败：设备没连上或服务没响应", self.theme.critical)
            return
        self._album_hint("副本已存好并推给小屏 · %s" % os.path.basename(p),
                         self.theme.success)
        self._al_shown = None
        self.after(900, self._update_album_status)

    def _open_cache_dir(self):
        try:
            d = (self.svc.album or {}).get("cache_dir") or ""
            if d and os.path.isdir(d):
                paths.open_path(d)
            else:
                self._album_hint("副本目录还没建好，先选一张照片", self.theme.caution)
        except Exception:
            pass

    # ---- 固件
    def _pick_firmware(self):
        p = filedialog.askopenfilename(
            title="选择固件文件", filetypes=[("固件镜像", "*.bin"), ("所有文件", "*.*")],
            initialdir=str(Path(self.svc.ota_info().get("path") or "")).rsplit("\\", 1)[0]
            if self.svc.ota_info().get("path") else "")
        if p:
            self._fw_path = p
            info = self.svc.ota_info()
            self.fw_info.configure(text="已选择：%s（%.1fMB）" % (
                os.path.basename(p), os.path.getsize(p) / 1048576.0))

    def _push_firmware(self):
        p = self._fw_path
        if not p:
            info = self.svc.ota_info()
            p = info.get("path") or ""
        if not p or not os.path.isfile(p):
            messagebox.showinfo("没有固件", "先点「选择 .bin…」挑一个固件文件。\n"
                                          "自己编译的话在 firmware/build/vibeboard.bin。",
                                parent=self)
            return
        if not messagebox.askyesno(
                "推送固件升级",
                "会把 %s\n写进设备的另一块 OTA 分区，完成后设备自动重启。\n"
                "升级中请不要拔 USB，继续吗？" % os.path.basename(p), parent=self):
            return
        if not self.svc.push_firmware(p):
            self._album_hint("升级没能开始：设备没连上或服务没响应", self.theme.critical)
            return
        self._fw_pct = 0
        self.fw_prog.configure(text="0% · 正在写入…")
        self._album_hint("升级中，设备会自动重启一次", self.theme.caution)

    # ---- 状态轮询
    def _album_poll(self):
        if self.page != "album":
            return
        try:
            self._update_album_status()
        except Exception:
            pass
        self.after(2000, self._album_poll)

    def _update_album_status(self):
        t = self.theme
        if not self.body.winfo_exists():
            return
        st = (self.svc.album or {})
        n = int(st.get("count") or 0)
        try:
            txt = ("目录里 %d 张图 · 上次推送 %s" % (n, st.get("last") or "—")
                   if n else "目录里还没有图片（支持 jpg / png / webp / bmp）")
            if self.al_count.cget("text") != txt:
                self.al_count.configure(text=txt)
            if st.get("on"):
                self.album_badge.set_text("轮播中", t.success)
            else:
                self.album_badge.set_text("已关闭", t.text3)
            cb = int(st.get("cache_bytes") or 0)
            ctxt = "%d 份 · %s" % (int(st.get("cached") or 0),
                                   ("%.1fMB" % (cb / 1048576.0)) if cb else "0MB")
            if self.al_cache.cget("text") != ctxt:
                self.al_cache.configure(text=ctxt)
        except Exception:
            pass

        # 设备侧信息
        dev = self.svc.device or {}
        self._render_album_preview(dev.get("photo_png") or "",
                                   dev.get("photo") or st.get("photo") or "",
                                   dev.get("photo_key") or "")

        fw_txt = []
        fw_txt.append("设备序列号：%s" % (dev.get("sn") or "未连接"))
        fw_txt.append("当前固件：%s（分区 %s）" % (dev.get("fw") or "—",
                                              dev.get("slot") or "—"))
        try:
            ftxt = "\n".join(fw_txt)
            if self.fw_info.cget("text") != ftxt:
                self.fw_info.configure(text=ftxt)
        except Exception:
            pass

        pct = int(dev.get("ota") or 0)
        msg = dev.get("ota_msg") or ""
        try:
            if 0 < pct < 100:
                self.fw_prog.configure(text="%d%% · 正在写入另一块分区…" % pct)
            elif pct >= 100 or msg == "ota.ok":
                self.fw_prog.configure(text="完成，设备正在重启…")
            elif msg == "ota.bad":
                self.fw_prog.configure(text="升级失败，设备仍从原分区启动")
            else:
                self.fw_prog.configure(text="")
        except Exception:
            pass

    def _render_album_preview(self, png_path, name, key=""):
        """预览读应用目录里的副本（已经是 480×294），不再每次解原图。"""
        t = self.theme
        sig = (key or png_path or name)
        if sig == getattr(self, "_al_shown", None):
            return
        if not (png_path or name):
            try:
                self.al_preview.configure(image="", text="还没有推送过照片",
                                          width=0, height=9)
                self.al_photo_badge.set_text("—", t.text3)
                self.al_photo_info.configure(text="")
            except Exception:
                pass
            self._al_shown = sig
            return
        try:
            import album as album_mod
            src = png_path or ""
            if not src and key:
                p = album_mod.copy_png(key)
                src = str(p) if p else ""
            if not src:
                folder = (self._album_work or {}).get("folder") or ""
                src = str(Path(folder) / name) if (name and folder) else ""
            if not src or not os.path.isfile(src):
                raise FileNotFoundError(name or "副本不存在")
            ppm = album_mod.preview_ppm(src, width=dp(280))
            self._al_img = tk.PhotoImage(data=ppm, format="ppm")
            # Label 带图片时 height/width 按像素算，不显式给就会把图压成一条
            self.al_preview.configure(image=self._al_img, text="",
                                      width=self._al_img.width(),
                                      height=self._al_img.height())
            self.al_photo_badge.set_text("已上屏", t.success)
            short = name or "副本"
            if len(short) > 20:
                short = short[:19] + "…"
            self.al_photo_info.configure(text="%s\n480×294 · 副本已存，推进去约 275KB" % short)
            self._al_shown = sig
        except Exception:
            try:
                self.al_preview.configure(image="", text="这张图预览失败（%s）" % name)
                self.al_photo_badge.set_text("预览失败", t.caution)
            except Exception:
                pass

    # -- 设置页 --------------------------------------------------------
    def _page_settings(self):
        t = self.theme
        outer = tk.Frame(self.body, bg=t.bg)
        outer.pack(fill="both", expand=True)
        area = ScrollArea(outer, t)
        area.pack(fill="both", expand=True)
        wrap = area.inner

        card = Card(wrap, t, fill=t.card, radius=12, pad=(18))
        card.pack(fill="x")
        tk.Label(card.body, text="外观", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(anchor="w")
        row = tk.Frame(card.body, bg=t.card)
        row.pack(fill="x", pady=(dp(10), 0))
        opts = ["浅色", "深色", "跟随系统"]
        idx = {"light": 0, "dark": 1, "auto": 2}.get(self.theme_name, 2)
        Segmented(row, t, opts, idx, lambda i: self.set_theme(["light", "dark", "auto"][i]),
                  height=32, min_width=78).pack(side="left")
        tk.Label(row, text="界面会跟着切换，设备屏幕不受影响。", bg=t.card, fg=t.text3,
                 font=(FONT, 9)).pack(side="left", padx=(dp(16), 0))

        cardf = Card(wrap, t, fill=t.card, radius=12, pad=(18))
        cardf.pack(fill="x", pady=(dp(14), 0))
        headf = tk.Frame(cardf.body, bg=t.card)
        headf.pack(fill="x")
        tk.Label(headf, text="资讯与天气", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        FButton(headf, t, "去配置", lambda: self._switch_page("feeds"), height=30,
                size=9).pack(side="right")
        cfg_f, _ = self.svc.feeds_config()
        tk.Label(cardf.body,
                 text=feed_config.summary(cfg_f) if cfg_f else "还没有读到配置",
                 bg=t.card, fg=t.text2, font=(FONT, 9),
                 justify="left").pack(anchor="w", pady=(dp(8), 0))
        tk.Label(cardf.body,
                 text="小屏「资讯」「时钟」两页的内容都由这里决定：RSS 源清单、"
                      "刷新频率、一页显示几条、保留多久，以及天气的城市和坐标。",
                 bg=t.card, fg=t.text3, font=(FONT, 9), justify="left",
                 wraplength=dp(720)).pack(anchor="w", pady=(dp(4), 0))

        card2 = Card(wrap, t, fill=t.card, radius=12, pad=(18))
        card2.pack(fill="x", pady=(dp(14), 0))

        head2 = tk.Frame(card2.body, bg=t.card)
        head2.pack(fill="x")
        tk.Label(head2, text="后台服务", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(side="left")
        online = self.svc.online
        Badge(head2, t, "运行中" if online else "未运行",
              t.success if online else t.text3, size=8, height=20).pack(side="right")

        tk.Label(card2.body,
                 text="小屏由后台服务负责，托盘图标常驻在任务栏右下角："
                      "左键打开面板，右键可重连设备、退出。\n"
                      "关掉这个窗口不影响小屏刷新，需要时从托盘再打开即可。",
                 bg=t.card, fg=t.text2, font=(FONT, 9), justify="left",
                 wraplength=dp(720)).pack(anchor="w", pady=(dp(6), dp(10)))

        row2 = tk.Frame(card2.body, bg=t.card)
        row2.pack(fill="x")
        Switch(row2, t, self.svc.autostart(), self._toggle_autostart).pack(side="left")
        tk.Label(row2, text="开机自动启动", bg=t.card, fg=t.text,
                 font=(FONT, 9)).pack(side="left", padx=(dp(10), 0))
        if not online:
            tk.Label(row2, text="（服务未运行，先启动后才能设置）", bg=t.card,
                     fg=t.text3, font=(FONT, 8)).pack(side="left", padx=(dp(6), 0))

        btns2 = tk.Frame(card2.body, bg=t.card)
        btns2.pack(anchor="w", pady=(dp(12), 0))
        FButton(btns2, t, "重启服务", self._restart_service, height=30,
                size=9).pack(side="left")
        FButton(btns2, t, "停止服务", self._stop_service, height=30,
                size=9).pack(side="left", padx=(dp(8), 0))
        FButton(btns2, t, "查看日志", self._open_logs, height=30,
                size=9).pack(side="left", padx=(dp(8), 0))

        card3 = Card(wrap, t, fill=t.card, radius=12, pad=(18))
        card3.pack(fill="x", pady=(dp(14), 0))
        tk.Label(card3.body, text="数据来源", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(anchor="w")
        running = self.hub.presence()
        tk.Label(card3.body,
                 text=f"已监听 {len([a for a in self.hub.agents if a.enabled])} 个智能体，"
                      f"当前有 {len(running)} 个正在运行。\n"
                      "所有数据都留在本机，只把状态摘要写给小屏。",
                 bg=t.card, fg=t.text2, font=(FONT, 9), justify="left").pack(anchor="w",
                                                                             pady=(dp(6), dp(10)))
        btns = tk.Frame(card3.body, bg=t.card)
        btns.pack(anchor="w")
        FButton(btns, t, "打开程序目录", self._open_dir, height=30, size=9).pack(side="left")
        FButton(btns, t, "清空当前会话", self._clear_sessions, height=30,
                size=9).pack(side="left", padx=(dp(8), 0))

        card4 = Card(wrap, t, fill=t.card, radius=12, pad=(18))
        card4.pack(fill="x", pady=(dp(14), 0))
        tk.Label(card4.body, text="关于", bg=t.card, fg=t.text,
                 font=(FONT, 11, "bold")).pack(anchor="w")
        tk.Label(card4.body,
                 text=f"{APP_NAME} v{APP_VER}    ·    独立运行，无需安装 Python\n"
                      "把 AI 智能体的实时状态放到桌面上的一小块屏幕。\n"
                      "等待确认时会全屏提醒，完成后自动回到安静状态。",
                 bg=t.card, fg=t.text2, font=(FONT, 9), justify="left").pack(anchor="w",
                                                                             pady=(dp(6), 0))

    # -- 交互 ----------------------------------------------------------
    def _toggle_theme(self):
        if self._resolve_dark():
            self.set_theme("light")
        else:
            self.set_theme("dark")

    def _open_dir(self):
        try:
            paths.open_path(HERE)
        except Exception:
            pass

    def _clear_sessions(self):
        self.store.reset()
        self._last_sig = None
        self._refresh(hard=True)

    def _open_add_dialog(self):
        AddAgentDialog(self)

    # -- 后台服务 ------------------------------------------------------
    def _toggle_autostart(self, value):
        if not self.svc.set_autostart(value):
            self._render_page()

    def _restart_service(self):
        import threading
        threading.Thread(target=self.svc.restart, daemon=True).start()
        self.after(900, self._render_page)

    def _stop_service(self):
        self.svc.shutdown()
        self.after(400, self._render_page)

    def _open_logs(self):
        p = paths.log_dir() / "service.log"
        try:
            paths.open_path(p)
        except Exception:
            pass

    # -- 数据刷新 ------------------------------------------------------
    def _poll(self):
        try:
            if not self.winfo_exists():
                return
            self._pulse = (time.time() * 2) % 2
            self.svc.refresh()
            self._refresh()
        except Exception:
            pass
        self.after(800, self._poll)

    def _refresh(self, hard=False):
        if not self.body.winfo_exists():
            return
        agents, _quota = self.store.snapshot()
        connected = self.link.state == "connected"
        sig = tuple((a["id"], a["status"], a["action"], a["meta"]) for a in agents),
        sig = (sig, connected, self.store.completed)

        # 侧栏状态
        t = self.theme
        online = self.svc.online
        starting = getattr(self.svc, "_ensuring", False)
        if not online:
            color = t.caution
            head = "后台服务启动中" if starting else "后台服务未运行"
            sub = "正在准备…" if starting else "到「设置」里可以重启"
        elif connected:
            color = t.success
            head = "设备已连接"
            sub = "自动同步中 · 关掉窗口也不停"
        elif self.link.state == "error":
            color = t.caution
            head = "设备未连接"
            sub = "请用 USB 连接小屏"
        else:
            color = t.text3
            head = "正在连接设备"
            sub = "正在识别设备…"
        try:
            self.lamp.itemconfigure(self.lamp_dot, fill=color)
            self.lbl_link.configure(text=head)
            self.lbl_link_sub.configure(text=sub)
        except Exception:
            pass

        if self.page == "overview":
            self._refresh_overview(agents, connected, sig, hard)
        elif self.page == "device":
            self._refresh_device(agents, connected)
        elif self.page == "album":
            self._refresh_device(agents, connected)

    def _dev_photo(self):
        """给小屏镜像用的照片：优先用应用目录里的副本（480×294，缩起来很快）。"""
        dev = self.svc.device or {}
        name = dev.get("photo") or ""
        if not name:
            return None
        return ((self.svc.album or {}).get("folder") or "", name,
                dev.get("photo_png") or "")

    def _refresh_overview(self, agents, connected, sig, hard):
        t = self.theme
        c = self.store.counts()
        try:
            self.stat_widgets["working"].configure(text=str(c["working"]))
            self.stat_widgets["needs_you"].configure(text=str(c["needs_you"]))
            self.stat_widgets["completed"].configure(text=str(self.store.completed))
            self.lbl_sessions.configure(text=f"{len(agents)} 个" if agents else "")
        except Exception:
            pass

        if hard or sig != self._last_sig:
            self._last_sig = sig
            self._render_agent_rows(agents)
            self._render_feed()

        # 设备预览：每帧都要画（时间会变）
        try:
            dev = self.svc.device or {}
            photo = self._dev_photo()
            self.dev_view.update_data(agents, connected, self._pulse,
                                      page=self.link.page,
                                      weather=self.svc.feeds.get("weather"),
                                      news=self.svc.feeds,
                                      notifs=self.store.notifications,
                                      photo=photo)
            self.badge_dev.set_text("已连接" if connected else "未连接",
                                    t.success if connected else t.text3)
            if connected:
                hint = f"正在同步 {len(agents)} 个会话"
            elif self.link.state == "error":
                hint = "没有检测到小屏，用 USB 线连上电脑即可。"
            else:
                hint = "正在识别设备…"
            self.lbl_dev_hint.configure(text=hint)
        except Exception:
            pass

    def _refresh_device(self, agents, connected):
        t = self.theme
        try:
            dev = self.svc.device or {}
            photo = self._dev_photo()
            self.dev_view.update_data(agents, connected, self._pulse,
                                      page=self.link.page,
                                      weather=self.svc.feeds.get("weather"),
                                      news=self.svc.feeds,
                                      notifs=self.store.notifications,
                                      photo=photo)
            self.badge_dev2.set_text("已连接" if connected else "未连接",
                                     t.success if connected else t.text3)
            if connected:
                txt = (f"设备在线，每秒同步一次。\n当前有 {len(agents)} 个会话，"
                       f"其中 {self.store.counts()['needs_you']} 个在等你。")
            else:
                txt = "设备离线。\n插上 USB 后会自动连接，无需任何设置。"
            self.dev_state_lbl.configure(text=txt)
            self._refresh_notices()
            dev = self.svc.device or {}
            try:
                self.spec_dev["序列号"].configure(text=dev.get("sn") or "—")
                self.spec_dev["固件"].configure(text=dev.get("fw") or "—")
                self.spec_dev["分区"].configure(text=dev.get("slot") or "—")
            except Exception:
                pass
        except Exception:
            pass

    def _render_agent_rows(self, agents):
        t = self.theme
        rows = self.agent_rows
        for w in rows.winfo_children():
            w.destroy()
        if not agents:
            self.empty_box = tk.Frame(rows, bg=t.card)
            self.empty_box.pack(fill="x")
            tk.Label(self.empty_box, text="还没有任何会话", bg=t.card, fg=t.text2,
                     font=(FONT, 11, "bold")).pack(pady=(dp(28), dp(4)))
            tk.Label(self.empty_box,
                     text="在任意 AI 编辑器里开始对话，这里会自动出现。\n"
                          "也可以到「智能体」里手动添加要监听的工具。",
                     bg=t.card, fg=t.text3, font=(FONT, 9), justify="center").pack()
            return

        for i, a in enumerate(agents):
            if i:
                Divider(rows, t).pack(fill="x", pady=dp(1))
            self._session_row(rows, a)

    def _session_row(self, parent, a):
        t = self.theme
        color = t.status_color(a["status"])
        row = tk.Frame(parent, bg=t.card)
        row.pack(fill="x", pady=dp(7))

        bar = tk.Canvas(row, width=dp(4), height=dp(34), bg=t.card,
                        highlightthickness=0, bd=0)
        bar.pack(side="left", padx=(0, dp(10)), pady=dp(2))
        rounded_rect(bar, 0, 0, dp(4), dp(34), dp(2), fill=color)

        Badge(row, t, STATUS_TEXT.get(a["status"], ""), color, size=8,
              height=20).pack(side="right", padx=(dp(8), 0))

        mid = tk.Frame(row, bg=t.card)
        mid.pack(side="left", fill="x", expand=True)

        line = tk.Frame(mid, bg=t.card)
        line.pack(fill="x")
        tk.Label(line, text=a["name"], bg=t.card, fg=t.text,
                 font=(FONT, 10, "bold")).pack(side="left")
        tk.Label(line, text=a["project"], bg=t.card, fg=t.text3,
                 font=(FONT, 8)).pack(side="left", padx=(dp(8), 0))
        if a["meta"]:
            tk.Label(line, text=a["meta"], bg=t.card, fg=t.text3,
                     font=(FONT, 8)).pack(side="right")

        act = a["action"] or "空闲"
        tk.Label(mid, text=act, bg=t.card, fg=t.text2, font=(FONT, 9),
                 anchor="w").pack(fill="x")

    def _render_feed(self):
        t = self.theme
        box = self.feed_box
        for w in box.winfo_children():
            w.destroy()
        items = list(self.store.history)[:5]
        if not items:
            tk.Label(box, text="暂无动态", bg=t.card, fg=t.text3,
                     font=(FONT, 9)).pack(anchor="w")
            return
        for it in items:
            row = tk.Frame(box, bg=t.card)
            row.pack(fill="x", pady=dp(3))
            tk.Label(row, text=time.strftime("%H:%M", time.localtime(it["t"])),
                     bg=t.card, fg=t.text3, font=("Consolas", 8)).pack(side="left")
            dot = tk.Canvas(row, width=dp(7), height=dp(7), bg=t.card,
                            highlightthickness=0, bd=0)
            dot.pack(side="left", padx=(dp(8), dp(6)), pady=dp(3))
            dot.create_oval(0, 0, dp(7), dp(7),
                            fill=t.status_color(it["status"]), outline="")
            tk.Label(row, text=f'{it["name"]} · {it["action"]}',
                     bg=t.card, fg=t.text2, font=(FONT, 9)).pack(side="left")
            tk.Label(row, text=it["project"], bg=t.card, fg=t.text3,
                     font=(FONT, 8)).pack(side="right")

    # -- 关闭 ----------------------------------------------------------
    def _save_cfg(self):
        self.cfg.update({
            "theme": self.theme_name,
            "page": self.page,
            "geometry": self.geometry(),
        })
        save_json(CFG_FILE, self.cfg)

    def _on_close(self):
        try:
            self._save_cfg()
        except Exception:
            pass
        self.destroy()


# ---------------------------------------------------------------- 添加智能体

class AddAgentDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.t = app.theme
        self.title("添加智能体")
        self.configure(bg=self.t.bg)
        self.resizable(False, False)
        self.transient(app)
        self.grab_set()
        self._platform = None
        self._build()
        self._center()

    def _center(self):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        x = self.app.winfo_rootx() + (self.app.winfo_width() - w) // 2
        y = self.app.winfo_rooty() + (self.app.winfo_height() - h) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _build(self):
        t = self.t
        pad = dp(20)
        wrap = tk.Frame(self, bg=t.bg)
        wrap.pack(fill="both", expand=True, padx=pad, pady=pad)

        tk.Label(wrap, text="添加智能体", bg=t.bg, fg=t.text,
                 font=(FONT, 14, "bold")).pack(anchor="w")
        tk.Label(wrap, text="选择要监听的 AI 工具，会自动读到它的会话状态。",
                 bg=t.bg, fg=t.text3, font=(FONT, 9)).pack(anchor="w", pady=(dp(2), dp(12)))

        grid = tk.Frame(wrap, bg=t.bg)
        grid.pack(fill="x")
        self._btns = {}
        items = [(k, v["label"]) for k, v in agent_hub.CATALOG.items()]
        for i, (key, label) in enumerate(items):
            b = FButton(grid, t, label, lambda k=key: self._pick(k),
                        variant="standard", height=34, width=dp(104), size=9)
            b.grid(row=i // 3, column=i % 3, padx=(0, dp(6)), pady=(0, dp(6)), sticky="w")
            self._btns[key] = b

        form = tk.Frame(wrap, bg=t.bg)
        form.pack(fill="x", pady=(dp(10), 0))

        tk.Label(form, text="名称", bg=t.bg, fg=t.text2, font=(FONT, 9)).pack(anchor="w")
        self.name_var = tk.StringVar()
        self.name_entry = self._entry(form, self.name_var)
        self.name_entry.pack(fill="x", pady=(dp(4), dp(10)))

        tk.Label(form, text="会话目录", bg=t.bg, fg=t.text2, font=(FONT, 9)).pack(anchor="w")
        prow = tk.Frame(form, bg=t.bg)
        prow.pack(fill="x", pady=(dp(4), 0))
        self.path_var = tk.StringVar()
        self.path_entry = self._entry(prow, self.path_var)
        self.path_entry.pack(side="left", fill="x", expand=True)
        FButton(prow, t, "浏览", self._browse, height=30, size=9).pack(side="left",
                                                                      padx=(dp(6), 0))

        self.lbl_hint = tk.Label(wrap, text="", bg=t.bg, fg=t.text3, font=(FONT, 8),
                                 wraplength=dp(430), justify="left", anchor="w")
        self.lbl_hint.pack(fill="x", pady=(dp(8), 0))

        foot = tk.Frame(wrap, bg=t.bg)
        foot.pack(fill="x", pady=(dp(18), 0))
        FButton(foot, t, "添加", self._save, variant="accent", height=32,
                width=dp(88)).pack(side="right")
        FButton(foot, t, "取消", self.destroy, variant="subtle", height=32,
                width=dp(72)).pack(side="right", padx=(0, dp(8)))

        self._pick("codex" if (Path.home() / ".codex").exists() else next(iter(agent_hub.CATALOG)))

    def _entry(self, parent, var):
        t = self.t
        return tk.Entry(parent, textvariable=var, bg=t.card_alt, fg=t.text,
                        insertbackground=t.text, relief="flat", font=(FONT, 9),
                        highlightthickness=1, highlightbackground=t.border,
                        highlightcolor=t.accent)

    def _pick(self, key):
        self._platform = key
        meta = agent_hub.CATALOG[key]
        for k, b in self._btns.items():
            b.variant = "accent" if k == key else "standard"
            b._draw()
        self.name_var.set(meta["label"])
        path = ""
        for d in meta["dirs"]:
            if Path(d).exists():
                path = str(d)
                break
        if not path and meta["dirs"]:
            path = str(meta["dirs"][0])
        self.path_var.set(path)
        self.lbl_hint.configure(
            text="填写该工具存放会话文件（*.jsonl）的目录；不确定时保持默认即可。"
            if key != "custom" else
            "自定义：指向任意包含 *.jsonl 会话文件的目录。")

    def _browse(self):
        d = filedialog.askdirectory(parent=self, title="选择会话目录",
                                    initialdir=self.path_var.get() or str(Path.home()))
        if d:
            self.path_var.set(d)

    def _save(self):
        name = self.name_var.get().strip() or "Agent"
        path = self.path_var.get().strip()
        if not path:
            self.lbl_hint.configure(text="请先选择会话目录。", fg=self.t.critical)
            return
        if not Path(path).exists():
            self.lbl_hint.configure(text="这个目录不存在，请重新选择。", fg=self.t.critical)
            return
        self.app.hub.add(self._platform, name, path, True)
        self.app._agent_sig = None
        self.destroy()
        if self.app.page == "agents":
            self.app._render_page()


# ---------------------------------------------------------------- 入口

ICONS = "Segoe UI Symbol"


class NotifDialog(tk.Toplevel):
    """Windows 通知列表。"""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.t = app.theme
        self.title("Windows 通知")
        self.configure(bg=self.t.bg)
        self.resizable(False, False)
        self.transient(app)
        self.geometry(f"{dp(620)}x{dp(600)}")
        self._build()
        self._load()
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._center)

    def _build(self):
        t = self.t
        wrap = tk.Frame(self, bg=t.bg)
        wrap.pack(fill="both", expand=True, padx=dp(20), pady=dp(18))

        head = tk.Frame(wrap, bg=t.bg)
        head.pack(fill="x")
        tk.Label(head, text="系统通知", bg=t.bg, fg=t.text,
                 font=(FONT, 14, "bold")).pack(side="left")
        self.badge = Badge(head, t, "", t.text3)
        self.badge.pack(side="right")
        tk.Label(wrap, text=notify_center.hint(),
                 bg=t.bg, fg=t.text3, font=(FONT, 9),
                 wraplength=dp(620), justify="left").pack(anchor="w",
                                                          pady=(dp(2), dp(10)))

        self.area = ScrollArea(wrap, t, bg=t.bg)
        self.area.pack(fill="both", expand=True)

        foot = tk.Frame(wrap, bg=t.bg)
        foot.pack(fill="x", pady=(dp(12), 0))
        FButton(foot, t, "刷新", self._load, height=30, size=9).pack(side="left")
        FButton(foot, t, "全部标为已读", self._read_all,
                height=30, size=9).pack(side="left", padx=(dp(8), 0))
        FButton(foot, t, "清空列表", self._clear,
                height=30, size=9).pack(side="left", padx=(dp(8), 0))
        FButton(foot, t, "关闭", self.destroy, variant="subtle",
                height=30, size=9).pack(side="right")

    def _center(self):
        try:
            self.update_idletasks()
            x = self.app.winfo_rootx() + (self.app.winfo_width() - self.winfo_width()) // 2
            y = self.app.winfo_rooty() + (self.app.winfo_height() - self.winfo_height()) // 2
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass

    def _load(self):
        t = self.t
        try:
            self.app.svc.refresh()
        except Exception:
            pass
        n = self.app.svc.notifications or {}
        items = n.get("items") or []
        self.badge.set_text(f"共 {int(n.get('count') or 0)} 条",
                            t.success if n.get("ok") else t.text3)

        for w in self.area.inner.winfo_children():
            w.destroy()

        if not items:
            box = tk.Frame(self.area.inner, bg=t.bg)
            box.pack(fill="x", pady=dp(60))
            tk.Label(box, text="还没有收到通知" if n.get("ok") else "暂时读不到通知中心",
                     bg=t.bg, fg=t.text2, font=(FONT, 11, "bold")).pack()
            hint = ("等电脑上弹出提醒后，这里和小屏都会同步出现。"
                    if n.get("ok") else
                    "后台服务正在重试，稍后点「刷新」。")
            tk.Label(box, text=hint, bg=t.bg, fg=t.text3,
                     font=(FONT, 9)).pack(pady=(dp(6), 0))
            return

        read_ts = float(n.get("read_ts") or 0)
        for it in items:
            fresh = float(it.get("ts") or 0) > read_ts
            card = Card(self.area.inner, t, fill=t.card, radius=10, pad=14)
            card.pack(fill="x", pady=(0, dp(8)), padx=dp(2))
            top = tk.Frame(card.body, bg=t.card)
            top.pack(fill="x")
            tk.Label(top, text=("● " if fresh else "") + (it.get("app") or "Windows"),
                     bg=t.card, fg=t.caution if fresh else t.text,
                     font=(FONT, 10, "bold")).pack(side="left")
            tk.Label(top, text=ago(it.get("ts")), bg=t.card, fg=t.text3,
                     font=(FONT, 8)).pack(side="right")
            title = it.get("title") or ""
            body = it.get("body") or ""
            if title.strip().lower() == (it.get("app") or "").strip().lower():
                title = ""      # 标题就是应用名，别重复显示
            if title:
                tk.Label(card.body, text=title, bg=t.card,
                         fg=t.text if fresh else t.text2,
                         font=(FONT, 9), anchor="w", justify="left",
                         wraplength=dp(520)).pack(fill="x", pady=(dp(4), 0))
            if body:
                tk.Label(card.body, text=body, bg=t.card, fg=t.text3,
                         font=(FONT, 9), anchor="w", justify="left",
                         wraplength=dp(520)).pack(fill="x", pady=(dp(2), 0))

    def _read_all(self):
        self.app.svc.mark_notifications_read()
        self._load()

    def _clear(self):
        self.app.svc.clear_notifications()
        self._load()


def main():
    global ICONS
    if sys.platform == "win32":
        try:
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    paths.migrate("app.json", "agents.json")
    ICONS = icon_font()
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
