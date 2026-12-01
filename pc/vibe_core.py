#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VibeBoard 核心：状态机 + 设备链路。

- Store：把“事件”聚合成一台设备需要的快照（与固件协议一致，无 UI 依赖）
- DeviceLink：自动找板子、每秒推送一帧快照
- 协议常量与格式化工具
"""

import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from collections import deque
from pathlib import Path
from notify_center import read_notifications

PROTOCOL_VERSION = 2
MAX_AGENTS = 12
MAX_LINE = 6144          # 设备端 VIBE_MAX_LINE 同步放大；多页协议要带新闻标题
ESP_VID = 0x303A

IDLE, WORKING, NEEDS_YOU, ERROR, DONE = "idle", "working", "needs_you", "error", "done"

STATUS_PRIORITY = {NEEDS_YOU: 0, ERROR: 1, WORKING: 2, DONE: 3, IDLE: 4}

STATUS_TEXT = {
    IDLE: "空闲",
    WORKING: "运行中",
    NEEDS_YOU: "等待你",
    ERROR: "出错",
    DONE: "已完成",
}

# 这些工具名意味着“在等用户回答 / 授权”
ASK_TOOLS = {
    "askuserquestion", "ask_user_question", "askfollowupquestion",
    "exitplanmode", "exit_plan_mode", "request_approval", "requestpermission",
    "confirm", "permission", "elicitation",
}

NEEDS_WORDS = ("permission", "approval", "approve", "confirm", "authorize",
               "waiting", "input", "question", "permission_request")


# ---------------------------------------------------------------- 小工具

def short(s, n):
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[: max(0, n - 1)] + "…"


def fmt_dur(sec):
    sec = int(max(0, sec))
    if sec < 60:
        return f"{sec}s"
    m, s = divmod(sec, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"


def project_name(cwd):
    if not cwd:
        return "workspace"
    name = re.split(r"[\\/]+", str(cwd).rstrip("\\/"))[-1]
    return name or "workspace"


# ---------------------------------------------------------------- 状态机

class Store:
    """把平台上来的事件收敛成“每个会话一行”的状态。"""

    def __init__(self, done_hold=8.0, idle_ttl=6 * 3600.0, keep_needs_window=4.0):
        self.lock = threading.RLock()
        self.agents = {}          # key -> dict
        self.quota = {}           # platform -> int
        self.events = 0
        self.done_hold = done_hold
        self.idle_ttl = idle_ttl
        self.keep_needs_window = keep_needs_window
        self.history = deque(maxlen=300)   # 给界面用的动态流水
        self.seq = 0
        self.completed = 0                 # 本次运行完成的任务数
        self._usage_day = ""
        self._usage_seen = set()
        self._usage = {"tokens": 0, "calls": 0}

    def _reset_usage_day(self, day):
        if day != self._usage_day:
            self._usage_day = day
            self._usage_seen.clear()
            self._usage = {"tokens": 0, "calls": 0}

    def record_usage(self, key, timestamp, *, tokens=0, calls=0):
        if not (tokens or calls) or not key:
            return
        try:
            if isinstance(timestamp, str):
                stamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                day = stamp.astimezone().date().isoformat()
            else:
                value = timestamp / 1000 if timestamp > 100000000000 else timestamp
                day = datetime.fromtimestamp(value).date().isoformat()
        except (ValueError, TypeError, OSError, OverflowError):
            return
        today = datetime.now().date().isoformat()
        if day != today:
            return
        with self.lock:
            self._reset_usage_day(today)
            if key not in self._usage_seen:
                self._usage_seen.add(key)
                self._usage["tokens"] += tokens
                self._usage["calls"] += calls

    def usage(self):
        with self.lock:
            self._reset_usage_day(datetime.now().date().isoformat())
            return dict(self._usage, date=self._usage_day)

    # -- 内部 ----------------------------------------------------------
    @staticmethod
    def make_key(platform, raw):
        sid = (raw.get("session_id") or raw.get("sessionId") or raw.get("id")
               or raw.get("conversation_id") or "default")
        if platform in ("codex", "trae"):   # 会话 id 本身唯一，避免同一会话因工作目录变化裂成两张卡
            return f"{platform}:{sid}"
        return f"{platform}:{project_name(raw.get('cwd') or raw.get('workspace') or '')}:{sid}"

    def _history(self, a, action, ev):
        self.seq += 1
        self.history.appendleft({
            "seq": self.seq,
            "t": time.time(),
            "platform": a["platform"],
            "name": a["name"],
            "project": a["project"],
            "status": a["status"],
            "action": action or a["action"],
            "event": ev,
        })

    # -- 主入口 --------------------------------------------------------
    def feed(self, platform, raw):
        now = time.time()
        key = self.make_key(platform, raw)
        ev = (raw.get("hook_event_name") or raw.get("event")
              or raw.get("event_name") or raw.get("type") or "")

        with self.lock:
            self.events += 1
            if ev in ("SessionEnd", "session_end"):
                self.agents.pop(key, None)
                return

            a = self.agents.get(key)
            if a is None:
                a = {
                    "key": key,
                    "id": key,
                    "platform": platform,
                    "name": raw.get("_name") or platform,
                    "project": short(project_name(raw.get("cwd") or raw.get("workspace") or ""), 24),
                    "status": IDLE,
                    "action": "",
                    "model": "",
                    "tool": "",
                    "started": None,
                    "finished": None,
                    "needs_at": 0.0,
                    "updated": now,
                    "last_event": "",
                }
                self.agents[key] = a
            else:
                if raw.get("_name"):
                    a["name"] = raw["_name"]

            a["last_event"] = ev or a["last_event"]
            a["updated"] = now

            model = raw.get("model") or raw.get("model_name") or ""
            if isinstance(model, str) and model:
                a["model"] = short(model, 24)

            before = (a["status"], a["action"])
            self._apply(a, ev, raw, now)

            q = raw.get("quota")
            if isinstance(q, dict):
                for k, v in q.items():
                    if isinstance(v, (int, float)):
                        self.quota[str(k)] = max(0, min(100, int(v)))

            if (a["status"], a["action"]) != before:
                if a["status"] == DONE:
                    self.completed += 1
                self._history(a, a["action"], ev)

            # 清掉太旧的空闲会话
            for k in [k for k, x in self.agents.items()
                      if x["status"] == IDLE and now - x["updated"] > self.idle_ttl]:
                self.agents.pop(k, None)

    def _apply(self, a, ev, raw, now):
        tool = raw.get("tool_name") or raw.get("tool") or ""
        tool_l = str(tool).lower()

        if ev in ("SessionStart", "session_start"):
            a["status"] = IDLE
            a["action"] = raw.get("_label") or "会话开始"
            a["started"] = None
            a["finished"] = None

        elif ev in ("UserPromptSubmit", "user_prompt_submit", "BeforeAgent"):
            a["status"] = WORKING
            a["action"] = "理解你的需求"
            a["tool"] = ""
            a["started"] = a["started"] or now
            a["finished"] = None

        elif ev in ("PreToolUse", "pre_tool_use", "BeforeTool"):
            a["tool"] = short(tool, 20)
            if tool_l in ASK_TOOLS:
                a["status"] = NEEDS_YOU
                a["action"] = "等待你的选择"
                a["needs_at"] = now
            else:
                a["status"] = WORKING
                a["action"] = str(raw.get("_label") or (f"调用 {short(tool, 18)}" if tool else "执行工具"))
                a["started"] = a["started"] or now
                a["finished"] = None

        elif ev in ("PostToolUse", "post_tool_use", "AfterTool"):
            if a["status"] != NEEDS_YOU or raw.get("_resolves_input"):
                a["status"] = WORKING
                a["action"] = str(raw.get("_label") or (f"{short(tool, 18)} 完成" if tool else "执行工具"))
                a["started"] = a["started"] or now

        elif ev in ("Notification", "notification"):
            nt = " ".join(str(raw.get(k) or "") for k in
                          ("notification_type", "notificationType", "subtype", "message", "text")).lower()
            if any(w in nt for w in NEEDS_WORDS) or not nt:
                a["status"] = NEEDS_YOU
                a["action"] = short(raw.get("message") or "等待你的确认", 20)
                a["needs_at"] = now
            else:
                a["status"] = DONE
                a["action"] = "已完成"
                a["finished"] = now

        elif ev in ("PermissionRequest", "permission_request",
                    "PermissionDenied", "permission_denied"):
            a["status"] = NEEDS_YOU
            a["action"] = "需要你的授权"
            a["needs_at"] = now

        elif ev in ("StopFailure", "stop_failure", "PostToolUseFailure", "post_tool_use_failure",
                    "Error", "AgentError"):
            a["status"] = ERROR
            a["action"] = short(str(raw.get("error") or raw.get("message") or "执行失败"), 22)
            a["finished"] = now

        elif ev in ("Stop", "stop", "AgentStop", "agent_stop"):
            if a["status"] == NEEDS_YOU and now - a["needs_at"] < self.keep_needs_window:
                a["action"] = "等待你的确认"
            else:
                a["status"] = DONE
                a["action"] = raw.get("_label") or "任务完成"
                a["finished"] = now
                a["hold"] = raw.get("_hold") or 0

        elif ev in ("SessionEnd", "session_end"):
            a["status"] = IDLE
            a["action"] = "会话结束"

    # -- 对外 ----------------------------------------------------------
    def snapshot(self):
        now = time.time()
        with self.lock:
            for a in self.agents.values():
                hold = a.get("hold") or self.done_hold
                if a["status"] == DONE and a["finished"] and now - a["finished"] > hold:
                    a["status"] = IDLE
                    a["action"] = ""

            items = sorted(self.agents.values(),
                           key=lambda a: (STATUS_PRIORITY.get(a["status"], 9), -a["updated"]))
            out = []
            for a in items[:MAX_AGENTS]:
                out.append({
                    "id": a["id"],
                    "name": a["name"],
                    "project": a["project"],
                    "status": a["status"],
                    "meta": self._meta(a, now),
                    "action": a["action"],
                    "model": a["model"],
                    "platform": a["platform"],
                    "since": a["updated"],
                })
            quota = dict(self.quota)
        return out, quota

    def status_of(self, key):
        with self.lock:
            a = self.agents.get(key)
            return a["status"] if a else ""

    def counts(self):
        with self.lock:
            agents = list(self.agents.values())
        c = {IDLE: 0, WORKING: 0, NEEDS_YOU: 0, ERROR: 0, DONE: 0}
        for a in agents:
            c[a["status"]] = c.get(a["status"], 0) + 1
        return c

    def reset(self):
        with self.lock:
            self.agents.clear()
            self.quota.clear()
            self.history.clear()

    def drop(self, agent_id):
        with self.lock:
            self.agents.pop(agent_id, None)

    @staticmethod
    def _meta(a, now):
        st = a["status"]
        if st == WORKING and a["started"]:
            return "已运行 " + fmt_dur(now - a["started"])
        if st == NEEDS_YOU:
            return ("已等待 " + fmt_dur(now - a["needs_at"])) if a["needs_at"] else "等你操作"
        if st == DONE and a["finished"]:
            return time.strftime("%H:%M", time.localtime(a["finished"])) + " 完成"
        if st == ERROR and a["finished"]:
            return time.strftime("%H:%M", time.localtime(a["finished"])) + " 出错"
        if st == IDLE and a["updated"]:
            return fmt_dur(now - a["updated"]) + " 前活跃"
        return ""


# ---------------------------------------------------------------- 串口枚举

def list_ports_safe():
    """[(device, description, vid, pid)]；没有 pyserial 时读注册表兜底。"""
    try:
        from serial.tools import list_ports
        return [(p.device, p.description or "", p.vid, p.pid) for p in list_ports.comports()]
    except Exception:
        pass

    if sys.platform == "win32":
        return _win_ports()
    out = []
    for pat in ("/dev/ttyACM*", "/dev/ttyUSB*"):
        out += [(str(p), str(p), None, None) for p in sorted(Path("/").glob(pat.lstrip("/")))]
    return out


def _win_active_ports():
    out = {}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DEVICEMAP\SERIALCOMM") as k:
            i = 0
            while True:
                try:
                    name, port, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                out[str(port)] = str(name)
    except OSError:
        pass
    return out


def _win_vidpid_map():
    out = {}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Enum\USB") as root:
            i = 0
            while True:
                try:
                    vid_key = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                m = re.match(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", vid_key)
                vid = int(m.group(1), 16) if m else None
                pid = int(m.group(2), 16) if m else None
                with winreg.OpenKey(root, vid_key) as vk:
                    j = 0
                    while True:
                        try:
                            inst = winreg.EnumKey(vk, j)
                        except OSError:
                            break
                        j += 1
                        try:
                            with winreg.OpenKey(vk, inst + r"\Device Parameters") as dp:
                                port, _ = winreg.QueryValueEx(dp, "PortName")
                                out[str(port)] = (vid, pid)
                        except OSError:
                            continue
    except OSError:
        pass
    return out


def _win_ports():
    active = _win_active_ports()
    if active:
        vp = _win_vidpid_map()
        return [(port, dev, *vp.get(port, (None, None)))
                for port, dev in sorted(active.items())]
    return [(port, "USB", vid, pid) for port, (vid, pid) in sorted(_win_vidpid_map().items())]


def candidate_ports():
    """优先返回 Espressif 原生 USB 口。"""
    ports = list_ports_safe()
    esp = [p for p in ports if p[2] == ESP_VID]
    if esp:
        return esp
    usb_like = [p for p in ports if "usb" in (p[1] or "").lower()
                or "cdc" in (p[1] or "").lower() or "串行" in (p[1] or "")]
    return usb_like or ports


# ---------------------------------------------------------------- 设备链路

class SerialLink:
    """写设备：优先 pyserial，没有就用原生句柄（Windows / POSIX 都行）。"""

    def __init__(self, port=None, baud=115200):
        self.port = port
        self.baud = baud
        self.ser = None
        self.fd = None

    def open(self):
        if self.ser or self.fd is not None:
            return
        port = self.port or (candidate_ports() or [(None,)])[0][0]
        if not port:
            raise OSError("没有检测到设备")
        self.port = port

        try:
            import serial
            self.ser = serial.Serial(port, self.baud, timeout=0.2, write_timeout=2,
                                     dsrdtr=False, rtscts=False)
        except ImportError:
            if sys.platform == "win32":
                self.fd = os.open("\\\\.\\" + port, os.O_RDWR | getattr(os, "O_BINARY", 0))
            else:
                self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY)

    def write(self, data):
        if self.ser:
            self.ser.write(data)
            self.ser.flush()
        elif self.fd is not None:
            os.write(self.fd, data)

    def write_stream(self, data):
        """连发大量数据时用：不逐块 flush，交给驱动缓冲（照片 / 固件）"""
        if self.ser:
            self.ser.write(data)
        elif self.fd is not None:
            os.write(self.fd, data)

    def close(self):
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass
        try:
            if self.fd is not None:
                os.close(self.fd)
        except Exception:
            pass
        self.ser = None
        self.fd = None

    def read_lines(self):
        """读设备回传的日志（USB-Serial-JTAG 是全双工，日志和数据同一个口）。"""
        if not self.ser:
            return []
        try:
            n = self.ser.in_waiting
            if not n:
                return []
            data = self.ser.read(n)
        except Exception:
            return []
        self._rx = getattr(self, "_rx", b"") + data
        out = []
        while b"\n" in self._rx:
            line, self._rx = self._rx.split(b"\n", 1)
            text = line.decode("utf-8", "replace").strip()
            if text:
                out.append(text)
        if len(self._rx) > 8192:
            self._rx = b""
        return out

    @property
    def is_open(self):
        return bool(self.ser) or self.fd is not None


def build_frame(agents, quota, usage=None, notifications=None, extra=None):
    """一帧状态快照。extra 里是时钟 / 天气 / 新闻列表这些页面数据。"""
    payload = {"v": PROTOCOL_VERSION, "ts": int(time.time()),
               "agents": list(agents), "quota": quota}
    if usage:
        payload["usage"] = usage
    if notifications is not None:
        payload["notifications"] = notifications
    if extra:
        for key, value in extra.items():
            if value:
                payload[key] = value

    def encode():
        return (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

    data = encode()
    # 超长先砍资讯，再砍通知，最后才动 Agent 卡片——看板是主页面
    while len(data) > MAX_LINE:
        if payload.get("news", {}).get("items"):
            payload["news"]["items"].pop()
        elif payload.get("notifications", {}).get("items"):
            payload["notifications"]["items"].pop()
        elif payload["agents"]:
            payload["agents"].pop()
        else:
            break
        data = encode()
    return data


class DeviceLink(threading.Thread):
    """后台把快照推给屏幕。状态变化通过回调通知界面。"""

    def __init__(self, store, interval=1.0, on_state=None, frame_builder=None):
        super().__init__(daemon=True)
        self.store = store
        self.interval = interval
        self.on_state = on_state
        self.frame_builder = frame_builder      # () -> (bytes, timeout_flag) 或 None
        self.on_command = None                  # (dict) -> None，设备上行的操作
        self._stop = threading.Event()
        self._write_lock = threading.Lock()
        self.link = SerialLink()
        self.state = "off"          # off / connected / error
        self.error = ""
        self.frames = 0
        self._last_retry = 0.0
        self.on_log = None          # 设备日志回调 (text)
        self.blob_busy = threading.Event()   # 大块传输期间暂停周期快照

    def run(self):
        while not self._stop.is_set():
            try:
                if not self.link.is_open:
                    if time.time() - self._last_retry < 2.5:
                        self._stop.wait(0.4)
                        continue
                    self._last_retry = time.time()
                    self.link.close()
                    self.link.open()

                if self.blob_busy.is_set():
                    self._stop.wait(0.05)
                    continue

                data = None
                if self.frame_builder:
                    data = self.frame_builder()
                if data is None:
                    agents, quota = self.store.snapshot()
                    data = build_frame(agents, quota, self.store.usage(), read_notifications())
                self.send_frame(data)
                self.frames += 1
                if self.state != "connected":
                    self.state = "connected"
                    self.error = ""
                    self._emit()
                for line in self.link.read_lines():
                    self._handle_line(line)
                self._stop.wait(self.interval)
            except Exception as e:
                self.link.close()
                self.link.port = None          # 下次重新枚举，兼容重新插拔后端口变化
                if self.state != "error" or str(e) != self.error:
                    self.state = "error"
                    self.error = str(e)
                    self._emit()
                self._stop.wait(2.0)

    def send_frame(self, data):
        """线程安全地写一行（快照和按需响应可能来自不同线程）。"""
        if not data:
            return False
        with self._write_lock:
            self.link.write(data)
        return True

    def send_blob(self, header, data, footer=None, chunk=2048, pace=0.002,
                  on_progress=None):
        """连续流：一行 JSON 头 + 定长裸数据 +（可选）一行 JSON 尾。

        整个过程独占写锁并挂起周期快照，否则 1 秒一帧的状态包会插进二进制流里，
        设备那边就会把 JSON 当成像素写进去。
        """
        import zlib
        body = memoryview(data)
        head = dict(header)
        head.setdefault("v", PROTOCOL_VERSION)
        head["len"] = len(body)
        head["crc"] = zlib.crc32(data) & 0xFFFFFFFF
        ok = False
        self.blob_busy.set()
        try:
            with self._write_lock:
                self.link.write((json.dumps(head, ensure_ascii=False,
                                            separators=(",", ":")) + "\n").encode("utf-8"))
                total = max(1, len(body))
                for i in range(0, len(body), chunk):
                    self.link.write_stream(body[i:i + chunk])
                    if pace:
                        time.sleep(pace)
                    if on_progress and (i // chunk) % 16 == 0:
                        try:
                            on_progress(min(99, int(i * 100 / total)))
                        except Exception:
                            pass
                self.link.write_stream(b"")
                if footer is not None:
                    self.link.write((json.dumps(footer, ensure_ascii=False,
                                                separators=(",", ":")) + "\n").encode("utf-8"))
            ok = True
        except Exception as e:
            self.error = str(e)
            log.warning("大块传输失败：%s", e)
        finally:
            self.blob_busy.clear()
        return ok

    def send_json(self, obj):
        try:
            return self.send_frame((json.dumps(obj, ensure_ascii=False,
                                               separators=(",", ":")) + "\n").encode("utf-8"))
        except Exception:
            return False

    def _handle_line(self, line):
        if line.startswith("{"):
            try:
                cmd = json.loads(line)
            except Exception:
                cmd = None
            if isinstance(cmd, dict):
                if self.on_command:
                    try:
                        self.on_command(cmd)
                    except Exception:
                        log.debug("处理设备命令失败", exc_info=True)
                return
        if self.on_log:
            try:
                self.on_log(line)
            except Exception:
                pass

    def _emit(self):
        if self.on_state:
            try:
                self.on_state(self.state, self.error)
            except Exception:
                pass

    def stop(self):
        self._stop.set()
