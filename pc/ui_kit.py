#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fluent 风格的 tkinter 小组件（无第三方 UI 依赖）。

只做界面：主题配色、圆角卡片、按钮、开关、分段控件、滚动区、状态徽标。
"""

import sys
import tkinter as tk
import tkinter.font as tkfont

import ui_fonts

FONT_FAMILY = ui_fonts.family()
FONT_LATIN = ui_fonts.display()


def dp(v):
    """逻辑像素 -> 实际像素（跟随系统缩放）。

    各平台 Tk 的 scaling 基准不同（mac 视网膜屏是 2.0，Windows 100% 是 1.3333），
    直接除 1.3333 会让 mac 上的界面整体放大 1.5 倍。
    """
    try:
        root = tk._default_root
        if root is not None:
            return max(1, int(round(v * float(root.tk.call("tk", "scaling"))
                                     / ui_fonts.DP_BASE)))
    except Exception:
        pass
    return int(v)


def font(size=10, weight="normal", family=None):
    return (family or FONT_FAMILY, size, weight)


def parent_bg(widget, fallback):
    """取父容器背景色：让圆角/圆形控件的边角不露馅。"""
    try:
        bg = widget.cget("bg")
        if bg:
            return bg
    except Exception:
        pass
    return fallback


# ---------------------------------------------------------------- 主题

class Theme:
    def __init__(self, dark=False):
        self.dark = dark
        if dark:
            self.bg        = "#1B1B1B"
            self.layer     = "#232323"
            self.card      = "#2B2B2B"
            self.card_alt  = "#323232"
            self.hover     = "#3A3A3A"
            self.press     = "#404040"
            self.border    = "#3D3D3D"
            self.divider   = "#383838"
            self.text      = "#F5F5F5"
            self.text2     = "#C8C8C8"
            self.text3     = "#909090"
            self.accent    = "#4CC2FF"
            self.accent_h  = "#63CBFB"
            self.accent_p  = "#3AA9E0"
            self.on_accent = "#00243D"
            self.success   = "#6CCB5F"
            self.caution   = "#F7D14A"
            self.critical  = "#FF8A8A"
            self.done      = "#A9B6FF"
            self.screen    = "#0B0F16"
            self.mask      = "#1B1B1B"
        else:
            self.bg        = "#F3F3F3"
            self.layer     = "#FAFAFA"
            self.card      = "#FFFFFF"
            self.card_alt  = "#F7F7F8"
            self.hover     = "#F0F0F0"
            self.press     = "#E6E6E6"
            self.border    = "#E3E3E3"
            self.divider   = "#EDEDED"
            self.text      = "#1B1B1B"
            self.text2     = "#5C5C5C"
            self.text3     = "#8A8A8A"
            self.accent    = "#0F6CBD"
            self.accent_h  = "#115EA3"
            self.accent_p  = "#0C3B5E"
            self.on_accent = "#FFFFFF"
            self.success   = "#0F7B0F"
            self.caution   = "#9D5D00"
            self.critical  = "#C42B1C"
            self.done      = "#4F52B2"
            self.screen    = "#0B0F16"
            self.mask      = "#FFFFFF"

    def status_color(self, status):
        return {
            "working": self.success,
            "needs_you": self.caution,
            "error": self.critical,
            "done": self.done,
            "idle": self.text3,
        }.get(status, self.text3)

    def status_soft(self, status):
        """状态色的浅底（用于徽标背景）。"""
        base = self.status_color(status)
        return _blend(base, self.card, 0.14 if not self.dark else 0.22)


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(v))) for v in rgb)


def _blend(c1, c2, k):
    a, b = _rgb(c1), _rgb(c2)
    return _hex([a[i] * k + b[i] * (1 - k) for i in range(3)])


# ---------------------------------------------------------------- 绘图

def rounded_rect(cv, x0, y0, x1, y1, r, fill="", outline="", width=1, tags=""):
    """平滑圆角矩形（单个 canvas item，支持描边）。"""
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
        x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
        x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]
    return cv.create_polygon(pts, smooth=True, splinesteps=24,
                             fill=fill or "", outline=outline or "",
                             width=width, tags=tags)


def text_width(fnt, s):
    return tkfont.Font(font=fnt).measure(s or "")


# ---------------------------------------------------------------- 卡片

class Card(tk.Frame):
    """圆角卡片；内容放到 .body 里。"""

    def __init__(self, parent, theme, fill=None, radius=12, pad=0,
                 border=True, outer=None):
        outer = outer or parent_bg(parent, theme.bg)
        super().__init__(parent, bg=outer, highlightthickness=0, bd=0)
        self.theme = theme
        self.fill = fill or theme.card
        self.radius = dp(radius)
        self.pad = dp(pad)
        self.border = border
        self.outer = outer

        self.canvas = tk.Canvas(self, bg=outer, highlightthickness=0, bd=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=self.fill)
        self.body.pack(fill="both", expand=True, padx=self.pad, pady=self.pad)
        self.bind("<Configure>", self._on_resize)

    def set_fill(self, color):
        self.fill = color
        self.body.configure(bg=color)
        self._draw(self.winfo_width(), self.winfo_height())

    def _on_resize(self, e):
        self._draw(e.width, e.height)

    def _draw(self, w, h):
        if w <= 1 or h <= 1:
            return
        self.canvas.delete("card")
        rounded_rect(self.canvas, 1, 1, w - 1, h - 1, self.radius,
                     fill=self.fill,
                     outline=self.theme.border if self.border else "",
                     width=1, tags="card")


class Divider(tk.Frame):
    def __init__(self, parent, theme, pad=0):
        super().__init__(parent, bg=theme.divider, height=1)
        self.pack_propagate(False)


# ---------------------------------------------------------------- 按钮

class FButton(tk.Canvas):
    """Fluent 按钮：accent / standard / subtle / danger。"""

    def __init__(self, parent, theme, text, command=None, variant="standard",
                 icon=None, height=32, width=None, size=10, bold=False,
                 radius=6, padx=14):
        self.theme = theme
        self.variant = variant
        self.text = text
        self.icon = icon
        self._cmd = command
        self._h = dp(height)
        self._r = dp(radius)
        self._padx = dp(padx)
        self._font = font(size, "bold" if bold else "normal")
        self._state = "normal"
        self._enabled = True

        tw = text_width(self._font, f"{icon or ''} {text}".strip())
        w = width or (tw + self._padx * 2)
        self._bg = parent_bg(parent, theme.bg)
        super().__init__(parent, width=w, height=self._h,
                         bg=self._bg, highlightthickness=0, bd=0, cursor="hand2")
        self._hover = False
        self._press = False
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_down)
        self.bind("<ButtonRelease-1>", self._on_up)
        self._draw()

    def set_bg(self, color):
        self.configure(bg=color)
        self._draw()

    def _colors(self):
        t = self.theme
        if not self._enabled:
            return _blend(t.text, t.card, 0.35), _blend(t.text, t.card, 0.35), ""
        if self.variant == "accent":
            bg = t.accent_p if self._press else (t.accent_h if self._hover else t.accent)
            return bg, t.on_accent, ""
        if self.variant == "danger":
            bg = _blend(t.critical, t.card, 1.0 if not self._hover else 0.88)
            return bg, "#FFFFFF" if not self.theme.dark else "#2A0A08", ""
        if self.variant == "subtle":
            bg = t.press if self._press else (t.hover if self._hover else t.card)
            return bg, t.text, ""
        bg = t.press if self._press else (t.hover if self._hover else t.card)
        return bg, t.text, t.border

    def _draw(self):
        self.delete("all")
        w, h = int(self["width"]), self._h
        bg, fg, bd = self._colors()
        rounded_rect(self, 1, 1, w - 1, h - 1, self._r, fill=bg,
                     outline=bd, width=1)
        label = f"{self.icon}  {self.text}" if self.icon else self.text
        self.create_text(w / 2, h / 2 + 1, text=label, fill=fg, font=self._font)

    def _on_enter(self, _):
        self._hover = True
        self._draw()

    def _on_leave(self, _):
        self._hover = False
        self._press = False
        self._draw()

    def _on_down(self, _):
        if not self._enabled:
            return
        self._press = True
        self._draw()

    def _on_up(self, _):
        if not self._enabled:
            return
        was = self._press
        self._press = False
        self._draw()
        if was and self._cmd:
            self._cmd()

    def set_enabled(self, on):
        self._enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self._draw()


class IconButton(tk.Canvas):
    def __init__(self, parent, theme, glyph, command=None, size=34, tip=""):
        self.theme = theme
        self.glyph = glyph
        self._cmd = command
        self._s = dp(size)
        self._hover = self._press = False
        self._bgp = parent_bg(parent, theme.bg)
        super().__init__(parent, width=self._s, height=self._s, bg=self._bgp,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Enter>", lambda e: (setattr(self, "_hover", True), self._draw()))
        self.bind("<Leave>", lambda e: (setattr(self, "_hover", False),
                                        setattr(self, "_press", False), self._draw()))
        self.bind("<Button-1>", lambda e: (setattr(self, "_press", True), self._draw()))
        self.bind("<ButtonRelease-1>", self._up)
        self._draw()

    def set_bg(self, color):
        self.configure(bg=color)
        self._draw()

    def _draw(self):
        self.delete("all")
        s = self._s
        t = self.theme
        if self._press:
            bg = t.press
        elif self._hover:
            bg = t.hover
        else:
            bg = self["bg"]
        rounded_rect(self, 1, 1, s - 1, s - 1, dp(6), fill=bg)
        self.create_text(s / 2, s / 2 + 1, text=self.glyph,
                         fill=t.text2 if not self._hover else t.text,
                         font=font(11))

    def _up(self, _):
        if self._press and self._cmd:
            self._press = False
            self._draw()
            self._cmd()
        self._press = False
        self._draw()


# ---------------------------------------------------------------- 开关

class Switch(tk.Canvas):
    def __init__(self, parent, theme, value=False, command=None, width=40, height=20):
        self.theme = theme
        self.value = bool(value)
        self._cmd = command
        self._bw = dp(width)
        self._bh = dp(height)
        self._pos = 1.0 if self.value else 0.0
        self._bgp = parent_bg(parent, theme.card)
        super().__init__(parent, width=self._bw, height=self._bh, bg=self._bgp,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Button-1>", self._toggle)
        self._draw()

    def set_bg(self, color):
        self.configure(bg=color)
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self._bw, self._bh
        t = self.theme
        track = t.accent if self.value else (_blend(t.text, t.card, 0.28) if not t.dark
                                             else "#5A5A5A")
        rounded_rect(self, 1, h / 2 - dp(9), w - 1, h / 2 + dp(9), dp(9), fill=track)
        r = dp(6)
        knob_x = (h / 2) + (w - h) * self._pos
        self.create_oval(knob_x - r, h / 2 - r, knob_x + r, h / 2 + r,
                         fill=t.on_accent if self.value else ("#FFFFFF" if not t.dark else "#D6D6D6"),
                         outline="")

    def _animate(self, target):
        step = 0.18
        if abs(self._pos - target) <= step:
            self._pos = target
            self._draw()
            return
        self._pos += step if target > self._pos else -step
        self._draw()
        self.after(12, lambda: self._animate(target))

    def _toggle(self, _):
        self.value = not self.value
        self._animate(1.0 if self.value else 0.0)
        if self._cmd:
            self._cmd(self.value)


# ---------------------------------------------------------------- 分段控件

class Segmented(tk.Canvas):
    def __init__(self, parent, theme, options, value=0, command=None,
                 height=30, min_width=64, size=9):
        self.theme = theme
        self.options = options
        self.value = value
        self._cmd = command
        self._font = font(size)
        self._h = dp(height)
        widths = [max(dp(min_width), text_width(self._font, o) + dp(26)) for o in options]
        self._seg_w = widths
        total = sum(widths) + dp(4)
        self._bgp = parent_bg(parent, theme.card)
        super().__init__(parent, width=total, height=self._h, bg=self._bgp,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Button-1>", self._click)
        self._draw()

    def set_bg(self, color):
        self.configure(bg=color)
        self._draw()

    def _draw(self):
        self.delete("all")
        t = self.theme
        h = self._h
        w = sum(self._seg_w) + dp(4)
        rounded_rect(self, 1, 1, w - 1, h - 1, dp(7), fill=t.card_alt, outline=t.border)
        x = dp(2)
        for i, (label, sw) in enumerate(zip(self.options, self._seg_w)):
            if i == self.value:
                rounded_rect(self, x, dp(2), x + sw, h - dp(2), dp(6),
                             fill=t.card if not t.dark else "#3A3A3A", outline="")
                fg = t.text
            else:
                fg = t.text2
            self.create_text(x + sw / 2, h / 2 + 1, text=label, fill=fg, font=self._font)
            x += sw

    def _click(self, e):
        x = e.x - dp(2)
        acc = 0
        for i, sw in enumerate(self._seg_w):
            if acc <= x < acc + sw:
                if i != self.value:
                    self.value = i
                    self._draw()
                    if self._cmd:
                        self._cmd(i)
                return
            acc += sw

    def set_value(self, v):
        self.value = v
        self._draw()


# ---------------------------------------------------------------- 输入框

class Field(tk.Canvas):
    """圆角单行输入框（Fluent 风格的 Entry 外壳）。"""

    def __init__(self, parent, theme, value="", width=150, height=30,
                 size=9, placeholder="", command=None):
        self.theme = theme
        self._fw = dp(width)
        self._fh = dp(height)
        self._ph = placeholder
        self._cmd = command
        self._focus = False
        self._enabled = True
        self._bgp = parent_bg(parent, theme.card)
        super().__init__(parent, width=self._fw, height=self._fh, bg=self._bgp,
                         highlightthickness=0, bd=0)
        self.entry = tk.Entry(self, bg=theme.card_alt, fg=theme.text,
                              insertbackground=theme.text, relief="flat", bd=0,
                              highlightthickness=0, font=font(size),
                              disabledbackground=theme.card_alt,
                              disabledforeground=theme.text3)
        self._fwin = self.create_window(dp(10), self._fh / 2, anchor="w",
                                       window=self.entry,
                                       width=max(10, self._fw - dp(20)),
                                       height=max(10, self._fh - dp(12)))
        self._ph_on = False
        if value:
            self.entry.insert(0, value)
        elif placeholder:
            self._show_ph()
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.entry.bind("<Return>", self._on_return)
        self.entry.bind("<Button-1>", lambda e: self.entry.focus_set(), add="+")
        self.bind("<Button-1>", lambda e: self.entry.focus_set() if self._enabled else None)
        self._draw()

    # -- 占位提示 ------------------------------------------------------
    def _show_ph(self):
        if not self._ph or self.entry.get():
            return
        self._ph_on = True
        self.entry.configure(fg=self.theme.text3)
        self.entry.insert(0, self._ph)

    def _clear_ph(self):
        if self._ph_on:
            self._ph_on = False
            self.entry.delete(0, "end")
            self.entry.configure(fg=self.theme.text)

    # -- 值 ------------------------------------------------------------
    def get(self):
        return "" if self._ph_on else self.entry.get().strip()

    def set(self, value):
        self._clear_ph()
        self.entry.delete(0, "end")
        if value not in (None, ""):
            self.entry.insert(0, str(value))
        elif self._ph:
            self._show_ph()

    def set_enabled(self, on):
        self._enabled = bool(on)
        self.entry.configure(state="normal" if on else "disabled")
        self._draw()

    # -- 绘制 ----------------------------------------------------------
    def _draw(self):
        self.delete("box")
        t = self.theme
        fill = t.card_alt if self._enabled else t.card
        edge = t.accent if self._focus else t.border
        rounded_rect(self, 0.5, 0.5, self._fw - 0.5, self._fh - 0.5, dp(6),
                     fill=fill, outline=edge, width=1, tags="box")
        self.tag_lower("box")
        self.entry.configure(bg=fill,
                             fg=(t.text if self._enabled else t.text3)
                             if not self._ph_on else t.text3)

    def _on_focus_in(self, _):
        self._focus = True
        self._clear_ph()
        self._draw()

    def _on_focus_out(self, _):
        self._focus = False
        self._show_ph()
        self._draw()

    def _on_return(self, _):
        if self._cmd:
            self._cmd(self.get())
        self.entry.selection_clear()


# ---------------------------------------------------------------- 下拉选择

class Select(tk.Canvas):
    """点开是原生菜单的下拉框，样式跟主题走。"""

    def __init__(self, parent, theme, options, value=None, command=None,
                 width=150, height=30, size=9):
        self.theme = theme
        self.options = [str(o) for o in options]
        self.value = value if value is not None else (self.options[0] if self.options else "")
        self._cmd = command
        self._fw = dp(width)
        self._fh = dp(height)
        self._font = font(size)
        self._fhover = False
        self._bgp = parent_bg(parent, theme.card)
        super().__init__(parent, width=self._fw, height=self._fh, bg=self._bgp,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Enter>", lambda e: (setattr(self, "_hover", True), self._draw()))
        self.bind("<Leave>", lambda e: (setattr(self, "_hover", False), self._draw()))
        self.bind("<Button-1>", self._open)
        self._draw()

    def get(self):
        return self.value

    def set(self, value):
        if value in self.options:
            self.value = value
        elif value:
            self.options.append(str(value))
            self.value = str(value)
        self._draw()

    def _draw(self):
        self.delete("all")
        t = self.theme
        rounded_rect(self, 0.5, 0.5, self._fw - 0.5, self._fh - 0.5, dp(6),
                     fill=t.hover if self._fhover else t.card_alt,
                     outline=t.border, width=1)
        label = ellipsize_text(self._font, self.value, self._fw - dp(34))
        self.create_text(dp(10), self._fh / 2 + 1, anchor="w", text=label,
                         fill=t.text, font=self._font)
        cx, cy = self._fw - dp(14), self._fh / 2 - dp(1)
        self.create_line(cx - dp(4), cy, cx, cy + dp(4), fill=t.text2, width=dp(1.4))
        self.create_line(cx, cy + dp(4), cx + dp(4), cy, fill=t.text2, width=dp(1.4))

    def _open(self, _):
        if not self.options:
            return
        t = self.theme
        menu = tk.Menu(self, tearoff=0, bg=t.card, fg=t.text, bd=0,
                       activebackground=t.hover, activeforeground=t.text,
                       font=self._font, relief="flat")
        for opt in self.options:
            menu.add_command(label=opt,
                             command=lambda o=opt: self._pick(o))
        try:
            menu.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self._fh + dp(2))
        finally:
            menu.grab_release()

    def _pick(self, value):
        if value == self.value:
            return
        self.value = value
        self._draw()
        if self._cmd:
            self._cmd(value)


def ellipsize_text(fnt, text, width):
    """按像素宽度截断，超了补省略号。"""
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


# ---------------------------------------------------------------- 滚动区

class ScrollArea(tk.Frame):
    """无边框滚动容器；内容放 .inner。"""

    def __init__(self, parent, theme, bg=None):
        self.theme = theme
        self.bg = bg or theme.bg
        super().__init__(parent, bg=self.bg)
        self.canvas = tk.Canvas(self, bg=self.bg, highlightthickness=0, bd=0,
                                width=1, height=1)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=self.bg)
        self._win = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_inner(self, _):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, e):
        self.canvas.itemconfigure(self._win, width=e.width)

    def _bind_wheel(self, _):
        self.canvas.bind_all("<MouseWheel>", self._wheel)
        self.canvas.bind_all("<Button-4>", self._wheel)   # Linux 上滚
        self.canvas.bind_all("<Button-5>", self._wheel)   # Linux 下滚

    def _unbind_wheel(self, _):
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.unbind_all(seq)

    def _wheel(self, e):
        """三种平台的滚轮事件数值规则都不一样，这里统一成「行」。"""
        try:
            num = getattr(e, "num", None)
            if num in (4, 5):
                step = -3 if num == 4 else 3
            else:
                d = getattr(e, "delta", 0)
                if sys.platform == "darwin":
                    step = -int(d) * 2          # mac 每格只有 ±1
                else:
                    step = int(-d / 120) or (-1 if d > 0 else 1)
            self.canvas.yview_scroll(step, "units")
        except Exception:
            pass

    def to_bottom(self):
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(1.0)

    def to_top(self):
        self.canvas.yview_moveto(0.0)


# ---------------------------------------------------------------- 徽标

class Badge(tk.Canvas):
    def __init__(self, parent, theme, text, color=None, bg=None, size=9, bold=False,
                 padx=8, height=22):
        self.theme = theme
        self.text = text
        self.color = color or theme.text2
        self._bg = bg
        self._font = font(size, "bold" if bold else "normal")
        w = text_width(self._font, text) + dp(padx) * 2
        h = dp(height)
        self._bgp = parent_bg(parent, theme.card)
        super().__init__(parent, width=w, height=h, bg=self._bgp,
                         highlightthickness=0, bd=0)
        self._bw, self._bh = w, h
        self._draw()

    def set_bg(self, color):
        self.configure(bg=color)
        self._bgp = color
        self._draw()

    def set_text(self, text, color=None):
        if color:
            self.color = color
        self.text = text
        self._bw = text_width(self._font, text) + dp(16)
        self.configure(width=self._bw)
        self._draw()

    def _draw(self):
        self.delete("all")
        bg = self._bg or _blend(self.color, self._bgp, 0.14 if not self.theme.dark else 0.2)
        rounded_rect(self, 0, 0, self._bw, self._bh, self._bh / 2, fill=bg)
        self.create_text(self._bw / 2, self._bh / 2 + 1, text=self.text,
                         fill=self.color, font=self._font)
