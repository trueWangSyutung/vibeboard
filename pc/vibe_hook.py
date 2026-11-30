#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
VibeBoard Hook 转发器

AI 平台在 Hook 里把事件 JSON 通过 stdin 送进来，这里原样转给本地聚合器。
比在 hooks.json 里拼 curl 更省事：不用管引号、不用装 jq，Windows / macOS 都能用。

用法（一般由 hooks 配置调用，不用手动跑）：
    python vibe_hook.py --platform trae
    python vibe_hook.py --platform qwen --event Notification

设计约束：
  * 无论发生什么（聚合器没启动、网络超时、JSON 解析失败）都必须 exit 0，
    否则会把 AI 平台的 Agent 流程卡住。
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8737/event"
TIMEOUT = 2.0


def read_stdin():
    try:
        data = sys.stdin.buffer.read()
    except Exception:
        try:
            data = sys.stdin.read().encode("utf-8", "replace")
        except Exception:
            return b""
    return data


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--platform", default=os.environ.get("VIBE_PLATFORM", ""),
                    help="trae / qwen / qoder / kimi / claude / codex")
    ap.add_argument("--event", default="", help="覆盖事件名（有些平台不传 hook_event_name）")
    ap.add_argument("--url", default=os.environ.get("VIBE_URL", DEFAULT_URL))
    ap.add_argument("--stdin-key", default="", help="裸文本时放到哪个字段，默认 raw_text")
    ap.add_argument("--die", action="store_true", help="调试用：失败时返回非 0")
    args = ap.parse_args()

    raw_bytes = read_stdin()
    text = raw_bytes.decode("utf-8", "replace").strip()

    payload = None
    if text:
        try:
            payload = json.loads(text)
        except Exception:
            payload = None

    if not isinstance(payload, dict):
        payload = {args.stdin_key or "raw_text": text}

    if args.platform:
        payload.setdefault("platform", args.platform)
    if args.event:
        payload["hook_event_name"] = args.event

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        args.url, data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8",
                 "X-Platform": args.platform or ""},
    )

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            resp.read()
    except Exception as e:
        # 聚合器没开是常态，静默失败即可
        if args.die:
            print(f"vibe_hook: {e}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
