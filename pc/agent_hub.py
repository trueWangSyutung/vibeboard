#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读取本机 AI Agent 的真实会话数据，转成设备需要的状态。

不依赖任何 hook / 插件：直接盯各 CLI 与 IDE 写在本地的会话文件，
按行解析出「开始处理 / 调用工具 / 完成 / 出错 / 等待你」，交给 Store。

用户可以在界面里添加自己的 Agent（选类型 + 指目录），登记在 agents.json。
"""

import json
import io
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import paths
from vibe_core import ASK_TOOLS

HOME = Path(os.path.expanduser("~"))
APPDATA = Path(os.environ.get("APPDATA", HOME / "AppData/Roaming"))
LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData/Local"))
HERE = Path(__file__).resolve().parent

# ---------------------------------------------------------------- 已知 Agent

CATALOG = {
    "codex": {
        "label": "Codex",
        "kind": "会话日志",
        "dirs": [HOME / ".codex" / "sessions"],
        "procs": ["codex"],
    },
    "claude": {
        "label": "Claude Code",
        "kind": "会话日志",
        "dirs": [HOME / ".claude" / "projects", HOME / ".config" / "claude" / "projects"],
        "procs": ["claude"],
    },
    "kimi": {
        "label": "Kimi Code",
        "kind": "会话日志",
        "dirs": [HOME / ".kimi-code" / "sessions", HOME / ".kimi" / "sessions"],
        "procs": ["kimi", "kimi-code"],
    },
    "qwen": {
        "label": "通义灵码",
        "kind": "会话日志",
        "dirs": [HOME / ".qwen" / "sessions", HOME / ".lingma" / "sessions",
                 LOCALAPPDATA / "Lingma" / "sessions"],
        "procs": ["lingma", "qwen"],
    },
    "trae": {
        "label": "Trae",
        "kind": "会话日志",
        "dirs": [HOME / ".trae-cn" / "sessions", HOME / ".trae" / "sessions",
                 HOME / ".trae-cn" / "worktrees", APPDATA / "Trae CN" / "logs"],
        "procs": ["trae cn", "trae-cn", "trae"],
    },
    "deepseek_harness": {
        "label": "DeepSeek Harness",
        "kind": "压缩会话日志",
        "dirs": [HOME / ".dsh" / "sessions"],
        "procs": ["dsh", "dsh-desktop", "deepseek harness"],
    },
    "codebuddy": {
        "label": "CodeBuddy",
        "kind": "会话日志",
        "dirs": [HOME / ".codebuddy" / "projects"],
        "procs": ["codebuddy"],
    },
    "workbuddy": {
        "label": "WorkBuddy",
        "kind": "会话日志",
        "dirs": [HOME / ".workbuddy" / "projects"],
        "procs": ["workbuddy"],
    },
    "zcode": {
        "label": "ZCode",
        "kind": "会话日志",
        "dirs": [HOME / ".zcode" / "cli" / "log"],
        "procs": ["zcode"],
    },
    "qoder": {
        "label": "Qoder",
        "kind": "会话日志",
        "dirs": [HOME / ".qoder" / "sessions"],
        "procs": ["qoder"],
    },
    "cursor": {
        "label": "Cursor",
        "kind": "会话日志",
        "dirs": [HOME / ".cursor" / "sessions"],
        "procs": ["cursor"],
    },
    "custom": {
        "label": "自定义",
        "kind": "JSONL 目录",
        "dirs": [],
        "procs": [],
    },
}

# 工具名 -> 人话
TOOL_LABEL = (
    (("apply_patch", "str_replace", "multiedit", "edit", "write", "create", "patch"), "修改代码"),
    (("exec", "bash", "shell", "command", "terminal", "run"), "执行命令"),
    (("read", "view", "cat", "open_file"), "读取文件"),
    (("grep", "search", "glob", "find", "rg"), "检索代码"),
    (("web", "fetch", "browse", "http", "url"), "联网查资料"),
    (("plan", "todo", "task", "delegate"), "规划步骤"),
    (("image", "vision", "screenshot"), "处理图片"),
)


def tool_label(name, extra=""):
    blob = f"{name or ''} {extra or ''}".lower()
    for keys, label in TOOL_LABEL:
        if any(k in blob for k in keys):
            return label
    return "调用工具"


# ---------------------------------------------------------------- 解析器

def _ctx(raw, path, agent_name):
    """统一成 Store 认识的事件。"""
    base = {
        "session_id": raw.get("session_id") or raw.get("sessionId")
        or raw.get("thread_id") or raw.get("conversation_id"),
        "cwd": raw.get("cwd") or raw.get("workspace") or raw.get("project_dir"),
        "_name": agent_name,
    }
    return base


def parse_codex(obj, path, agent_name):
    """Codex 的 rollout-*.jsonl。"""
    t = obj.get("type")
    pl = obj.get("payload") or {}
    out = []

    if t == "session_meta":
        out.append(dict(_ctx(pl, path, agent_name),
                        hook_event_name="SessionStart",
                        session_id=pl.get("session_id") or pl.get("id"),
                        cwd=pl.get("cwd"),
                        model=pl.get("model"),
                        _quiet=True))
        return out

    if t == "event_msg":
        sub = pl.get("type")
        if sub == "task_started":
            out.append(dict(_ctx(pl, path, agent_name), hook_event_name="UserPromptSubmit"))
        elif sub == "task_complete":
            out.append(dict(_ctx(pl, path, agent_name), hook_event_name="Stop"))
        elif sub in ("error", "turn_aborted", "stream_error"):
            out.append(dict(_ctx(pl, path, agent_name), hook_event_name="StopFailure",
                            error=pl.get("message") or pl.get("reason") or "任务中断"))
        elif sub == "thread_settings_applied":
            ts = pl.get("thread_settings") or {}
            if ts.get("model"):
                out.append(dict(_ctx(pl, path, agent_name), hook_event_name="__meta__",
                                model=ts["model"]))
        return out

    if t == "response_item":
        sub = pl.get("type")
        if sub in ("function_call", "custom_tool_call", "local_shell_call"):
            name = pl.get("name") or "tool"
            raw_input = pl.get("input") or pl.get("arguments") or ""
            if not isinstance(raw_input, str):
                raw_input = json.dumps(raw_input, ensure_ascii=False)
            out.append(dict(_ctx(pl, path, agent_name), hook_event_name="PreToolUse",
                            tool_name=name, _label=tool_label(name, raw_input)))
        elif sub == "message":
            if pl.get("role") == "assistant":
                out.append(dict(_ctx(pl, path, agent_name), hook_event_name="PostToolUse",
                                _label="整理回答"))
        return out

    return out


def parse_claude(obj, path, agent_name):
    """Claude Code 的 projects/**/*.jsonl。"""
    t = obj.get("type")
    out = []
    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
    base = dict(_ctx(obj, path, agent_name))
    if msg.get("model"):
        base["model"] = msg["model"]

    if obj.get("isApiErrorMessage") or obj.get("error"):
        out.append(dict(base, hook_event_name="StopFailure",
                        error=str(obj.get("error") or "API 报错")[:60]))
        return out

    if t == "user":
        out.append(dict(base, hook_event_name="UserPromptSubmit"))
    elif t == "assistant":
        content = msg.get("content")
        tools = []
        if isinstance(content, list):
            for c in content:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    tools.append(c)
        if tools:
            c = tools[-1]
            name = c.get("name") or "tool"
            out.append(dict(base, hook_event_name="PreToolUse", tool_name=name,
                            _label=tool_label(name, json.dumps(c.get("input") or {}, ensure_ascii=False))))
        elif msg.get("stop_reason") == "end_turn":
            out.append(dict(base, hook_event_name="Stop"))
        else:
            out.append(dict(base, hook_event_name="PostToolUse", _label="思考中"))
    return out


def parse_generic(obj, path, agent_name):
    """宽松解析：尽量从任意 JSONL 会话里读出状态。"""
    out = []
    base = dict(_ctx(obj, path, agent_name))

    t = str(obj.get("type") or obj.get("event") or obj.get("hook_event_name")
            or obj.get("kind") or "").lower()
    role = str(obj.get("role") or "").lower()
    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
    if msg.get("role"):
        role = str(msg["role"]).lower()
    if msg.get("model"):
        base["model"] = msg["model"]

    # 工具调用（多种字段形态）
    tool = obj.get("name") or obj.get("tool_name") or obj.get("tool")
    if isinstance(obj.get("function"), dict):
        tool = tool or obj["function"].get("name")
    content = msg.get("content") if isinstance(msg.get("content"), list) else obj.get("content")
    if isinstance(content, list):
        for c in content:
            if isinstance(c, dict) and c.get("type") in ("tool_use", "tool_call", "function_call"):
                tool = c.get("name") or tool

    blob = json.dumps(obj, ensure_ascii=False).lower()

    if any(w in blob for w in ("permission_request", "approval_required", "needs_approval",
                               "request_permission", "waiting_for_user")):
        out.append(dict(base, hook_event_name="Notification",
                        notification_type="permission_request",
                        message="等待你的确认"))
        return out

    if t in ("error", "failed", "failure", "exception") or obj.get("error"):
        out.append(dict(base, hook_event_name="StopFailure",
                        error=str(obj.get("error") or obj.get("message") or "执行失败")[:60]))
        return out

    if tool and (t in ("tool", "tool_call", "tool_use", "function_call", "pretooluse")
                 or role == "assistant"):
        out.append(dict(base, hook_event_name="PreToolUse", tool_name=tool,
                        _label=tool_label(tool)))
        return out

    if t in ("result", "complete", "completed", "done", "stop", "task_complete",
             "turn_completed", "agent_stop"):
        out.append(dict(base, hook_event_name="Stop"))
    elif t in ("user", "human", "prompt", "user_message", "userpromptsubmit", "turn_started"):
        out.append(dict(base, hook_event_name="UserPromptSubmit"))
    elif t in ("assistant", "agent", "model", "message") or role in ("assistant", "agent"):
        out.append(dict(base, hook_event_name="PostToolUse", _label="思考中"))
    return out


def parse_buddy(obj, path, agent_name):
    """CodeBuddy 和 WorkBuddy 的项目会话格式。"""
    provider = obj.get("providerData")
    provider = provider if isinstance(provider, dict) else {}
    base = dict(_ctx(obj, path, agent_name),
                model=provider.get("requestModelName") or provider.get("model"))
    kind = obj.get("type")
    role = obj.get("role")
    status = obj.get("status")
    if kind == "message" and role == "user":
        if provider.get("isMeta") or provider.get("compactType"):
            return []
        if provider.get("startsNewUserRequest") is False:
            return []
        return [dict(base, hook_event_name="UserPromptSubmit")]
    if kind == "function_call":
        name = obj.get("name") or "tool"
        return [dict(base, hook_event_name="PreToolUse", tool_name=name, _label=tool_label(name))]
    if kind == "function_call_result":
        name = obj.get("name") or ""
        return [dict(base, hook_event_name="PostToolUse", _label="处理工具结果",
                     _resolves_input=status == "completed" and str(name).lower() in ASK_TOOLS)]
    if kind == "message" and role == "assistant":
        if status == "incomplete" and (provider.get("error") or provider.get("isPartialAborted")):
            return [dict(base, hook_event_name="StopFailure", error="本轮执行中断")]
        if status == "completed" and "rawUsage" in provider:
            return [dict(base, hook_event_name="Stop")]
        return [dict(base, hook_event_name="PostToolUse", _label="整理回答")]
    return []


def parse_zcode(obj, path, agent_name):
    """ZCode CLI 的结构化事件日志。"""
    context = obj.get("context")
    context = context if isinstance(context, dict) else {}
    if not obj.get("sessionId") or context.get("parentToolCallId"):
        return []
    base = dict(_ctx(obj, path, agent_name), model=context.get("modelId"))
    event = obj.get("event")
    if event == "turn.started":
        return [dict(base, hook_event_name="UserPromptSubmit")]
    if event == "tool.call.started":
        name = context.get("toolName") or "tool"
        return [dict(base, hook_event_name="PreToolUse", tool_name=name, _label=tool_label(name))]
    if event == "tool.call.completed":
        name = context.get("toolName") or ""
        return [dict(base, hook_event_name="PostToolUse", _label="处理工具结果",
                     _resolves_input=obj.get("status") == "completed" and str(name).lower() in ASK_TOOLS)]
    if event == "turn.completed":
        return [dict(base, hook_event_name="Stop")]
    if event == "turn.failed":
        return [dict(base, hook_event_name="StopFailure", error="本轮执行中断")]
    return []


PARSERS = {"codex": parse_codex, "claude": parse_claude, "codebuddy": parse_buddy,
           "workbuddy": parse_buddy, "zcode": parse_zcode}


def _path_key(path):
    return os.path.normcase(os.path.normpath(str(path)))


LEGACY_PROJECT_DIRS = {
    _path_key(HOME / ".codebuddy" / "sessions"): "codebuddy",
    _path_key(HOME / ".workbuddy" / "sessions"): "workbuddy",
    _path_key(HOME / ".zcode" / "cli"): "zcode",
}
TRAE_WORKTREES = _path_key(HOME / ".trae-cn" / "worktrees")
TRAE_LOGS = _path_key(APPDATA / "Trae CN" / "logs")
CODEX_ROLLOUT_ID = re.compile(r"([\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12})$", re.I)
TRAE_PRESENCE = {"session_id": "__trae_process__", "_name": "Trae",
                 "_label": "应用运行中"}


# ---------------------------------------------------------------- 注册表

class AgentEntry:
    def __init__(self, platform, name, path, enabled=True, custom=False, aid=None):
        self.id = aid or uuid.uuid4().hex[:10]
        self.platform = platform
        self.name = name
        self.path = str(path)
        self.enabled = bool(enabled)
        self.custom = bool(custom)

    def to_dict(self):
        return {"id": self.id, "platform": self.platform, "name": self.name,
                "path": self.path, "enabled": self.enabled, "custom": self.custom}

    @classmethod
    def from_dict(cls, d):
        return cls(d.get("platform", "custom"), d.get("name") or "Agent",
                   d.get("path", ""), d.get("enabled", True),
                   d.get("custom", False), d.get("id"))


class Hub:
    """会话文件监听 + 注册表管理。"""

    def __init__(self, store, cfg_path=None):
        self.store = store
        self.cfg_path = Path(cfg_path) if cfg_path else paths.data_dir() / "agents.json"
        self.agents = []
        self.lock = threading.Lock()
        self._offsets = {}      # (agent_id, path) -> int
        self._buffers = {}      # (agent_id, path) -> bytes
        self._files = {}        # agent_id -> [Path]
        self._ctx = {}          # path -> {"cwd":..., "model":..., "session_id":...}
        self._compressed = {}   # (agent_id, path) -> ((size, mtime), last seq)
        self._trae_running = False
        self._last_scan = 0.0
        self._presence = set()
        self._presence_at = 0.0
        self._stop = threading.Event()
        self._thread = None
        self.error = ""

    # -- 注册表 --------------------------------------------------------
    def load(self, autodiscover=True):
        data = {}
        if self.cfg_path.exists():
            try:
                data = json.loads(self.cfg_path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        self.agents = [AgentEntry.from_dict(d) for d in data.get("agents", [])]
        if self._migrate_known_paths():
            self.save()
        if autodiscover:
            self.discover(add_missing=True)

    def _migrate_known_paths(self):
        changed = False
        for agent in self.agents:
            platform = LEGACY_PROJECT_DIRS.get(_path_key(agent.path))
            if platform and agent.platform in (platform, "custom"):
                target = CATALOG[platform]["dirs"][0]
                if not target.is_dir():
                    continue
                agent.platform, agent.path, agent.custom = platform, str(target), False
                changed = True
        return changed

    def save(self):
        try:
            self.cfg_path.write_text(json.dumps(
                {"version": 1, "agents": [a.to_dict() for a in self.agents]},
                ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            self.error = str(e)

    def discover(self, add_missing=False):
        """返回 [(platform, name, path)]，可顺带把没登记的加进来。"""
        found = []
        have = {(a.platform, _path_key(a.path)) for a in self.agents}
        for pid, meta in CATALOG.items():
            if pid == "custom":
                continue
            for d in meta["dirs"]:
                if d.exists():
                    if (pid, _path_key(d)) not in have:
                        found.append((pid, meta["label"], d))
                        if add_missing:
                            self.agents.append(AgentEntry(pid, meta["label"], d, True, False))
                            have.add((pid, _path_key(d)))
                    break
        if add_missing and found:
            self.save()
        return found

    def add(self, platform, name, path, enabled=True):
        a = AgentEntry(platform, name, path, enabled, platform == "custom")
        self.agents.append(a)
        self.save()
        self._last_scan = 0.0
        return a

    def update(self, aid, **kw):
        for a in self.agents:
            if a.id == aid:
                for k, v in kw.items():
                    setattr(a, k, v)
                self.save()
                self._last_scan = 0.0
                return a
        return None

    def remove(self, aid):
        self.agents = [a for a in self.agents if a.id != aid]
        for key in [k for k in self._offsets if k[0] == aid]:
            self._offsets.pop(key, None)
            self._buffers.pop(key, None)
        self._files.pop(aid, None)
        for key in [k for k in self._compressed if k[0] == aid]:
            self._compressed.pop(key)
        self.save()

    # -- 进程存在性 ----------------------------------------------------
    def presence(self):
        now = time.time()
        if now - self._presence_at < 4:
            return self._presence
        self._presence_at = now
        names = set()
        try:
            if sys.platform == "win32":
                out = subprocess.check_output(
                    ["tasklist", "/fo", "csv", "/nh"],
                    creationflags=0x08000000, timeout=4).decode("mbcs", "ignore")
                for line in out.splitlines():
                    if line.startswith('"'):
                        names.add(line.split('","')[0].strip('"').lower())
            else:
                out = subprocess.check_output(["ps", "-Ao", "comm"], timeout=4).decode()
                names = {Path(x).name.lower() for x in out.splitlines()}
        except Exception:
            names = set()

        running = set()
        for pid, meta in CATALOG.items():
            for p in meta["procs"]:
                if any(n == p or n.startswith(p + ".") or n.startswith(p) for n in names):
                    running.add(pid)
                    break
        self._presence = running
        return running

    # -- 文件监听 ------------------------------------------------------
    def file_stats(self, agent):
        try:
            p = Path(agent.path)
            if not p.exists():
                return (0, 0.0)
            files = self._agent_files(agent)
            ts = max((f.stat().st_mtime for f in files), default=0.0)
            return (len(files), ts)
        except Exception:
            return (0, 0.0)

    @staticmethod
    def _collect(root, hours=24.0, limit=6, pattern="*.jsonl"):
        now = time.time()
        out = []
        try:
            for f in root.rglob(pattern):
                try:
                    if now - f.stat().st_mtime < hours * 3600:
                        out.append(f)
                except OSError:
                    continue
        except OSError:
            return []
        out.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        return out[:limit]

    def _agent_files(self, agent):
        root = Path(agent.path)
        # Trae 的 worktrees 是项目副本，里面可能包含其他工具的日志。
        if agent.platform == "trae" and _path_key(root) in (TRAE_WORKTREES, TRAE_LOGS):
            return []
        if agent.platform == "deepseek_harness":
            return self._collect(root, pattern="session.v4.jsonl.zstd")
        return self._collect(root)

    def _scan(self):
        now = time.time()
        refresh = (now - self._last_scan) > 3 or not self._files
        if refresh:
            self._last_scan = now
        enabled = [x for x in self.agents if x.enabled]
        for a in enabled:
            if refresh or a.id not in self._files:
                self._files[a.id] = self._agent_files(a)
            for f in self._files.get(a.id, []):
                if a.platform == "deepseek_harness":
                    self._read_harness(a, f)
                else:
                    self._tail(a, f)
        trae = [a for a in enabled if a.platform == "trae"]
        running = bool(trae and not any(self._files.get(a.id) for a in trae)
                       and "trae" in self.presence())
        if running != self._trae_running:
            self.store.feed("trae", dict(TRAE_PRESENCE,
                            hook_event_name="SessionStart" if running else "SessionEnd"))
            self._trae_running = running

    def _read_harness(self, agent, path):
        import zstandard

        key = (agent.id, str(path))
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
        old_signature, last_seq = self._compressed.get(key, (None, -1))
        if signature == old_signature:
            return
        if old_signature and signature[0] < old_signature[0]:
            last_seq = -1
        latest = last_seq
        base = {"session_id": path.parent.name, "_name": agent.name}
        pending_inputs = set()
        with path.open("rb") as compressed:
            reader = zstandard.ZstdDecompressor().stream_reader(compressed)
            with io.TextIOWrapper(reader, encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    kind = obj.get("type")
                    if kind == "session":
                        base.update(cwd=obj.get("cwd"), session_id=obj.get("id") or path.parent.name)
                    data = obj.get("data")
                    data = data if isinstance(data, dict) else {}
                    if kind == "request/context":
                        base["model"] = data.get("model")
                    seq = obj.get("seq")
                    if not isinstance(seq, int):
                        continue
                    if seq > last_seq:
                        usage = data.get("usage")
                        tokens = usage.get("totalTokens") if kind == "assistant/message" and isinstance(usage, dict) else None
                        self.store.record_usage((agent.platform, base["session_id"], seq), obj.get("time"),
                                                tokens=self._token_count(tokens), calls=int(kind == "tool/call"))
                    event = None
                    if kind == "turn/start":
                        event = {"hook_event_name": "UserPromptSubmit"}
                    elif kind == "tool/call":
                        name = data.get("name") or "tool"
                        if str(name).lower() in ASK_TOOLS:
                            pending_inputs.add(data.get("callId"))
                        event = {"hook_event_name": "PreToolUse", "tool_name": name,
                                 "_label": tool_label(name)}
                    elif kind == "tool/result":
                        message = data.get("message")
                        call_id = message.get("toolCallId") if isinstance(message, dict) else None
                        event = {"hook_event_name": "PostToolUse", "_label": "处理工具结果",
                                 "_resolves_input": call_id in pending_inputs}
                        pending_inputs.discard(call_id)
                    elif kind == "turn/end":
                        reason = data.get("reason")
                        if isinstance(reason, dict) and reason.get("kind") in ("error", "aborted"):
                            event = {"hook_event_name": "StopFailure", "error": "本轮执行中断"}
                        else:
                            event = {"hook_event_name": "Stop"}
                    if event and seq > last_seq:
                        self.store.feed(agent.platform, dict(base, **event))
                    latest = max(latest, seq)
        self._compressed[key] = signature, latest

    @staticmethod
    def _token_count(value):
        return value if type(value) is int and value >= 0 else 0

    def _record_json_usage(self, platform, obj, payload, ctx, path):
        kind = obj.get("type")
        timestamp = obj.get("timestamp")
        if platform == "codex":
            identity = ctx.get("session_id") or path.stem
            if kind == "event_msg" and payload.get("type") == "token_count":
                info = payload.get("info")
                if isinstance(info, dict):
                    last = info.get("last_token_usage") or {}
                    total = info.get("total_token_usage") or {}
                    if isinstance(last, dict) and isinstance(total, dict) and total.get("total_tokens"):
                        self.store.record_usage((platform, identity, "tokens", total["total_tokens"]),
                                                timestamp, tokens=self._token_count(last.get("total_tokens")))
            if kind == "response_item" and payload.get("type") in ("function_call", "custom_tool_call", "local_shell_call"):
                key = payload.get("call_id") or payload.get("id") or timestamp
                self.store.record_usage((platform, identity, "call", key), timestamp, calls=1)
        elif platform in ("workbuddy", "codebuddy"):
            identity = obj.get("sessionId") or path.stem
            provider = obj.get("providerData")
            if isinstance(provider, dict):
                usage = provider.get("rawUsage")
                message = provider.get("messageId")
                if message and isinstance(usage, dict):
                    self.store.record_usage((platform, identity, "tokens", message), timestamp,
                                            tokens=self._token_count(usage.get("total_tokens")))
            if kind == "function_call":
                key = obj.get("callId") or obj.get("id") or timestamp
                self.store.record_usage((platform, identity, "call", key), timestamp, calls=1)
        elif platform == "zcode" and obj.get("event") == "tool.call.started" and obj.get("sessionId"):
            key = obj.get("toolCallId") or obj.get("spanId") or timestamp
            self.store.record_usage((platform, obj["sessionId"], "call", key), timestamp, calls=1)

    def _tail(self, agent, path):
        key = (agent.id, str(path))
        try:
            size = path.stat().st_size
        except OSError:
            return
        offset = self._offsets.get(key)
        if offset is None:
            # 新文件：太大就只看尾部，避免把历史全部重放
            offset = 0 if agent.platform in ("codex", "workbuddy", "codebuddy", "zcode") else max(0, size - 256 * 1024)
            self._offsets[key] = offset
            self._buffers[key] = b""
            if agent.platform == "codex":
                try:
                    with path.open("rb") as f:
                        header = json.loads(f.readline(64 * 1024))
                    meta = header.get("payload", {})
                    if header.get("type") == "session_meta" and isinstance(meta, dict):
                        self._ctx[str(path)] = {
                            "session_id": meta.get("session_id") or meta.get("id"),
                            "cwd": meta.get("cwd"), "model": meta.get("model"),
                        }
                except (OSError, ValueError, AttributeError):
                    pass
        if size < offset:          # 文件被截断/轮转
            offset = 0
            self._offsets[key] = 0
            self._buffers[key] = b""
        if size == offset:
            return

        try:
            with open(path, "rb") as f:
                f.seek(offset)
                chunk = f.read(min(512 * 1024, size - offset))
        except OSError:
            return
        self._offsets[key] = offset + len(chunk)

        lines = (self._buffers.get(key, b"") + chunk).split(b"\n")
        self._buffers[key] = lines.pop()

        parser = PARSERS.get(agent.platform, parse_generic)
        for line in lines:
            line = line.strip()
            if not line or not line.startswith(b"{"):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue

            # 记住这份会话的上下文（cwd / 模型 / 会话 id）
            ctx = self._ctx.setdefault(str(path), {})
            pl = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
            for src in (obj, pl):
                if src.get("cwd"):
                    ctx["cwd"] = src["cwd"]
                if src.get("model"):
                    ctx["model"] = src["model"]
                if src.get("session_id"):
                    ctx["session_id"] = src["session_id"]
            ts = pl.get("thread_settings")
            if isinstance(ts, dict) and ts.get("model"):
                ctx["model"] = ts["model"]

            self._record_json_usage(agent.platform, obj, pl, ctx, path)
            for ev in parser(obj, path, agent.name):
                if ev.get("hook_event_name") == "__meta__":
                    continue
                if ev.get("_quiet"):
                    continue
                if not ev.get("cwd"):
                    ev["cwd"] = ctx.get("cwd") or ""
                if not ev.get("model"):
                    ev["model"] = ctx.get("model")
                if not ev.get("session_id"):
                    ev["session_id"] = ctx.get("session_id") or path.stem
                if agent.platform == "codex":
                    match = CODEX_ROLLOUT_ID.search(path.stem)
                    ev["session_id"] = ctx.get("session_id") or (match[1] if match else ev["session_id"])
                self.store.feed(agent.platform, ev)

    def run(self):
        while not self._stop.is_set():
            try:
                self._scan()
            except Exception as e:
                self.error = str(e)
            self._stop.wait(1.0)

    def start(self):
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self.run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
