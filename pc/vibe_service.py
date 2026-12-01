#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VibeBoard 后台服务。

常驻进程：盯着本机的 AI 会话文件 → 聚合成状态 → 每秒推给桌面小屏。
图形界面只是它的一个客户端，关掉界面小屏照样刷新；开机可自动启动。

对外只有 127.0.0.1 上的本地接口：
    GET  /api/health     存活探测
    GET  /api/state      状态 + 注册表 + 链路信息
    GET  /api/notifications  最近通知（?limit=30）
    GET  /api/logs       最近日志（排查用）
    GET  /api/feeds/config   资讯与天气的配置 + 抓取状态
    POST /api/feeds/config   保存资讯与天气配置（{"news":..,"weather":..}）
    POST /api/feeds/test     测试一个 RSS 地址 {"url":..}
    POST /api/feeds/refresh  立即重新抓取
    POST /api/agents           {"platform","name","path"}   添加
    POST /api/agents/update    {"id","enabled"}            开关
    POST /api/agents/remove    {"id"}                      删除
    POST /api/discover        自动发现新智能体
    POST /api/notifications/read    全部标为已读
    POST /api/notifications/clear   清空本地通知缓存
    POST /api/reset           清空当前会话
    POST /api/reconnect       重新检测设备
    POST /api/autostart       {"on":true|false}            开机自启
    POST /api/shutdown        退出服务
