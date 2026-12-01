#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后台服务的本地客户端。

界面不自己扫文件、不自己开串口，只跟服务通话；服务没起来就顺手拉起来。
接口刻意做成和 Store / Hub / DeviceLink 一致，界面代码基本不用改。
"""

import json
import threading
import time
import urllib.error
import urllib.request

import paths
import vibe_service

AGENT_FIELDS = ("id", "platform", "name", "path", "enabled", "custom",
                "n_sessions", "last", "exists", "running")


class AgentInfo:
    """一个被监听的智能体（服务端注册表的一条）。"""

    def __init__(self, d):
        for k in AGENT_FIELDS:
            setattr(self, k, d.get(k))
        self.enabled = bool(self.enabled)
        self.custom = bool(self.custom)
        self.n_sessions = int(self.n_sessions or 0)
        self.last = float(self.last or 0.0)
        self.exists = bool(self.exists)
        self.running = bool(self.running)

    def __repr__(self):
        return f"<Agent {self.name} {self.path}>"


class _Port:
    def __init__(self):
        self.port = None

    def close(self):
        pass


class LinkProxy:
    """镜像 DeviceLink 的只读状态，界面里 self.link.state 之类的写法不用动。"""

    def __init__(self):
        self.state = "off"
        self.error = ""
        self.frames = 0
        self.page = 0
        self.link = _Port()

    def update(self, d):
        if not isinstance(d, dict):
            return
        self.state = d.get("state") or "off"
        self.error = d.get("error") or ""
        self.frames = int(d.get("frames") or 0)
        self.page = int(d.get("page") or 0)
        self.link.port = d.get("port")

    def stop(self):
        """界面退出不关服务。"""
        return None


class ServiceClient:

    def __init__(self, port=None):
        self.port = port
        self.online = False
        self.enabled = True          # 服务不可用时界面降级用
        self._lock = threading.Lock()
        self._ensuring = False
        self._last_try = 0.0
        self._snap = ([], {})
        self._counts = {"idle": 0, "working": 0, "needs_you": 0, "error": 0, "done": 0}
        self.completed = 0
        self.events = 0
        self.history = []
        self.agents = []
        self.info = {}
        self.notifications = {"ok": False, "count": 0, "unread": 0, "items": []}
        self.feeds = {"news": 0, "news_ok": False, "weather": {}, "cfg": None,
                      "items": [], "error": "", "sources": {}}
        self.album = {"on": False, "folder": "", "count": 0, "interval": 30,
                      "order": "next", "last": "", "ok": False, "error": ""}
        self.device = {"sn": "", "fw": "", "slot": "", "page": 0, "photo": "",
                       "ota": 0, "ota_msg": ""}
        self.link = LinkProxy()
        self.last_error = ""
        self.started = time.time()

    # -- 底层 ----------------------------------------------------------
    def _http(self, method, path, body=None, timeout=2.0):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def _find(self):
        ok, info = vibe_service.health(self.port, timeout=0.6)
        if ok:
            self.port = info.get("port") or self.port
            self.online = True
            self.last_error = ""
        return ok

    # -- 启动 ----------------------------------------------------------
    def ensure_async(self):
        """服务没起来就在后台拉起来，不卡界面。"""
        with self._lock:
            if self._ensuring or not self.enabled:
                return
            self._ensuring = True
        threading.Thread(target=self._ensure_worker, name="svc-ensure", daemon=True).start()

    def _ensure_worker(self):
        try:
            if self._find():
                self.refresh()
                return
            self._last_try = time.time()
            vibe_service.spawn()
            for _ in range(30):                     # 最多等 9 秒（onefile 解包要一点时间）
                time.sleep(0.3)
                if self._find():
                    self.refresh()
                    return
            self.last_error = "后台服务没有响应"
        except Exception as e:
            self.last_error = str(e)
        finally:
            with self._lock:
                self._ensuring = False

    def wait_online(self, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end:
            if self._find():
                return True
            time.sleep(0.2)
        return False

    # -- 轮询 ----------------------------------------------------------
    def refresh(self):
        if not self.port:
            if not self._find():
                if self.enabled and time.time() - self._last_try > 8:
                    self.ensure_async()
                return False
        if self.port and not self.online and not self._find():
            return False
        try:
            d = self._http("GET", "/api/state", timeout=1.6)
        except (urllib.error.URLError, OSError, ValueError):
            self.online = False
            if self.enabled and time.time() - self._last_try > 8 and not self._ensuring:
                self.ensure_async()
            return False
        self._apply(d)
        if not self.online:
            self.online = True
        return True

    def _apply(self, d):
        self._snap = (d.get("agents") or [], d.get("quota") or {})
        self._counts = d.get("counts") or self._counts
        self.completed = int(d.get("completed") or 0)
        self.events = int(d.get("events") or 0)
        self.history = d.get("history") or []
        self.link.update(d.get("link"))
        n = d.get("notifications")
        if isinstance(n, dict):
            self.notifications = n
        f = d.get("feeds")
        if isinstance(f, dict):
            self.feeds = f
        a = d.get("album")
        if isinstance(a, dict):
            self.album = a
        dv = d.get("device")
        if isinstance(dv, dict):
            self.device = dv
        self.info = d.get("service") or {}
        self.agents = [AgentInfo(x) for x in (d.get("registry") or [])
                       if isinstance(x, dict)]

    # -- 与 Store 一致的接口 --------------------------------------------
    def snapshot(self):
        return self._snap

    def counts(self):
        return self._counts

    def reset(self):
        try:
            self._http("POST", "/api/reset", {}, timeout=2.0)
        except Exception:
            pass

    def drop(self, agent_id):
        return None

    # -- 与 Hub 一致的接口 ----------------------------------------------
    def presence(self):
        return {a.platform for a in self.agents if a.running}

    def file_stats(self, agent):
        return (getattr(agent, "n_sessions", 0), getattr(agent, "last", 0.0))

    def add(self, platform, name, path, enabled=True):
        try:
            d = self._http("POST", "/api/agents",
                           {"platform": platform, "name": name, "path": str(path),
                            "enabled": bool(enabled)}, timeout=3.0)
            self.refresh()
            return d.get("agent") if d.get("ok") else None
        except Exception as e:
            self.last_error = str(e)
            return None

    def update(self, aid, **kw):
        try:
            d = self._http("POST", "/api/agents/update", dict(id=aid, **kw), timeout=3.0)
            self.refresh()
            return d.get("agent") if d.get("ok") else None
        except Exception as e:
            self.last_error = str(e)
            return None

    def remove(self, aid):
        try:
            self._http("POST", "/api/agents/remove", {"id": aid}, timeout=3.0)
            self.refresh()
            return True
        except Exception as e:
            self.last_error = str(e)
            return False

    def discover(self, add_missing=True):
        try:
            d = self._http("POST", "/api/discover", {}, timeout=6.0)
            self.refresh()
            return d.get("found") or []
        except Exception as e:
            self.last_error = str(e)
            return []

    def reconnect(self):
        try:
            self._http("POST", "/api/reconnect", {}, timeout=2.0)
            return True
        except Exception:
            return False

    # -- 服务管理 ------------------------------------------------------
    def autostart(self):
        return bool(self.info.get("autostart"))

    def set_autostart(self, on):
        try:
            d = self._http("POST", "/api/autostart", {"on": bool(on)}, timeout=3.0)
            if d.get("ok"):
                self.info["autostart"] = bool(on)
            return bool(d.get("ok"))
        except Exception as e:
            self.last_error = str(e)
            return False

    def restart(self):
        self.shutdown()
        time.sleep(0.4)
        self.online = False
        self.port = None
        vibe_service.spawn()
        return self.wait_online(8.0)

    def shutdown(self):
        try:
            self._http("POST", "/api/shutdown", {}, timeout=2.0)
        except Exception:
            pass
        self.online = False
        self.port = None
        return True

    def mark_notifications_read(self):
        try:
            self._http("POST", "/api/notifications/read", {}, timeout=2.0)
        except Exception:
            pass
        n = dict(self.notifications)
        n["unread"] = 0
        self.notifications = n
        return True

    def clear_notifications(self):
        try:
            self._http("POST", "/api/notifications/clear", {}, timeout=2.0)
        except Exception:
            pass
        self.notifications = {"ok": True, "count": 0, "unread": 0, "items": [],
                              "source": "Windows 通知中心"}
        return True

    def logs(self, lines=200):
        try:
            d = self._http("GET", f"/api/logs?lines={int(lines)}", timeout=3.0)
            return d.get("text") or ""
        except Exception:
            try:
                return (paths.log_dir() / "service.log").read_text(
                    encoding="utf-8", errors="replace")
            except OSError:
                return ""

    # -- 资讯与天气 ----------------------------------------------------
    def feeds_config(self):
        """配置模板 + 抓取状态；服务没起来就用本地文件兜底。"""
        try:
            d = self._http("GET", "/api/feeds/config", timeout=2.0)
            if d.get("ok"):
                return d.get("config") or {}, d.get("state") or {}
        except Exception:
            pass
        try:
            import feed_config
            return feed_config.load(), {}
        except Exception:
            return {}, {}

    def save_feeds(self, cfg):
        try:
            d = self._http("POST", "/api/feeds/config", {"config": cfg}, timeout=4.0)
            if d.get("ok"):
                if isinstance(d.get("state"), dict):
                    self.feeds = d["state"]
                return d.get("config") or cfg
        except Exception as e:
            self.last_error = str(e)
            try:                     # 服务不在，也把文件写下来，下次启动生效
                import feed_config
                return feed_config.save(cfg)
            except Exception:
                pass
        return None

    def refresh_feeds(self):
        try:
            self._http("POST", "/api/feeds/refresh", {}, timeout=2.0)
            return True
        except Exception:
            return False

    # -- 相册 / 固件 ----------------------------------------------------
    def album_config(self):
        try:
            d = self._http("GET", "/api/album/config", timeout=2.0)
            if d.get("ok"):
                return d.get("config") or {}, d.get("state") or {}
        except Exception:
            pass
        try:
            import feed_config
            return feed_config.load().get("album") or {}, {}
        except Exception:
            return {}, {}

    def save_album(self, cfg):
        try:
            d = self._http("POST", "/api/album/config", {"config": cfg}, timeout=4.0)
            if d.get("ok"):
                if isinstance(d.get("state"), dict):
                    self.album = dict(d["state"], on=(d.get("config") or {}).get("on"))
                return d.get("config") or cfg
        except Exception as e:
            self.last_error = str(e)
        return None

    def push_photo(self, path=None):
        try:
            d = self._http("POST", "/api/album/push", {"path": path or ""}, timeout=4.0)
            return bool(d.get("ok"))
        except Exception as e:
            self.last_error = str(e)
            return False

    def device_page(self, page):
        try:
            return bool(self._http("POST", "/api/device/page", {"p": int(page)},
                                   timeout=2.0).get("ok"))
        except Exception:
            return False

    def clear_device_photo(self):
        try:
            return bool(self._http("POST", "/api/device/photo/clear", {},
                                   timeout=2.0).get("ok"))
        except Exception:
            return False

    def ota_info(self):
        try:
            return self._http("GET", "/api/ota/info", timeout=2.0)
        except Exception:
            return {}

    def push_firmware(self, path=None):
        try:
            d = self._http("POST", "/api/ota/push", {"path": path or ""}, timeout=5.0)
            return bool(d.get("ok"))
        except Exception as e:
            self.last_error = str(e)
            return False

    def test_feed(self, url):
        try:
            return self._http("POST", "/api/feeds/test", {"url": url}, timeout=14.0)
        except Exception:
            try:
                import feeds
                return feeds.test_source(url)
            except Exception as e:
                return {"ok": False, "error": str(e)[:120]}
