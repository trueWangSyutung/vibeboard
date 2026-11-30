#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
VibeBoard PC 端聚合器 (Wire Protocol v1)

职责：
  1. 接收各 AI 平台 Hook 推送的事件  ->  HTTP POST http://127.0.0.1:8737/event
  2. 按 (平台, 项目, 会话) 维护状态机
  3. 每秒生成一次完整快照，通过 USB CDC 以 JSON Lines 写到设备

用法：
  python vibe-aggregator.py                     # 自动找板子并推送
  python vibe-aggregator.py --port COM4         # 手动指定串口
  python vibe-aggregator.py --dry-run           # 不接设备，只在控制台打印
  python vibe-aggregator.py --list-ports        # 看看有哪些串口可用

串口依赖是可选的：
  装了 pyserial 就用它；没装也能跑——Windows 下直接用 os.open("\\\\.\\COM4") 写 CDC，
  Linux/macOS 退化为 /dev/ttyACM*。CDC 的波特率是形式值，不配置也能正常通信。
"""

import argparse
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

# ---------------------------------------------------------------- 常量

PROTOCOL_VERSION = 1
MAX_AGENTS = 12          # 与固件 VIBE_MAX_AGENTS 一致
MAX_LINE = 4096          # 协议建议的最大行长度

IDLE, WORKING, NEEDS_YOU, ERROR, DONE = "idle", "working", "needs_you", "error", "done"

STATUS_PRIORITY = {NEEDS_YOU: 0, ERROR: 1, WORKING: 2, DONE: 3, IDLE: 4}

# 平台 ID -> 设备上显示的名字（设备字体是常用字子集，名字尽量短）
PLATFORM_NAME = {
    "trae": "Trae",
    "qwen": "通义灵码",
    "qoder": "Qoder",
    "kimi": "Kimi",
    "claude": "Claude",
    "codex": "Codex",
    "unknown": "Agent",
}

# 这些工具名通常意味着“在等用户回答/授权”
ASK_TOOLS = {
    "askuserquestion", "ask_user_question", "askfollowupquestion",
    "exitplanmode", "exit_plan_mode", "request_approval", "requestpermission",
    "confirm", "permission", "elicitation",
}

# 通知里出现这些词，判为“等你确认”而不是“任务完成”
NEEDS_WORDS = ("permission", "approval", "approve", "confirm", "authorize",
               "waiting", "input", "question", "permission_request")


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def short(s, n):
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------------------------------------------------------- 平台识别

def infer_platform(raw, header=None, query=None, default="unknown"):
    """尽量判断事件来自哪个平台。优先级：显式字段 > 请求头 > 查询参数 > 字段特征。"""
    for key in ("platform", "_platform", "source", "client"):
        v = raw.get(key)
        if isinstance(v, str) and v.strip():
            return norm_platform(v)

    if header:
        return norm_platform(header)
    if query:
        return norm_platform(query)

    # 特征推断
    cwd = (raw.get("cwd") or raw.get("workspace") or raw.get("project_dir") or "")
    cwd_l = cwd.lower().replace("\\", "/")
    if "/.trae" in cwd_l or raw.get("trae_version"):
        return "trae"
    if "/.qwen" in cwd_l or raw.get("qwen_version"):
        return "qwen"
    if "/.qoder" in cwd_l or raw.get("qoder_version"):
        return "qoder"
    if "/.kimi" in cwd_l or raw.get("kimi_version"):
        return "kimi"
    if raw.get("hook_event_name") and raw.get("transcript_path"):
        return "claude"
    if raw.get("session_id") and raw.get("tool_name") and raw.get("cwd"):
        return "claude"
    return default


def norm_platform(name):
    n = (name or "").strip().lower()
    for key in PLATFORM_NAME:
        if key in n:
            return key
    if "灵码" in n or "lingma" in n:
        return "qwen"
    return "unknown"


# ---------------------------------------------------------------- 状态机

class Store:
    def __init__(self, done_hold=8.0, idle_ttl=1800.0, keep_needs_window=4.0):
        self.lock = threading.Lock()
        self.agents = {}           # key -> dict
        self.quota = {}            # platform -> int
        self.events = 0
        self.done_hold = done_hold
        self.idle_ttl = idle_ttl
        self.keep_needs_window = keep_needs_window

    # -- 工具 ----------------------------------------------------------
    @staticmethod
    def make_key(platform, raw):
        sid = (raw.get("session_id") or raw.get("sessionId") or raw.get("id")
               or raw.get("conversation_id") or "default")
        cwd = raw.get("cwd") or raw.get("workspace") or raw.get("project_dir") or ""
        project = ""
        if cwd:
            project = re.split(r"[\\/]+", str(cwd).rstrip("\\/"))[-1]
        project = project or raw.get("project") or "workspace"
        return f"{platform}:{project}:{sid}"

    # -- 主入口 --------------------------------------------------------
    def feed(self, platform, raw):
        now = time.time()
        rid = (raw.get("session_id") or raw.get("sessionId") or raw.get("id")
               or raw.get("conversation_id") or "default")
        cwd = raw.get("cwd") or raw.get("workspace") or raw.get("project_dir") or ""
        project = ""
        if cwd:
            project = re.split(r"[\\/]+", str(cwd).rstrip("\\/"))[-1]
        project = project or raw.get("project") or "workspace"
        key = f"{platform}:{project}:{rid}"

        ev = (raw.get("hook_event_name") or raw.get("event")
              or raw.get("event_name") or raw.get("type") or "")

        with self.lock:
            self.events += 1
            if ev == "SessionEnd" or raw.get("event") == "session_end":
                self.agents.pop(key, None)
                return

            a = self.agents.get(key)
            if a is None:
                a = {
                    "key": key,
                    "id": key,
                    "platform": platform,
                    "name": PLATFORM_NAME.get(platform, PLATFORM_NAME["unknown"]),
                    "project": short(project, 24),
                    "status": IDLE,
                    "action": "",
                    "model": "",
                    "tool": "",
                    "started": None,      # working 起点
                    "finished": None,     # done 时刻
                    "needs_at": 0.0,      # 最近一次 needs_you 的时刻
                    "updated": now,
                    "last_event": "",
                }
                self.agents[key] = a

            a["last_event"] = ev or a["last_event"]
            a["updated"] = now

            model = raw.get("model") or raw.get("model_name") or ""
            if isinstance(model, str) and model:
                a["model"] = short(model, 24)

            self._apply(a, ev, raw, now)

            # 事件里带配额就合并
            q = raw.get("quota")
            if isinstance(q, dict):
                for k, v in q.items():
                    if isinstance(v, (int, float)):
                        self.quota[norm_platform(str(k))] = max(0, min(100, int(v)))

            # 太旧的 idle 会话清掉，别在屏幕上堆僵尸卡
            for k in [k for k, x in self.agents.items()
                      if x["status"] == IDLE and now - x["updated"] > self.idle_ttl]:
                self.agents.pop(k, None)

    def _apply(self, a, ev, raw, now):
        tool = raw.get("tool_name") or raw.get("tool") or ""
        tool_l = tool.lower()

        if ev == "SessionStart" or ev == "session_start":
            a["status"] = IDLE
            a["action"] = "会话开始"
            a["started"] = None
            a["finished"] = None

        elif ev in ("UserPromptSubmit", "user_prompt_submit", "BeforeAgent"):
            a["status"] = WORKING
            a["action"] = "处理提示"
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
                a["action"] = f"调用 {short(tool, 18)}" if tool else "执行工具"
                a["started"] = a["started"] or now
                a["finished"] = None

        elif ev in ("PostToolUse", "post_tool_use", "AfterTool"):
            if a["status"] != NEEDS_YOU:
                a["status"] = WORKING
                a["action"] = f"{short(tool, 18)} 完成" if tool else "执行工具"
                a["started"] = a["started"] or now

        elif ev in ("Notification", "notification"):
            nt = " ".join(str(raw.get(k) or "") for k in
                          ("notification_type", "notificationType", "subtype", "message", "text")).lower()
            if any(w in nt for w in NEEDS_WORDS) or not nt:
                a["status"] = NEEDS_YOU
                a["action"] = "等待确认"
                a["needs_at"] = now
            else:
                a["status"] = DONE
                a["action"] = "通知"
                a["finished"] = now

        elif ev in ("PermissionRequest", "permission_request",
                    "PermissionDenied", "permission_denied"):
            a["status"] = NEEDS_YOU
            a["action"] = "需要权限"
            a["needs_at"] = now

        elif ev in ("StopFailure", "stop_failure", "PostToolUseFailure", "post_tool_use_failure",
                    "Error", "AgentError"):
            a["status"] = ERROR
            a["action"] = short(str(raw.get("error") or raw.get("message") or "执行失败"), 22)
            a["finished"] = now

        elif ev in ("Stop", "stop", "AgentStop", "agent_stop"):
            # Stop 正常结束 -> done；但如果刚刚才需要用户介入（Stop 被阻断），保持 needs_you
            if a["status"] == NEEDS_YOU and now - a["needs_at"] < self.keep_needs_window:
                a["action"] = "等待确认"
            else:
                a["status"] = DONE
                a["action"] = "完成"
                a["finished"] = now

        elif ev in ("SessionEnd", "session_end"):
            a["status"] = IDLE
            a["action"] = "会话结束"

        elif ev:
            # 未识别事件不改变状态，只记录，方便排查
            pass

    # -- 快照 ----------------------------------------------------------
    def snapshot(self):
        now = time.time()
        with self.lock:
            # done 短暂保持后回到 idle
            for a in self.agents.values():
                if a["status"] == DONE and a["finished"] and now - a["finished"] > self.done_hold:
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
                })
            quota = dict(self.quota)
        return out, quota

    @staticmethod
    def _meta(a, now):
        st = a["status"]
        if st == WORKING and a["started"]:
            return "运行 " + fmt_dur(now - a["started"])
        if st == NEEDS_YOU:
            if a["needs_at"]:
                return "等待 " + fmt_dur(now - a["needs_at"])
            return "等你操作"
        if st == DONE and a["finished"]:
            return "完成于 " + time.strftime("%H:%M", time.localtime(a["finished"]))
        if st == ERROR and a["finished"]:
            return "出错于 " + time.strftime("%H:%M", time.localtime(a["finished"]))
        if st == IDLE and a["updated"]:
            return fmt_dur(now - a["updated"]) + " 前活跃"
        return ""


def fmt_dur(sec):
    sec = int(max(0, sec))
    if sec < 60:
        return f"{sec}s"
    m, s = divmod(sec, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"


# ---------------------------------------------------------------- HTTP 接收

class Handler(BaseHTTPRequestHandler):
    store = None
    raw_log = None
    verbose = True

    protocol_version = "HTTP/1.1"

    def _reply(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/state", "/snapshot"):
            agents, quota = self.store.snapshot()
            self._reply(200, {"v": PROTOCOL_VERSION, "ts": int(time.time()),
                              "agents": agents, "quota": quota})
        elif u.path in ("/", "/health"):
            self._reply(200, {"ok": True, "events": self.store.events,
                              "agents": len(self.store.agents)})
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        if u.path not in ("/event", "/"):
            self._reply(404, {"error": "not found"})
            return

        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        body = self.rfile.read(n) if n else b""
        if not body:
            self._reply(400, {"error": "empty body"})
            return

        text = body.decode("utf-8", "replace")
        try:
            raw = json.loads(text)
        except Exception:
            raw = {"text": text}

        if not isinstance(raw, dict):
            raw = {"payload": raw}

        qs = parse_qs(u.query)
        platform = infer_platform(
            raw,
            header=self.headers.get("X-Platform"),
            query=(qs.get("platform") or [None])[0],
        )
        self.store.feed(platform, raw)

        if self.raw_log:
            try:
                with open(self.raw_log, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"t": time.strftime("%F %T"), "platform": platform,
                                        "raw": raw}, ensure_ascii=False) + "\n")
            except Exception:
                pass

        ev = raw.get("hook_event_name") or raw.get("event") or raw.get("type") or "?"
        if self.verbose:
            log(f"[event] {platform:<7} {str(ev):<18} {short(raw.get('cwd') or '', 30)}")
        self._reply(200, {"ok": True})

    def log_message(self, *args):
        pass


def start_http(store, port, raw_log, verbose):
    Handler.store = store
    Handler.raw_log = raw_log
    Handler.verbose = verbose
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f"[http]  监听 http://127.0.0.1:{port}/event   （GET /state 可查看当前快照）")
    return srv


# ---------------------------------------------------------------- 串口

ESP_VID = 0x303A   # Espressif


def list_ports_safe():
    """返回 [(device, description, vid, pid)]，pyserial 缺失时用注册表兜底。"""
    try:
        from serial.tools import list_ports
        return [(p.device, p.description or "", p.vid, p.pid) for p in list_ports.comports()]
    except Exception:
        pass

    if sys.platform == "win32":
        return _win_ports()
    out = []
    for pat in ("/dev/ttyACM*", "/dev/ttyUSB*"):
        for p in sorted(Path("/").glob(pat.lstrip("/"))):
            out.append((str(p), str(p), None, None))
    return out


def _win_active_ports():
    """当前真实存在的端口：SERIALCOMM 里才有（Enum\\USB 会留着拔掉设备的僵尸记录）。"""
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
    """从 Enum\\USB 里读出 端口 -> (vid, pid)。"""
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
        out = []
        for port, devname in sorted(active.items()):
            vid, pid = vp.get(port, (None, None))
            out.append((port, devname, vid, pid))
        return out

    # 极端情况拿不到 SERIALCOMM，就退回 Enum\USB（可能有僵尸口，但总比没有强）
    return [(port, "USB", vid, pid) for port, (vid, pid) in sorted(_win_vidpid_map().items())]


class SerialLink:
    """写设备。优先 pyserial，没有就用原生句柄（Windows / POSIX 都行）。"""

    def __init__(self, port=None, baud=115200, prefer_vid=ESP_VID):
        self.port = port
        self.baud = baud
        self.prefer_vid = prefer_vid
        self.ser = None
        self.fd = None
        self.backend = ""

    # -- 选口 ----------------------------------------------------------
    def pick(self):
        if self.port:
            return self.port
        ports = list_ports_safe()
        if not ports:
            return None
        hit = [p for p in ports if p[2] == self.prefer_vid]
        if hit:
            return hit[0][0]
        if len(ports) == 1:
            return ports[0][0]
        # 多个口且认不出芯片：优先描述里带 USB / CDC 的
        for dev, desc, _vid, _pid in ports:
            d = (desc or "").lower()
            if "usb" in d or "cdc" in d or "串行" in d:
                return dev
        return None

    # -- 打开 ----------------------------------------------------------
    def open(self):
        if self.ser or self.fd is not None:
            return
        port = self.pick()
        if not port:
            raise OSError("没找到可用串口，请用 --port 指定（--list-ports 可查看）")

        try:
            import serial
            self.ser = serial.Serial(port, self.baud, timeout=0.2, write_timeout=2,
                                     dsrdtr=False, rtscts=False)
            self.backend = f"pyserial {port}"
        except ImportError:
            if sys.platform == "win32":
                self.fd = os.open("\\\\.\\" + port, os.O_RDWR | getattr(os, "O_BINARY", 0))
            else:
                self.fd = os.open(port, os.O_RDWR | getattr(os, "O_NOCTTY", 0))
            self.backend = f"raw {port}"

        self.port = port
        time.sleep(0.8)          # 等 CDC 枚举稳定
        try:
            if self.ser:
                self.ser.reset_input_buffer()
        except Exception:
            pass
        log(f"[serial] 已连接 {port}（{self.backend.split()[0]}）")

    # -- 写 ------------------------------------------------------------
    def send(self, line: bytes):
        if self.ser:
            self.ser.write(line)
            self.ser.flush()
            return
        if self.fd is not None:
            os.write(self.fd, line)
            return
        raise OSError("串口未打开")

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


# ---------------------------------------------------------------- 主循环

def render_line(agents):
    if not agents:
        return "（无活跃 agent）"
    parts = []
    for a in agents:
        tag = {"working": "🔧", "needs_you": "❗", "error": "✖",
               "done": "✓", "idle": "·"}.get(a["status"], "·")
        parts.append(f"{tag}{a['name']}/{a['project']}({a['status']})")
    return "  ".join(parts)


def main():
    ap = argparse.ArgumentParser(description="VibeBoard PC 端聚合器")
    ap.add_argument("--http-port", type=int, default=8737)
    ap.add_argument("--port", help="手动指定串口，如 COM4 / /dev/ttyACM0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--interval", type=float, default=1.0, help="快照间隔（秒）")
    ap.add_argument("--dry-run", action="store_true", help="不接设备，只打印")
    ap.add_argument("--print-json", action="store_true", help="dry-run 时打印完整报文")
    ap.add_argument("--list-ports", action="store_true", help="列出串口后退出")
    ap.add_argument("--log-raw", nargs="?", const="", default=None,
                    metavar="FILE", help="把收到的原始事件写入 jsonl（默认 logs/events.jsonl）")
    ap.add_argument("--quiet", action="store_true", help="不打印每条事件")
    args = ap.parse_args()

    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass

    if args.list_ports:
        ports = list_ports_safe()
        if not ports:
            print("没有发现串口设备。")
        for dev, desc, vid, pid in ports:
            vid_s = f"{vid:04X}" if vid else "----"
            pid_s = f"{pid:04X}" if pid else "----"
            mark = "  <- Espressif" if vid == ESP_VID else ""
            print(f"  {dev:<8} VID:{vid_s} PID:{pid_s}  {desc}{mark}")
        return

    store = Store()

    raw_log = None
    if args.log_raw is not None:
        raw_log = args.log_raw or str(Path(__file__).with_name("logs") / "events.jsonl")
        Path(raw_log).parent.mkdir(parents=True, exist_ok=True)
        log(f"[log]   原始事件写入 {raw_log}")

    start_http(store, args.http_port, raw_log, not args.quiet)

    link = None if args.dry_run else SerialLink(args.port, args.baud)
    if args.dry_run:
        log("[mode]  dry-run：不打开串口，只打印快照")

    last_render = None
    fail = 0
    try:
        while True:
            try:
                if link:
                    link.open()
                agents, quota = store.snapshot()
                payload = {"v": PROTOCOL_VERSION, "ts": int(time.time()),
                           "agents": agents, "quota": quota}
                line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
                data = line.encode("utf-8")

                if len(data) > MAX_LINE:
                    # 超长就砍掉 action，保住主信息
                    for a in agents:
                        a["action"] = short(a["action"], 12)
                    payload["agents"] = agents
                    data = (json.dumps(payload, ensure_ascii=False,
                                       separators=(",", ":")) + "\n").encode("utf-8")

                if link:
                    link.send(data)
                else:
                    if args.print_json:
                        print(line.rstrip())
                    else:
                        txt = render_line(agents)
                        if txt != last_render:
                            print(txt, flush=True)
                            last_render = txt

                fail = 0
                time.sleep(args.interval)

            except KeyboardInterrupt:
                raise
            except Exception as e:
                fail += 1
                wait = min(5.0, 0.5 * fail)
                log(f"[serial] 断开：{e}，{wait:.1f}s 后重连…")
                if link:
                    link.close()
                time.sleep(wait)
                if link:
                    link.port = args.port   # 允许重新自动发现

    except KeyboardInterrupt:
        print()
        log("退出。")
    finally:
        if link:
            link.close()


if __name__ == "__main__":
    main()
