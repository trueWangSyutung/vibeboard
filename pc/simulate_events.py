#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
VibeBoard 事件模拟器

不接任何 AI 平台，直接往聚合器灌事件，用来验证「平台事件 -> 状态映射 -> 屏幕」整条链路。

用法：
    python simulate_events.py                 # 默认 demo 剧本，约 40 秒走完
    python simulate_events.py --speed 3       # 快放 3 倍
    python simulate_events.py --scenario needs  # 一次性把三个平台推到 NEEDS YOU
    python simulate_events.py --scenario random # 随机乱跳，压力测试
    python simulate_events.py --scenario clear  # 清空所有会话
    python simulate_events.py --list            # 看有哪些剧本
"""

import argparse
import json
import random
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8737/event"

CWD = {
    "trae":  r"C:\work\vibe-app",
    "qwen":  r"C:\work\lingma-test",
    "qoder": r"C:\work\qoder-sandbox",
    "kimi":  r"C:\work\kimi-notes",
}

SESSION = {
    "trae": "s-trae-001",
    "qwen": "s-qwen-001",
    "qoder": "s-qoder-001",
    "kimi": "s-kimi-001",
}


def post(payload, quiet=False):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(URL, data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            resp.read()
    except Exception as e:
        print(f"  ! 发送失败：{e}")
        print("  提示：先启动 python vibe-aggregator.py --dry-run")
        sys.exit(1)
    if not quiet:
        ev = payload.get("hook_event_name", "?")
        print(f"  {payload['platform']:<6} {ev:<18} {payload.get('action', '')}")


def ev(platform, event, **kw):
    p = {
        "platform": platform,
        "hook_event_name": event,
        "session_id": kw.pop("session_id", SESSION[platform]),
        "cwd": kw.pop("cwd", CWD[platform]),
    }
    p.update(kw)
    return p


# ---------------------------------------------------------------- 剧本

def scenario_demo(speed):
    def wait(sec):
        time.sleep(sec / speed)

    print("· 两个平台开新会话")
    post(ev("trae", "SessionStart", quota={"trae": 72}))
    post(ev("qwen", "SessionStart", quota={"qwen": 45}))
    wait(2)

    print("· Trae 接到任务，开始调工具")
    post(ev("trae", "UserPromptSubmit", prompt="把登录页改成深色模式"))
    wait(1.5)
    post(ev("trae", "PreToolUse", tool_name="Read"))
    wait(1.5)
    post(ev("trae", "PostToolUse", tool_name="Read"))
    post(ev("trae", "PreToolUse", tool_name="Edit"))
    wait(2)

    print("· 通义灵码也开始干活")
    post(ev("qwen", "UserPromptSubmit", prompt="生成单元测试"))
    post(ev("qwen", "PreToolUse", tool_name="Bash"))
    wait(3)

    print("· Trae 要权限了 -> NEEDS YOU")
    post(ev("trae", "Notification",
            notification_type="permission_request",
            message="需要你的确认才能写入 src/theme.css"))
    wait(6)

    print("· 用户批准了，Trae 继续（needs_you 自动消解）")
    post(ev("trae", "PreToolUse", tool_name="Write"))
    post(ev("trae", "PostToolUse", tool_name="Write"))
    wait(3)

    print("· Qoder 报错")
    post(ev("qoder", "SessionStart"))
    post(ev("qoder", "UserPromptSubmit"))
    wait(1)
    post(ev("qoder", "PostToolUseFailure", tool_name="Bash",
            error="命令返回非零：npm test 失败"))
    wait(4)

    print("· Kimi 加入")
    post(ev("kimi", "SessionStart"))
    post(ev("kimi", "UserPromptSubmit"))
    wait(2)

    print("· Trae 完成")
    post(ev("trae", "Stop"))
    wait(3)

    print("· 通义灵码完成")
    post(ev("qwen", "Stop"))
    wait(3)

    print("· Qoder 会话结束（卡片消失）")
    post(ev("qoder", "SessionEnd"))
    wait(2)

    print("· Kimi 遇到提问工具 -> NEEDS YOU")
    post(ev("kimi", "PreToolUse", tool_name="AskUserQuestion"))
    print("剧本结束。屏幕应剩：Trae(done)、通义灵码(done)、Kimi(needs_you)")
    print("done 会在 8 秒后自然回落成 idle。")


def scenario_needs(speed):
    for p in ("trae", "qwen", "kimi"):
        post(ev(p, "SessionStart"))
    time.sleep(0.2 / speed)
    for p, act in (("trae", "等待批准写入 theme.css"),
                   ("qwen", "等待选择测试框架"),
                   ("kimi", "等待确认执行命令")):
        post(ev(p, "Notification", notification_type="permission_request", message=act))
    print("三个平台都已进入 NEEDS YOU，设备应进入全屏消警界面。")


def scenario_clear(speed):
    for p in SESSION:
        post(ev(p, "SessionEnd"), quiet=True)
    print("已清空所有会话。")


def scenario_random(speed):
    print("随机事件流，Ctrl+C 停止。")
    platforms = list(SESSION)
    tools = ["Read", "Edit", "Write", "Bash", "Grep", "Glob", "AskUserQuestion"]
    while True:
        p = random.choice(platforms)
        kind = random.choices(
            ["prompt", "tool", "needs", "done", "error"],
            weights=[4, 5, 1, 2, 1])[0]
        if kind == "prompt":
            post(ev(p, "UserPromptSubmit", prompt="随便做点什么"))
        elif kind == "tool":
            post(ev(p, "PreToolUse", tool_name=random.choice(tools)))
        elif kind == "needs":
            post(ev(p, "Notification", notification_type="permission_request",
                    message="需要一个确认"))
        elif kind == "done":
            post(ev(p, "Stop"))
        else:
            post(ev(p, "PostToolUseFailure", tool_name="Bash", error="模拟失败"))
        time.sleep(random.uniform(0.6, 1.8) / speed)


SCENARIOS = {
    "demo": scenario_demo,
    "needs": scenario_needs,
    "clear": scenario_clear,
    "random": scenario_random,
}


def main():
    global URL
    ap = argparse.ArgumentParser(description="VibeBoard 事件模拟器")
    ap.add_argument("--scenario", default="demo", choices=sorted(SCENARIOS))
    ap.add_argument("--speed", type=float, default=1.0, help="时间加速倍数")
    ap.add_argument("--url", default=URL)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    URL = args.url

    if args.list:
        for k, fn in SCENARIOS.items():
            print(f"  {k:<8} {(fn.__doc__ or '').strip() or fn.__name__}")
        return

    print(f"目标聚合器：{URL}")
    print(f"剧本：{args.scenario}  加速：x{args.speed}")
    print("-" * 52)
    SCENARIOS[args.scenario](args.speed)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已停止。")
