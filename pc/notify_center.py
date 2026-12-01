#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读取 Windows 通知中心。

不用装 MSIX、不用签名证书、不用任何插件：
Windows 把通知都存在 ``%LOCALAPPDATA%\\Microsoft\\Windows\\Notifications\\wpndatabase.db``
（SQLite），这里定时把库文件快照到临时目录，再解析 ``Notification`` 表里的 toast XML。

这样普通（未打包）的 Python 进程也能拿到通知——这正是系统 API
``UserNotificationListener`` 对非商店应用不开放的那部分能力。
"""

import glob
import os
import plistlib
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
NOTIFY_DIR = LOCALAPPDATA / "Microsoft" / "Windows" / "Notifications"
DB_NAME = "wpndatabase.db"
CACHE_DIR = Path(tempfile.gettempdir()) / "VibeBoardNotify"

MAX_ITEMS = 60          # 缓存多少条
POLL_INTERVAL = 2.5     # 秒
DEVICE_ITEMS = 8        # 通知页可滚动，最多下发 8 条

# 常见应用的显示名（键是 AUMID 去掉 !App 和发布者哈希后的前缀）
APP_ALIAS = {
    "OpenAI.Codex": "Codex",
    "OpenAI.ChatGPT": "ChatGPT",
    "Anthropic.Claude": "Claude",
    "WorkBuddy.WorkBuddy": "WorkBuddy",
    "com.alibaba.alimail": "阿里邮箱",
    "com.alibaba.alimail.standard": "阿里邮箱",
    "Microsoft.WindowsTerminal": "终端",
    "Microsoft.Windows.Explorer": "文件资源管理器",
    "Windows.Defender.SecurityCenter": "Windows 安全中心",
    "Microsoft.Windows.SecHealthUI": "Windows 安全中心",
    "Windows.SystemToast.SecurityAndMaintenance": "Windows 安全中心",
    "Microsoft.Windows.ShellExperienceHost": "Windows",
    "Microsoft.WindowsStore": "Microsoft Store",
    "Microsoft.OutlookForWindows": "Outlook",
    "Microsoft.Office.OUTLOOK": "Outlook",
    "MSTeams": "Teams",
    "Microsoft.Teams": "Teams",
    "Microsoft.YourPhone": "手机连接",
    "Microsoft.ScreenSketch": "截图工具",
    "Microsoft.ZuneMusic": "媒体播放器",
    "Microsoft.Paint": "画图",
    "Microsoft.WindowsCalculator": "计算器",
    "Google.Chrome": "Chrome",
    "Microsoft.Edge": "Edge",
    "Mozilla.Firefox": "Firefox",
    "Tencent.WeChat": "微信",
    "Tencent.WeChat.Universal": "微信",
    "Tencent.QQ": "QQ",
    "Tencent.TIM": "TIM",
    "Tencent.TencentMeeting": "腾讯会议",
    "Tencent.WeCom": "企业微信",
    "ByteDance.Feishu": "飞书",
    "DingTalk.DingTalk": "钉钉",
    "Trae.Trae": "Trae",
    "Qoder.Qoder": "Qoder",
    "Alibaba.Qwen": "Qwen",
    "Bytedance.Trae": "Trae",
    "SpotifyAB.SpotifyMusic": "Spotify",
    "Discord.Discord": "Discord",
    "SlackTechnologies.Slack": "Slack",
    "zoom.us": "Zoom",
    "powershell": "PowerShell",
    "pwsh": "PowerShell",
    "windowsterminal": "终端",
    "explorer": "文件资源管理器",
    "cmd": "命令提示符",
}

# 自己发的通知不回读，避免设备上出现 VibeBoard 自己的提示
SKIP_HINTS = ("vibeboard", "notificationbridge")

_FILETIME_EPOCH = 11644473600.0     # 1601-01-01 → 1970-01-01 的秒数


# ---------------------------------------------------------------- 工具

def _filetime_to_ts(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    if v <= 0:
        return 0.0
    ts = v / 10_000_000.0 - _FILETIME_EPOCH
    # 明显不合理的值（0 或未来太远）直接丢掉
    if ts < 1_000_000_000 or ts > time.time() + 86400:
        return 0.0
    return ts


def _clean(text, limit):
    if not isinstance(text, str):
        return ""
    text = " ".join(text.replace("\u0000", " ").split())
    return text[:limit]


def app_name(primary_id):
    """把 ``OpenAI.Codex_2p2nqsd0c76g0!App`` 变成 ``Codex``。

    Win32 应用的 AUMID 可能是一整条路径（``...\\WindowsPowerShell\\v1.0\\powershell.exe``），
    这种情况取文件名去掉 ``.exe``。
    """
    raw = (primary_id or "").strip()
    if not raw:
        return "Windows"
    base = raw.split("!")[0]
    base = re.sub(r"_[a-z0-9]{8,}$", "", base, flags=re.I)
    if "\\" in base or "/" in base:
        leaf = re.split(r"[\\/]", base)[-1]
        base = re.sub(r"\.exe$", "", leaf, flags=re.I) or base
    low = base.lower()
    for key, name in APP_ALIAS.items():
        if low == key.lower():
            return name
    tail = base.rsplit(".", 1)[-1]
    return tail or base or "Windows"


def parse_payload(payload):
    """从 toast XML 里取标题 / 正文。"""
    if not payload:
        return "", ""
    if isinstance(payload, bytes):
        try:
            text = payload.decode("utf-8-sig", "ignore")
        except Exception:
            return "", ""
    else:
        text = str(payload)
    text = text.strip()
    if not text.startswith("<"):
        return "", ""
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return "", ""
    chunks = []
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] != "text":
            continue
        value = (el.text or "").strip()
        if value:
            chunks.append(value)
    if not chunks:
        return "", ""
    title = _clean(chunks[0], 80)
    body = _clean(" ".join(chunks[1:]), 160) if len(chunks) > 1 else ""
    return title, body


# ---------------------------------------------------------------- 主体

class NotifyCenter:
    """Windows 通知读取器。线程里定时轮询，对外只暴露快照。"""

    SOURCE = "Windows 通知中心"

    def __init__(self, interval=POLL_INTERVAL, db_dir=None):
        self.interval = interval
        self.db_dir = Path(db_dir) if db_dir else NOTIFY_DIR
        self.items = []          # 最新在前
        self.count = 0           # 通知中心里的条数
        self.ok = False          # 是否成功读到过
        self.error = ""
        self.at = 0.0
        self.read_ts = time.time()
        self.on_new = None
        self._seen = set()
        self._sig = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._read_state()

    # -- 状态持久化 ----------------------------------------------------
    def _state_file(self):
        try:
            import paths
            return paths.data_dir() / "notifications.json"
        except Exception:
            return Path(os.environ.get("APPDATA", Path.home())) / "VibeBoard" / "notifications.json"

    def _read_state(self):
        try:
            import json
            d = json.loads(self._state_file().read_text(encoding="utf-8"))
            ts = float(d.get("read_ts") or 0)
            if 0 < ts <= time.time() + 60:
                self.read_ts = ts
        except Exception:
            pass

    def _save_state(self):
        try:
            import json
            p = self._state_file()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"read_ts": self.read_ts}, ensure_ascii=False),
                         encoding="utf-8")
        except Exception:
            pass

    # -- 生命周期 ------------------------------------------------------
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="notify", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception as e:              # 读取失败不影响主链路
                self.error = str(e)
            self._stop.wait(self.interval)

    # -- 读库 ----------------------------------------------------------
    def _signature(self):
        sig = []
        for name in (DB_NAME, DB_NAME + "-wal"):
            p = self.db_dir / name
            try:
                st = p.stat()
                sig.append((st.st_size, int(st.st_mtime_ns)))
            except OSError:
                sig.append(None)
        return tuple(sig)

    def _snapshot_db(self):
        """把库（含 -wal/-shm）复制一份，避免直接锁住系统文件。"""
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        for name in (DB_NAME, DB_NAME + "-wal", DB_NAME + "-shm"):
            src = self.db_dir / name
            if not src.exists():
                continue
            dst = CACHE_DIR / name
            for attempt in range(3):
                try:
                    shutil.copyfile(src, dst)
                    break
                except (OSError, PermissionError):
                    if attempt == 2:
                        raise
                    time.sleep(0.08)
        return CACHE_DIR / DB_NAME

    def _rows(self):
        db = self._snapshot_db()
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=2.0)
        try:
            cur = con.execute(
                "SELECT n.Id, n.ArrivalTime, n.Payload, h.PrimaryId "
                "FROM Notification n LEFT JOIN NotificationHandler h "
                "ON h.RecordId = n.HandlerId "
                "ORDER BY n.ArrivalTime DESC LIMIT 120")
            return cur.fetchall()
        finally:
            con.close()

    def poll(self):
        # 通知库是 Windows 独有的，别的系统不去读，直接给一句说明
        if sys.platform != "win32":
            if self.ok or not self.error:
                self.ok = False
                self.error = "本机通知读取只支持 Windows"
                self.items = []
                self.count = 0
            return self.items
        sig = self._signature()
        if sig == self._sig:
            return self.items
        rows = self._rows()
        self._sig = sig

        now = time.time()
        was_ok = self.ok
        kept = []
        fresh = []
        for row in rows:
            try:
                nid, arrival, payload, primary = row
            except (TypeError, ValueError):
                continue
            ts = _filetime_to_ts(arrival)
            title, body = parse_payload(payload)
            if not title and not body:
                continue
            app = app_name(primary)
            if any(h in (primary or "").lower() for h in SKIP_HINTS):
                continue
            entry = {
                "id": int(nid or 0), "app": app, "app_id": primary or "",
                "title": title, "body": body, "ts": ts or now,
            }
            # 同一个应用连续两条一模一样（重试/重复推送），只留一条
            dup = False
            for prev in kept[:6]:
                if (prev["app"] == app and prev["title"] == title
                        and prev["body"] == body and prev["ts"] - entry["ts"] < 90):
                    dup = True
                    break
            if dup:
                continue
            kept.append(entry)
            if was_ok and entry["id"] not in self._seen:
                fresh.append(entry)

        with self._lock:
            self.items = kept[:MAX_ITEMS]
            self.count = len(kept)
            self.ok = True
            self.error = ""
            self.at = now
        self._seen = {e["id"] for e in kept} | set(list(self._seen)[-200:])

        if fresh and self.on_new:
            for e in fresh[:3]:
                try:
                    self.on_new(e)
                except Exception:
                    pass
        return self.items

    # -- 对外快照 ------------------------------------------------------
    def state(self, limit=12):
        with self._lock:
            limit = max(1, int(limit))
            items = list(self.items[:limit])
            total = self.count
            unread = sum(1 for e in self.items if e["ts"] > self.read_ts)
            ok, err, at = self.ok, self.error, self.at
        return {
            "ok": ok, "count": total, "unread": unread, "at": at,
            "error": err, "source": self.SOURCE,
            "read_ts": self.read_ts, "items": items,
        }

    def device(self):
        """给小屏的精简快照；没读到过就返回 None（设备显示「未开启」）。"""
        with self._lock:
            if not self.ok:
                return None
            items = []
            unread = 0
            for e in self.items[:DEVICE_ITEMS]:
                app = _clean(e["app"], 30)
                if not app:
                    continue
                title = _clean(e["title"], 55)
                # 有些应用把标题写成自己的名字（比如邮件客户端），去掉避免和小屏上的应用名重复
                if title.strip().lower() == app.strip().lower():
                    title = ""
                ts = int(e.get("ts") or 0)
                if ts > int(self.read_ts):
                    unread += 1
                items.append({"app": app, "title": title,
                              "body": _clean(e["body"], 70), "ts": ts})
            # 未读数要按整张通知列表算，不能只看设备上这几条
            total_unread = sum(1 for e in self.items if int(e.get("ts") or 0) > int(self.read_ts))
            return {"count": min(self.count, 9999), "unread": min(total_unread, 999),
                    "items": items}

    def mark_read(self):
        self.read_ts = time.time()
        self._save_state()
        return True

    def clear(self):
        """只清本地缓存，不动系统通知中心。"""
        with self._lock:
            self.items = []
            self.count = 0
        return True


# ---------------------------------------------------------------- 通用：事件型
#
# macOS 和 Linux 都没有「可以事后查询」的通知库：
# 通知是系统发给通知守护进程的一条消息，库是私有的或者根本不存在。
# 所以这两个平台只能拿实时事件，保留本次运行以来收到的那些。


class LiveNotify(NotifyCenter):
    """拿到一批新通知就并进列表；子类只要实现 _collect()。"""

    SOURCE = "系统通知"

    def __init__(self):
        super().__init__()
        self.items = []
        self.count = 0
        self.ok = False
        self.error = ""
        self._ids = []

    def _collect(self):
        """返回这一轮新出现的通知（最新在前）。"""
        return []

    def poll(self):
        try:
            rows = self._collect()
        except Exception as e:
            self.ok = False
            self.error = str(e)
            return self.items

        fresh = []
        for r in rows:
            key = r.get("id")
            if key is None or key in self._ids:
                continue
            self._ids.append(key)
            fresh.append(r)
        if len(self._ids) > 600:              # 只留最近的 id，别让内存一直涨
            self._ids = self._ids[-400:]

        if not self.ok:
            # 这一轮没报错，说明读通了；哪怕一条都没有，也算「已连接」
            self.ok = True
            self.error = ""
            self.at = time.time()

        if fresh:
            with self._lock:
                self.items = (fresh[::-1] + self.items)[:MAX_ITEMS]
                self.count = min(9999, self.count + len(fresh))
                self.ok = True
                self.error = ""
                self.at = time.time()
            for e in fresh[:3]:
                if self.on_new:
                    try:
                        self.on_new(e)
                    except Exception:
                        pass
        return self.items

    def clear(self):
        with self._lock:
            self.items = []
            self.count = 0
        self._ids = []
        return True


class LinuxNotify(LiveNotify):
    """Linux：旁听 D-Bus 上的 org.freedesktop.Notifications.Notify。

    不去抢通知守护进程的名字（那样会顶掉用户自己的通知），
    而是用 dbus-monitor 在会话总线上监听 Notify 调用。
    """

    SOURCE = "桌面通知（D-Bus）"

    def __init__(self):
        super().__init__()
        self._queue = queue.Queue()
        self._proc = None
        self._reader = None
        self._seq = 0
        self._fatal = ""

    def start(self):
        super().start()
        if self._reader and self._reader.is_alive():
            return
        self._reader = threading.Thread(target=self._listen, name="notify-dbus",
                                        daemon=True)
        self._reader.start()

    def _listen(self):
        exe = shutil.which("dbus-monitor")
        if not exe:
            self._fatal = "没找到 dbus-monitor（Debian/Ubuntu 上装 dbus 包就有）"
            self.ok = False
            return
        try:
            self._proc = subprocess.Popen(
                [exe, "--session",
                 "interface='org.freedesktop.Notifications',member='Notify'"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", bufsize=1)
        except Exception as e:
            self._fatal = "启动 dbus-monitor 失败：%s" % e
            self.ok = False
            return
        self._scan(self._proc.stdout)

    def _scan(self, lines):
        """逐行解析 dbus-monitor 的输出；一条消息以空行结束。"""
        args = []
        for line in lines:
            if line.startswith(("method call", "signal ", "method return", "error ")):
                args = []
                continue
            if not line.strip():
                if args:
                    self._emit(args)
                args = []
                continue
            # 只看消息的第一层参数，数组/字典里更深缩进的字符串不算
            m = re.match(r'^ {3}(string|uint32|int32|boolean|byte) (.*)$', line.rstrip("\n"))
            if m:
                args.append((m.group(1), m.group(2)))

    def _emit(self, args):
        strings = [v for t, v in args if t == "string"]
        # Notify 的参数顺序：app_name, replaces_id, app_icon, summary, body
        if len(strings) < 4:
            return
        app, _icon, title, body = strings[0], strings[1], strings[2], strings[3]
        title, body = _dbus_text(title), _dbus_text(body)
        if not title and not body:
            return
        app = _dbus_text(app) or "通知"
        self._seq += 1
        self._queue.put({"id": ("dbus", self._seq), "app": app, "app_id": app,
                         "title": title, "body": body, "ts": time.time()})

    def _collect(self):
        if self._fatal:
            raise RuntimeError(self._fatal)
        rows = []
        while True:
            try:
                rows.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return rows


def _dbus_text(s):
    """dbus-monitor 输出的字符串带引号和转义。"""
    if not s:
        return ""
    s = s.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        s = s[1:-1]
    return (s.replace('\\"', '"').replace("\\n", " ").replace("\\t", " ")
             .replace("\\\\", "\\")).strip()


class MacNotify(LiveNotify):
    """macOS：读通知中心自己的 SQLite。

    路径是 com.apple.notificationcenter/db2/db，record 表的 data 字段是 bplist，
    里面 req 段有标题和正文。系统默认不让普通进程读这个库，需要在
    「系统设置 → 隐私与安全性 → 完全磁盘访问权限」里勾上 VibeBoard。
    """

    SOURCE = "通知中心（macOS）"

    def __init__(self):
        super().__init__()
        self._denied = ""

    def _find_db(self):
        cands = [Path.home() / "Library" / "Group Containers"
                 / "group.com.apple.usernoted" / "db2" / "db"]
        for pat in ("/private/var/folders/*/*/0/com.apple.notificationcenter/db2/db",
                    "/var/folders/*/*/0/com.apple.notificationcenter/db2/db"):
            cands += [Path(p) for p in glob.glob(pat)]
        for p in cands:
            if p.exists():
                return p
        return None

    def _snapshot(self):
        src = self._find_db()
        if not src:
            raise RuntimeError("没找到通知中心数据库，通常是没给「完全磁盘访问权限」")
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        dst = CACHE_DIR / "mac_notifications.db"
        for suffix in ("", "-wal", "-shm"):
            s = Path(str(src) + suffix)
            if s.exists():
                try:
                    shutil.copy2(s, Path(str(dst) + suffix))
                except OSError as e:
                    raise RuntimeError("复制通知数据库失败（%s），请检查「完全磁盘访问权限」" % e)
        return dst

    def _collect(self):
        db = self._snapshot()
        try:
            con = sqlite3.connect("file:%s?mode=ro" % quote(str(db)), uri=True,
                                  timeout=2.0)
        except Exception as e:
            raise RuntimeError("打不开通知数据库（%s）" % e)
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(record)")]
            if not cols:
                raise RuntimeError("通知库里没有 record 表（系统版本可能变了）")
            idc = "rec_id" if "rec_id" in cols else cols[0]
            datec = next((c for c in ("delivered_date", "deliveredDate", "date")
                          if c in cols), None)
            order = " ORDER BY %s DESC" % datec if datec else ""
            sel = "%s, data" % idc + (", %s" % datec if datec else "")
            rows = con.execute("SELECT %s FROM record%s LIMIT 40" % (sel, order)).fetchall()
        except sqlite3.OperationalError as e:
            raise RuntimeError("读通知数据库失败（%s），多半是缺「完全磁盘访问权限」" % e)
        finally:
            con.close()

        out = []
        for row in rows:
            rid, blob = row[0], row[1]
            ts = _apple_ts(row[2]) if len(row) > 2 else 0
            try:
                d = plistlib.loads(blob)
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            req = d.get("req") or {}
            if not isinstance(req, dict):
                continue
            title = _plain(req.get("tit"))
            body = _plain(req.get("body"))
            if not title and not body:
                continue
            app = _plain(d.get("app")) or "通知"
            app = app.rsplit(".", 1)[-1].replace("-", " ").title() or app
            out.append({"id": ("mac", rid), "app": app, "app_id": _plain(d.get("app")),
                        "title": title, "body": body,
                        "ts": ts or time.time()})
        return out


def _plain(v):
    """bplist 里的值可能是字符串、字节或缺失。"""
    if isinstance(v, bytes):
        try:
            return v.decode("utf-8", "ignore").strip()
        except Exception:
            return ""
    if isinstance(v, str):
        return v.strip()
    return ""


def _apple_ts(v):
    """Core Data 时间：2001-01-01 起的秒（有的版本是纳秒）。"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0
    if x > 1e12:            # 纳秒
        x /= 1e9
    if x <= 0:
        return 0
    return int(x + 978307200)


