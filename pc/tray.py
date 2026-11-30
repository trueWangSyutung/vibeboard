#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系统托盘图标（属于后台服务）。

托盘是「常驻」的那张脸：一个小屏图标 + 右键菜单，
可以打开面板、重连设备、切开机自启、退出服务。
"""

import logging
import threading

from PIL import Image, ImageDraw

log = logging.getLogger("vibe")

DOT = {
    "ok": (0x22, 0xC5, 0x5E, 255),
    "warn": (0xF5, 0x9E, 0x0B, 255),
    "error": (0xEF, 0x44, 0x44, 255),
    "idle": (0x94, 0xA3, 0xB8, 255),
}


def _image(kind):
    S = 128
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.24), fill=(15, 108, 189, 255))
    # 屏幕
    d.rounded_rectangle([int(S * 0.21), int(S * 0.25), int(S * 0.79), int(S * 0.665)],
                        radius=int(S * 0.085), outline=(255, 255, 255, 255),
                        width=max(2, int(S * 0.055)))
    # 两条状态线
    d.rounded_rectangle([int(S * 0.30), int(S * 0.365), int(S * 0.635), int(S * 0.435)],
                        radius=int(S * 0.035), fill=(255, 255, 255, 255))
    d.rounded_rectangle([int(S * 0.30), int(S * 0.495), int(S * 0.52), int(S * 0.565)],
                        radius=int(S * 0.035), fill=(255, 255, 255, 175))
    # 状态点
    r = int(S * 0.165)
    cx, cy = int(S * 0.805), int(S * 0.80)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=DOT.get(kind, DOT["idle"]),
              outline=(255, 255, 255, 255), width=int(S * 0.05))
    return img.resize((64, 64), Image.LANCZOS)


class Tray:

    def __init__(self, service):
        self.svc = service
        self.icon = None
        self.ready = False
        self._sig = None
        self._images = {}

    # -- 生命周期 ------------------------------------------------------
    def start(self):
        try:
            import pystray
        except Exception as e:
            log.warning("没有托盘组件，跳过系统托盘：%s", e)
            return False
        try:
            self._pystray = pystray
            menu = pystray.Menu(
                pystray.MenuItem("打开面板", self._wrap(self.svc.open_panel), default=True),
                pystray.MenuItem(lambda i: self._summary(), None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(lambda i: self._notif_label(), None, enabled=False),
                pystray.MenuItem("全部通知标为已读", self._wrap(self._read_notifications)),
                pystray.MenuItem("重新检测设备", self._wrap(self.svc.reconnect)),
                pystray.MenuItem("开机自动启动",
                                 self._wrap(self._toggle_autostart),
                                 checked=lambda i: self._autostart()),
                pystray.MenuItem("查看日志", self._wrap(self.svc.open_log)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出 VibeBoard", self._wrap(self._quit)),
            )
            self.icon = pystray.Icon("VibeBoard", self._img("idle"), "VibeBoard", menu)
            self.icon.run_detached()
            self.ready = True
            log.info("托盘图标已就绪")
            threading.Thread(target=self._loop, name="tray", daemon=True).start()
            return True
        except Exception:
            log.exception("托盘启动失败")
            return False

    def stop(self):
        try:
            if self.icon:
                self.icon.stop()
        except Exception:
            pass
        self.ready = False

    # -- 状态 ----------------------------------------------------------
    def _img(self, kind):
        if kind not in self._images:
            self._images[kind] = _image(kind)
        return self._images[kind]

    def _notif_label(self):
        try:
            n = self.svc.notify.state(limit=1)
            unread = int(n.get("unread") or 0)
            return (f"通知：{int(n.get('count') or 0)} 条"
                    + (f"（{unread} 条未读）" if unread else ""))
        except Exception:
            return "通知：—"

    def _read_notifications(self):
        try:
            self.svc.notify.mark_read()
            self.icon.update_menu()
        except Exception:
            log.exception("标记通知已读失败")

    def _autostart(self):
        try:
            return self.svc.autostart()
        except Exception:
            return False

    def _kind(self, counts):
        if counts.get("needs_you"):
            return "warn"
        if self.svc.link.state == "connected":
            return "ok"
        if self.svc.link.state == "error":
            return "error"
        return "idle"

    def _summary(self):
        c = self.svc.store.counts()
        dev = {"connected": "设备已连接", "error": "设备未连接"}.get(self.svc.link.state,
                                                                 "正在连接设备")
        parts = [dev]
        if c.get("working"):
            parts.append(f"{c['working']} 个运行中")
        if c.get("needs_you"):
            parts.append(f"{c['needs_you']} 个等你确认")
        return " · ".join(parts)

    def _loop(self):
        while self.ready:
            try:
                self.refresh()
            except Exception:
                log.debug("托盘刷新失败", exc_info=True)
            threading.Event().wait(2.0)

    def refresh(self):
        if not self.ready:
            return
        counts = self.svc.store.counts()
        kind = self._kind(counts)
        try:
            n = self.svc.notify.state(limit=1)
            notif_sig = (n.get("count"), n.get("unread"))
        except Exception:
            notif_sig = (0, 0)
        sig = (kind, counts.get("working"), counts.get("needs_you"),
               self.svc.link.state, self._autostart(), notif_sig)
        if sig == self._sig:
            return
        old_kind = (self._sig or (None,))[0]
        self._sig = sig
        try:
            if kind != old_kind:
                self.icon.icon = self._img(kind)
        except Exception:
            pass
        try:
            self.icon.title = f"VibeBoard · {self._summary()[:100]}"
        except Exception:
            pass
        try:
            self.icon.update_menu()
        except Exception:
            pass

    # -- 动作 ----------------------------------------------------------
    def _wrap(self, fn):
        def call(icon=None, item=None):
            try:
                fn()
            except Exception:
                log.exception("托盘操作失败")
        return call

    def _toggle_autostart(self):
        import vibe_service
        on = not self._autostart()
        vibe_service.set_autostart(on)
        self.svc.invalidate_autostart()
        self._sig = None
        self.refresh()

    def _quit(self):
        log.info("托盘请求退出")
        self.svc.request_stop()