"""

import argparse
import json
import logging
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler

import paths
import agent_hub
import album
import feed_config
import feeds
import notify_center
import vibe_core

SERVICE_VERSION = "1.6.0"
FW_VERSION = "1.6.0"
DEFAULT_PORT = 8788
PORT_SPAN = 12
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "VibeBoard"

log = logging.getLogger("vibe")


# ---------------------------------------------------------------- 基础设施

def setup_logging(name="service"):
    d = paths.log_dir()
    handler = RotatingFileHandler(str(d / f"{name}.log"), maxBytes=2 * 1024 * 1024,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-5s  %(message)s",
                                           "%Y-%m-%d %H:%M:%S"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)

    if sys.stdout is None or sys.stderr is None:      # --windowed 打包后没有标准输出
        try:
            devnull = open(os.devnull, "w")
            sys.stdout = sys.stdout or devnull
            sys.stderr = sys.stderr or devnull
        except OSError:
            pass
    return d


def service_file():
    return paths.data_dir() / "service.json"


def read_service_file():
    try:
        return json.loads(service_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_service_file(port):
    try:
        service_file().write_text(json.dumps({
            "port": port, "pid": os.getpid(), "since": time.time(),
            "version": SERVICE_VERSION, "exe": sys.executable,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def clear_service_file():
    try:
        service_file().unlink()
    except OSError:
        pass


_MUTEX = None
_LOCK_FILE = None


def acquire_single_instance():
    """互斥：重复启动时直接退出，避免抢串口。"""
    global _MUTEX, _LOCK_FILE
    if sys.platform != "win32":
        # Windows 有命名互斥体，POSIX 上就用文件锁
        try:
            import fcntl
            _LOCK_FILE = open(paths.data_dir() / "service.lock", "w")
            fcntl.flock(_LOCK_FILE.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except Exception:
            return False
    try:
        import ctypes
        _MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\VibeBoard.Service")
        if not _MUTEX:
            return True
        return ctypes.windll.kernel32.GetLastError() != 183   # ERROR_ALREADY_EXISTS
    except Exception:
        return True


# ---------------------------------------------------------------- 自启动

def service_command():
    """启动服务要用的命令行（列表）。"""
    if paths.is_frozen():
        return [sys.executable, "--service"]
    exe = sys.executable
    if sys.platform == "win32":
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(cand):
            exe = cand
    entry = paths.app_dir() / "vibe_launcher.py"
    if entry.exists():
        return [exe, str(entry), "--service"]
    return [exe, str(paths.app_dir() / "vibe_service.py")]


def _quote(cmd):
    return " ".join(f'"{c}"' if " " in c else c for c in cmd)


def _autostart_file():
    """非 Windows 的开机自启落点：Linux 用 .desktop，macOS 用 LaunchAgent。"""
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "LaunchAgents", "com.vibeboard.service.plist")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return os.path.join(base, "autostart", "vibeboard.desktop")


def _autostart_body():
    cmd = service_command()
    if sys.platform == "darwin":
        args = "".join(f"        <string>{c}</string>\n" for c in cmd)
        return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                "<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" "
                "\"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n"
                "<plist version=\"1.0\">\n<dict>\n"
                "    <key>Label</key><string>com.vibeboard.service</string>\n"
                "    <key>ProgramArguments</key>\n    <array>\n"
                f"{args}    </array>\n"
                "    <key>RunAtLoad</key><true/>\n"
                "    <key>KeepAlive</key><false/>\n"
                "</dict>\n</plist>\n")
    exec_line = " ".join(f'"{c}"' if " " in c else c for c in cmd)
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=VibeBoard 服务\n"
            "Comment=AI 状态屏后台服务\n"
            f"Exec={exec_line}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n")


def autostart_enabled():
    if sys.platform != "win32":
        return os.path.exists(_autostart_file())
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, AUTOSTART_NAME)
            return bool(val)
    except OSError:
        return False


def set_autostart(on):
    if sys.platform != "win32":
        path = _autostart_file()
        try:
            if on:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(_autostart_body())
                if sys.platform == "darwin":
                    os.chmod(path, 0o644)
            elif os.path.exists(path):
                os.remove(path)
            log.info("开机自启 -> %s", "开" if on else "关")
            return True
        except OSError as e:
            log.warning("设置开机自启失败：%s", e)
            return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, AUTOSTART_NAME, 0, winreg.REG_SZ,
                                  _quote(service_command()))
            else:
                try:
                    winreg.DeleteValue(k, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        log.info("开机自启 -> %s", "开" if on else "关")
        return True
    except OSError as e:
        log.warning("设置开机自启失败：%s", e)
        return False


def spawn():
    """从界面里拉起服务（脱离、无窗口）。"""
    return _spawn(service_command())


def gui_command():
    """打开面板要用的命令行。"""
    if paths.is_frozen():
        return [sys.executable]
    exe = sys.executable
    if sys.platform == "win32":
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(cand):
            exe = cand
    entry = paths.app_dir() / "vibe_launcher.py"
    if entry.exists():
        return [exe, str(entry)]
    return [exe, str(paths.app_dir() / "vibe_gui.py")]


def _spawn(cmd):
    import subprocess
    flags = 0
    kwargs = {}
    if paths.is_frozen():
        # 托盘服务和面板的生命周期独立，各自解包单文件应用。
        kwargs["env"] = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    if sys.platform == "win32":
        flags = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED | NEW_GROUP | NO_WINDOW
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = si
    else:
        kwargs["start_new_session"] = True            # 脱离当前会话，父进程退出也不带走它
    return subprocess.Popen(
        cmd, cwd=str(paths.app_dir()), creationflags=flags,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, **kwargs)


PANEL_TITLE = f"{paths.APP_NAME} · AI 状态屏"


def _win():
    import ctypes
    u = ctypes.windll.user32
    u.FindWindowW.restype = ctypes.c_void_p
    u.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    u.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    u.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    return u


def focus_panel():
    """面板已开着就切到前台，否则新开一个。"""
    if sys.platform == "win32":
        try:
            u = _win()
            h = u.FindWindowW(None, PANEL_TITLE)
            if h:
                u.ShowWindow(h, 9)          # SW_RESTORE
                u.SetForegroundWindow(h)
                return True
        except Exception:
            log.debug("查找面板窗口失败", exc_info=True)
    _spawn(gui_command())
    return False


# ---------------------------------------------------------------- 服务主体

class Service:

    def __init__(self):
        self.started = time.time()
        self.store = vibe_core.Store()
        self.hub = agent_hub.Hub(self.store, cfg_path=paths.data_dir() / "agents.json")
        self.hub.load()
        self.link = vibe_core.DeviceLink(self.store, interval=1.0)
        self.link.on_log = self._device_log
        self.link.on_command = self._on_device_command
        self.link.frame_builder = self._device_frame
        self.feeds = feeds.default()
        self.album = album.Album()
        self.notify = notify_center.default()
        self.port = None
        self.server = None
        self.tray = None
        self._registry = []
        self.device_page = 0
        self.device = {"sn": "", "fw": "", "slot": "", "page": 0, "photo": "",
                       "photo_key": "", "photo_png": "", "ota": 0, "ota_msg": ""}
        self._album_last = 0.0
        self._ota_busy = False
        self._stop = threading.Event()
        self._autostart_cache = (0.0, False)

    # -- 生命周期 ------------------------------------------------------
    def start(self):
        self.hub.start()
        self.link.start()
        try:
            self.feeds.start()
        except Exception as e:
            log.warning("资讯抓取未启动：%s", e)
        try:
            self.notify.on_new = self._on_notification
            self.notify.start()
        except Exception as e:
            log.warning("通知读取未启动：%s", e)
        try:
            self._registry = self._build_registry()
        except Exception:
            pass
        threading.Thread(target=self._registry_loop, name="registry", daemon=True).start()
        threading.Thread(target=self._album_loop, name="album", daemon=True).start()
        log.info("服务已启动 pid=%s 数据目录=%s", os.getpid(), paths.data_dir())

    def stop(self):
        self._stop.set()
        try:
            self.hub.stop()
        except Exception:
            pass
        try:
            self.link.stop()
            self.link.link.close()
        except Exception:
            pass
        try:
            self.notify.stop()
        except Exception:
            pass
        try:
            self.feeds.stop()
        except Exception:
            pass
        log.info("服务已退出")

    # -- 注册表缓存 ----------------------------------------------------
    def _build_registry(self):
        out = []
        running = set()
        try:
            running = self.hub.presence()
        except Exception:
            pass
        for a in self.hub.agents:
            try:
                n, last = self.hub.file_stats(a)
            except Exception:
                n, last = 0, 0.0
            out.append({
                "id": a.id, "platform": a.platform, "name": a.name, "path": a.path,
                "enabled": bool(a.enabled), "custom": bool(a.custom),
                "n_sessions": n, "last": last,
                "exists": os.path.exists(a.path),
                "running": a.platform in running,
            })
        return out

    def _registry_loop(self):
        while not self._stop.is_set():
            try:
                self._registry = self._build_registry()
            except Exception as e:
                log.debug("注册表刷新失败：%s", e)
            self._stop.wait(3.0)

    def autostart(self):
        now = time.time()
        at, val = self._autostart_cache
        if now - at > 5:
            val = autostart_enabled()
            self._autostart_cache = (now, val)
        return val

    # -- 对外状态 ------------------------------------------------------
    def state(self):
        agents, quota = self.store.snapshot()
        try:
            counts = self.store.counts()
        except Exception:
            counts = {}
        return {
            "ok": True, "v": SERVICE_VERSION, "now": time.time(),
            "agents": agents, "quota": quota, "counts": counts,
            "completed": self.store.completed, "events": self.store.events,
            "history": list(self.store.history)[:20],
            "link": {
                "state": self.link.state, "error": self.link.error,
                "frames": self.link.frames,
                "port": getattr(self.link.link, "port", None),
                "page": self.device_page,
            },
            "notifications": self.notify.state(limit=12),
            "feeds": self.feeds.state(),
            "album": dict(self.album.state(), last_push=self._album_last),
            "device": dict(self.device),
            "fw": FW_VERSION,
            "registry": self._registry,
            "service": {
                "pid": os.getpid(), "since": self.started,
                "uptime": time.time() - self.started, "version": SERVICE_VERSION,
                "autostart": self.autostart(), "data_dir": str(paths.data_dir()),
            },
        }

    # -- 操作 ----------------------------------------------------------
    def add_agent(self, platform, name, path, enabled=True):
        a = self.hub.add(platform, name, path, enabled)
        self._registry = self._build_registry()
        return a.to_dict()

    def update_agent(self, aid, **kw):
        a = self.hub.update(aid, **kw)
        self._registry = self._build_registry()
        return a.to_dict() if a else None

    def remove_agent(self, aid):
        self.hub.remove(aid)
        self.store.drop(aid)
        self._registry = self._build_registry()

    def discover(self):
        found = self.hub.discover(add_missing=True)
        self._registry = self._build_registry()
        return [{"platform": p, "name": n, "path": str(d)} for p, n, d in found]

    def reconnect(self):
        try:
            self.link.link.close()
        except Exception:
            pass
        self.link.link.port = None
        self.link.state = "off"
        self.link._last_retry = 0.0
        return True

    def reset(self):
        self.store.reset()

    def _device_log(self, text):
        """设备通过 USB-Serial-JTAG 回传的日志，写进服务日志便于排障。"""
        log.info("设备 %s", text)

    # -- 设备帧 --------------------------------------------------------
    def _device_frame(self):
        """给屏幕的一帧：状态 + 通知 + 天气 + 资讯标题。"""
        try:
            agents, quota = self.store.snapshot()
            return vibe_core.build_frame(
                agents, quota, self.store.usage(), self.notify.device(),
                {"weather": self.feeds.weather_frame(),
                 "news": self.feeds.snapshot()})
        except Exception:
            log.debug("构建设备帧失败", exc_info=True)
            return None

    def _on_device_command(self, cmd):
        """设备上行的操作：读通知、刷新资讯、打开新闻详情、消警回执。"""
        ev = cmd.get("ev") or cmd.get("event")
        if ev == "ready":
            info = {"fw": str(cmd.get("fw") or ""), "sn": str(cmd.get("sn") or ""),
                    "slot": str(cmd.get("slot") or "")}
            if any(self.device.get(k) != v for k, v in info.items()):
                self.device.update(info)
                log.info("设备就绪 fw=%s sn=%s 分区=%s", info["fw"], info["sn"],
                         info["slot"])
            return
        if ev == "ota":
            try:
                self.device["ota"] = int(cmd.get("p") or 0)
            except (TypeError, ValueError):
                pass
            log.info("设备升级进度 %s%%", self.device["ota"])
            return
        if ev == "bright":
            log.info("设备亮度 %s%%", cmd.get("v"))
            return
        if ev == "ack":
            what = str(cmd.get("id") or "")
            if what in ("photo.ok", "photo.bad", "ota.ok", "ota.bad", "bad.timeout"):
                self.device["ota_msg"] = what
                log.info("设备回执 %s %s", what, cmd.get("msg") or "")
                if what == "ota.ok":
                    self.device["ota"] = 100
            else:
                log.info("设备消警 %s", what)
            return
        if ev == "page":
            try:
                self.device_page = max(0, min(4, int(cmd.get("p") or 0)))
            except (TypeError, ValueError):
                self.device_page = 0
            log.info("设备切到页面 %s", self.device_page)
            return
        if ev != "cmd":
            log.debug("未知设备消息 %s", cmd)
            return

        kind = cmd.get("k") or cmd.get("cmd")
        if kind == "notif.read":
            self.notify.mark_read()
            log.info("设备请求：通知全部已读")
        elif kind == "notif.clear":
            self.notify.clear()
            log.info("设备请求：清空通知缓存")
        elif kind == "news.refresh":
            log.info("设备请求：刷新资讯")
            threading.Thread(target=self._refresh_feeds, name="feeds-refresh",
                             daemon=True).start()
        elif kind == "news.open":
            nid = cmd.get("id")
            detail = self.feeds.detail(int(nid)) if isinstance(nid, int) else None
            if detail:
                self.link.send_json(detail)
                log.info("按需下发资讯正文 #%s（%d 字）", nid, len(detail.get("body") or ""))
            else:
                self.link.send_json({"v": 2, "kind": "news.detail", "id": nid,
                                     "title": "内容不可用", "body": "这条资讯的正文没能取到，稍后再试。"})
        elif kind == "page":
            log.info("设备切到页面 %s", cmd.get("p"))

    # -- 相册 / 固件 ----------------------------------------------------
    def _album_loop(self):
        while not self._stop.is_set():
            self._stop.wait(10)
            try:
                cfg = self.album.config()
                if not cfg.get("on"):
                    continue
                if self.link.state != "connected" or self.link.blob_busy.is_set():
                    continue
                interval = max(2, int(cfg.get("interval") or 30)) * 60
                if time.time() - self._album_last < interval:
                    continue
                r = self.push_photo()
                if not r.get("ok"):
                    log.info("相册没推成功：%s", r.get("error"))
            except Exception:
                log.warning("相册轮播异常", exc_info=True)

    def push_photo(self, path=None):
        """把一张照片裁成 480×294、压成 RGB565 推给设备（约 275KB，半秒左右）。

        裁好的副本会存在应用目录里（%APPDATA%\\VibeBoard\\album），
        界面预览和小屏显示都读这份副本，切图不再重新解原图。
        """
        if self.link.state != "connected":
            return {"ok": False, "error": "设备还没连上"}
        target = self.album.next_path(path)
        if not target:
            return {"ok": False, "error": "相册目录里没有可用的图片"}
        try:
            w, h, data = self.album.frame(target)
        except Exception as e:
            return {"ok": False, "error": "这张图读不出来：%s" % e}
        copy = self.album.showing()
        ok = self.link.send_blob({"kind": "photo.begin", "w": w, "h": h},
                                 data, {"kind": "photo.end"}, chunk=4096, pace=0.001)
        if ok:
            self.album.mark(target.name)
            self.device["photo"] = target.name
            self.device["photo_key"] = copy.get("key") or ""
            self.device["photo_png"] = copy.get("png") or ""
            self._album_last = time.time()
        log.info("推送照片 %s（%dx%d · %dKB · 副本 %s）%s", target.name, w, h,
                 len(data) // 1024, copy.get("key") or "—",
                 "已发出" if ok else "失败")
        return {"ok": bool(ok), "name": target.name, "bytes": len(data), "w": w,
                "h": h, "key": copy.get("key") or "", "png": copy.get("png") or ""}

    def default_firmware(self):
        here = os.path.dirname(os.path.abspath(__file__))
        for cand in (os.path.join(here, "vibeboard.bin"),
                     os.path.join(os.path.dirname(here), "firmware", "build", "vibeboard.bin")):
            if os.path.isfile(cand):
                return cand
        return ""

    def push_firmware(self, path=None):
        """串口 OTA：把 .bin 写进另一个 OTA 槽，设备自己切分区重启。"""
        if self._ota_busy:
            return {"ok": False, "error": "上一条升级还在进行"}
        if self.link.state != "connected":
            return {"ok": False, "error": "设备还没连上"}
        target = path or self.default_firmware()
        if not target or not os.path.isfile(target):
            return {"ok": False, "error": "找不到固件文件，请在面板里选一个 .bin"}
        try:
            with open(target, "rb") as f:
                data = f.read()
        except OSError as e:
            return {"ok": False, "error": "读固件失败：%s" % e}
        if len(data) < 64 * 1024:
            return {"ok": False, "error": "这个文件不像固件（太小）"}
        self._ota_busy = True
        self.device["ota"] = 0
        self.device["ota_msg"] = ""

        def progress(pct):
            self.device["ota"] = pct

        try:
            log.info("开始推送固件 %s（%.1fMB）", os.path.basename(target),
                     len(data) / 1048576.0)
            ok = self.link.send_blob({"kind": "ota.begin"}, data,
                                     {"kind": "ota.end"}, chunk=4096, pace=0.001,
                                     on_progress=progress)
        finally:
            self._ota_busy = False
        log.info("固件传输%s（%s）", "完成" if ok else "中断", target)
        return {"ok": bool(ok), "path": target, "bytes": len(data)}

    def set_device_page(self, page):
        try:
            page = max(0, min(4, int(page)))
        except (TypeError, ValueError):
            return False
        return self.link.send_json({"v": 2, "kind": "page.set", "p": page})

    def clear_device_photo(self):
        return self.link.send_json({"v": 2, "kind": "photo.clear"})

    def _refresh_feeds(self):
        try:
            self.feeds.refresh_news()
            self.feeds.refresh_weather()
        except Exception:
            log.warning("手动刷新资讯失败", exc_info=True)

    def save_feeds(self, cfg):
        """界面改完配置：落地并立即生效（下一次抓取就按新的来）。"""
        try:
            clean = self.feeds.apply(cfg)
            log.info("资讯与天气配置已更新 · %s", feed_config.summary(clean))
            return clean
        except Exception:
            log.warning("保存资讯配置失败", exc_info=True)
            return self.feeds.config()

    def _on_notification(self, item):
        log.info("新通知 %s · %s", item.get("app"), item.get("title"))
    def notifications(self, limit=30):
        return self.notify.state(limit=limit)

    def read_notifications(self):
        self.notify.mark_read()
        return True

    def clear_notifications(self):
        self.notify.clear()
        return True

    # -- 托盘 / 面板 ----------------------------------------------------
    def open_panel(self):
        return focus_panel()

    def open_log(self):
        p = paths.log_dir() / "service.log"
        try:
            paths.open_path(p)
        except Exception:
            log.warning("打开日志失败：%s", p)

    def request_stop(self):
        srv = self.server
        if srv is not None:
            threading.Thread(target=srv.shutdown, daemon=True).start()

    def invalidate_autostart(self):
        self._autostart_cache = (0.0, False)


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "VibeBoard/" + SERVICE_VERSION
    protocol_version = "HTTP/1.1"

    # 静音默认的 stderr 访问日志
    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, obj, code=200):
        try:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError):
            body = b'{"ok":false,"error":"encode"}'
            code = 500
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            raw = self.rfile.read(min(n, 65536))
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @property
    def svc(self):
        return self.server.svc

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/") or "/"
        if path == "/api/health":
            return self._send({"ok": True, "v": SERVICE_VERSION,
                               "pid": os.getpid(), "port": self.svc.port})
        if path == "/api/state":
            return self._send(self.svc.state())
        if path == "/api/notifications":
            try:
                n = int((self.path.split("limit=")[1].split("&")[0])
                        if "limit=" in self.path else 30)
            except Exception:
                n = 30
            return self._send(dict(self.svc.notifications(n), ok=True))
        if path == "/api/logs":
            try:
                n = int((self.path.split("lines=")[1].split("&")[0])
                        if "lines=" in self.path else 120)
            except Exception:
                n = 120
            return self._send({"ok": True, "text": tail_log(n)})
        if path == "/api/feeds/config":
            return self._send({"ok": True, "config": self.svc.feeds.config(),
                               "state": self.svc.feeds.state()})
        if path == "/api/album/config":
            return self._send({"ok": True, "config": self.svc.album.config(),
                               "state": self.svc.album.state()})
        if path == "/api/album/state":
            return self._send({"ok": True, "state": self.svc.album.state(),
                               "device": self.svc.device})
        if path == "/api/ota/info":
            p = self.svc.default_firmware()
            return self._send({"ok": True, "path": p,
                               "size": os.path.getsize(p) if p else 0,
                               "running": self.svc.device.get("fw") or "",
                               "slot": self.svc.device.get("slot") or "",
                               "ota": self.svc.device.get("ota") or 0,
                               "msg": self.svc.device.get("ota_msg") or ""})
        return self._send({"ok": False, "error": "not_found"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0].rstrip("/")
        d = self._body()
        try:
            if path == "/api/agents":
                p = str(d.get("platform") or "custom")
                name = str(d.get("name") or "Agent")
                pathv = str(d.get("path") or "")
                if not pathv:
                    return self._send({"ok": False, "error": "缺少目录"}, 400)
                a = self.svc.add_agent(p, name, pathv, bool(d.get("enabled", True)))
                return self._send({"ok": True, "agent": a})

            if path == "/api/agents/update":
                aid = str(d.get("id") or "")
                kw = {}
                if "enabled" in d:
                    kw["enabled"] = bool(d["enabled"])
                if "name" in d:
                    kw["name"] = str(d["name"])
                if "path" in d:
                    kw["path"] = str(d["path"])
                a = self.svc.update_agent(aid, **kw)
                return self._send({"ok": bool(a), "agent": a})

            if path == "/api/agents/remove":
                self.svc.remove_agent(str(d.get("id") or ""))
                return self._send({"ok": True})

            if path == "/api/discover":
                return self._send({"ok": True, "found": self.svc.discover()})

            if path == "/api/reset":
                self.svc.reset()
                return self._send({"ok": True})

            if path == "/api/notifications/read":
                self.svc.read_notifications()
                return self._send({"ok": True, "unread": 0})

            if path == "/api/notifications/clear":
                self.svc.clear_notifications()
                return self._send({"ok": True, "count": 0})

            if path == "/api/news/refresh":
                threading.Thread(target=self.svc._refresh_feeds, name="feeds-refresh",
                                 daemon=True).start()
                return self._send({"ok": True})

            if path == "/api/feeds/config":
                cfg = self.svc.save_feeds(d.get("config") if "config" in d else d)
                threading.Thread(target=self.svc._refresh_feeds, name="feeds-refresh",
                                 daemon=True).start()
                return self._send({"ok": True, "config": cfg,
                                   "state": self.svc.feeds.state()})

            if path == "/api/feeds/refresh":
                threading.Thread(target=self.svc._refresh_feeds, name="feeds-refresh",
                                 daemon=True).start()
                return self._send({"ok": True})

            if path == "/api/album/config":
                cfg = self.svc.album.apply(d.get("config") if "config" in d else d)
                log.info("相册配置已更新 · 目录 %s · 每 %d 分钟", cfg.get("folder") or "未选",
                         cfg.get("interval") or 0)
                return self._send({"ok": True, "config": cfg,
                                   "state": self.svc.album.state()})

            if path == "/api/album/push":
                def run():
                    r = self.svc.push_photo(d.get("path") or None)
                    if not r.get("ok"):
                        log.info("手动推图失败：%s", r.get("error"))
                threading.Thread(target=run, name="album-push", daemon=True).start()
                return self._send({"ok": True, "queued": True})

            if path == "/api/ota/push":
                def run_ota():
                    self.svc.push_firmware(d.get("path") or None)
                threading.Thread(target=run_ota, name="ota-push", daemon=True).start()
                return self._send({"ok": True, "queued": True})

            if path == "/api/device/page":
                ok = self.svc.set_device_page(d.get("p"))
                return self._send({"ok": bool(ok), "p": d.get("p")})

            if path == "/api/device/photo/clear":
                return self._send({"ok": bool(self.svc.clear_device_photo())})

            if path == "/api/feeds/test":
                return self._send(feeds.test_source(str(d.get("url") or "")))

            if path == "/api/reconnect":
                self.svc.reconnect()
                return self._send({"ok": True})

            if path == "/api/autostart":
                on = bool(d.get("on"))
                return self._send({"ok": set_autostart(on), "on": on})

            if path == "/api/shutdown":
                self._send({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return None

        except Exception as e:
            log.exception("接口出错 %s", path)
            return self._send({"ok": False, "error": str(e)}, 500)

        return self._send({"ok": False, "error": "not_found"}, 404)


def tail_log(lines=120):
    p = paths.log_dir() / "service.log"
    try:
        data = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(data[-max(1, min(lines, 2000)):])


def bind_server(svc, port=None):
    ports = [port] if port else list(range(DEFAULT_PORT, DEFAULT_PORT + PORT_SPAN))
    last = None
    for p in ports:
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            httpd.daemon_threads = True
            httpd.allow_reuse_address = True
            httpd.svc = svc
            return httpd, p
        except OSError as e:
            last = e
            continue
    raise OSError(f"本地端口都被占用：{last}")


# ---------------------------------------------------------------- 命令行

def _say(text):
    try:
        if sys.stdout and sys.stdout.isatty():
            print(text)
            return
    except Exception:
        pass
    try:
        print(text)
    except Exception:
        pass
    if paths.is_frozen() and sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "VibeBoard", 0x40)
        except Exception:
            pass


def run(port=None):
    if not acquire_single_instance():
        log.info("服务已在运行，本次启动忽略")
        return 0

    data = setup_logging()
    paths.migrate("agents.json", "app.json")
    log.info("=" * 60)
    log.info("VibeBoard 服务启动  v%s  %s", SERVICE_VERSION, data)

    svc = Service()
    svc.start()
    try:
        httpd, p = bind_server(svc, port)
    except OSError as e:
        log.error("启动失败：%s", e)
        return 1
    svc.server, svc.port = httpd, p
    write_service_file(p)
    log.info("本地接口 http://127.0.0.1:%d/api/state", p)

    try:
        import tray as tray_mod
        svc.tray = tray_mod.Tray(svc)
        svc.tray.start()
    except Exception:
        log.exception("托盘不可用，仅后台运行")

    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        if svc.tray is not None:
            svc.tray.stop()
        try:
            httpd.server_close()
        except Exception:
            pass
        svc.stop()
        clear_service_file()
    return 0


def health(port=None, timeout=1.0):
    """探测服务是否活着，返回 (ok, info)。"""
    import urllib.request
    ports = []
    info = read_service_file()
    if port:
        ports.append(port)
    elif info.get("port"):
        ports.append(int(info["port"]))
    ports += [p for p in range(DEFAULT_PORT, DEFAULT_PORT + PORT_SPAN) if p not in ports]
    for p in ports:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{p}/api/health",
                                        timeout=timeout) as r:
                return True, json.loads(r.read().decode("utf-8"))
        except Exception:
            continue
    return False, {}


def stop_service():
    import urllib.request
    ok, info = health()
    if not ok:
        _say("后台服务没有在运行。")
        return 1
    port = info.get("port") or read_service_file().get("port")
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown",
                                     data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2).read()
        _say("后台服务已停止。")
        return 0
    except Exception as e:
        _say(f"停止失败：{e}")
        return 1


def install():
    ok = set_autostart(True)
    if not ok:
        _say("当前系统不支持开机自启。")
        return 1
    alive, _ = health()
    if not alive:
        spawn()
        for _i in range(20):
            time.sleep(0.3)
            if health()[0]:
                break
    _say("已设置为开机自动启动" + ("，服务正在后台运行。" if health()[0] else "。"))
    return 0


def uninstall():
    set_autostart(False)
    stop_service()
    _say("已取消开机自动启动。")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="VibeBoard")
    ap.add_argument("--service", action="store_true", help="以服务方式运行（无界面）")
    ap.add_argument("--install", action="store_true", help="设为开机自启并启动")
    ap.add_argument("--uninstall", action="store_true", help="取消开机自启并停止")
    ap.add_argument("--stop", action="store_true", help="停止后台服务")
    ap.add_argument("--status", action="store_true", help="查看后台服务状态")
    ap.add_argument("--port", type=int, default=None)
    a = ap.parse_args(argv)

    if a.install:
        return install()
    if a.uninstall:
        return uninstall()
    if a.stop:
        return stop_service()
    if a.status:
        ok, info = health(a.port)
        if ok:
            _say(f"后台服务运行中，端口 {info.get('port')}，PID {info.get('pid')}。")
            return 0
        _say("后台服务未运行。")
        return 1

    return run(a.port)


if __name__ == "__main__":
    sys.exit(main())