# ---------------------------------------------------------------- 单例

_default = None
_default_lock = threading.Lock()


def hint():
    """界面上那句「怎么读到的」说明，按平台给。"""
    if sys.platform == "win32":
        return "直接读取系统通知库，不需要安装组件或插件。"
    if sys.platform == "darwin":
        return ("读取 macOS 通知中心的数据库；首次使用要在「系统设置 → 隐私与安全性 → "
                "完全磁盘访问权限」里勾上 VibeBoard。")
    return ("旁听 D-Bus 上的桌面通知，不替换系统通知守护进程；"
            "只显示本次登录之后收到的那些。")


def default():
    global _default
    with _default_lock:
        if _default is None:
            if sys.platform == "win32":
                _default = NotifyCenter()
            elif sys.platform == "darwin":
                _default = MacNotify()
            else:
                _default = LinuxNotify()
        return _default


def snapshot():
    """兼容旧调用：返回小屏用的精简快照。"""
    try:
        center = default()
        if not center.ok:
            center.poll()
        return center.device()
    except Exception:
        return None


def read_notifications():
    return snapshot()


if __name__ == "__main__":
    c = NotifyCenter()
    c.poll()
    print("ok=%s count=%s error=%s" % (c.ok, c.count, c.error))
    for it in c.items[:10]:
        print("%-14s %s | %s" % (it["app"], it["title"], it["body"][:40]))
