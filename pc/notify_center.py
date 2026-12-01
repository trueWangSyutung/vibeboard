#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读取 Windows 通知中心。

不用装 MSIX、不用签名证书、不用任何插件：
Windows 把通知都存在 ``%LOCALAPPDATA%\\Microsoft\\Windows\\Notifications\\wpndatabase.db``
（SQLite），这里定时把库文件快照到临时目录，再解析 ``Notification`` 表里的 toast XML。

这样普通（未打包）的 Python 进程也能拿到通知——这正是系统 API
``UserNotificationListener`` 对非商店应用不开放的那部分能力。
"""

import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path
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
            "error": err, "source": "Windows 通知中心",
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


# ---------------------------------------------------------------- 单例

_default = None
_default_lock = threading.Lock()


def default():
    global _default
    with _default_lock:
        if _default is None:
            _default = NotifyCenter()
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
