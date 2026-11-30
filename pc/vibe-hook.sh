#!/bin/sh
# VibeBoard Hook 转发器（macOS / Linux 包装脚本）
# 用法: ./vibe-hook.sh --platform trae
# 无论成败都 exit 0，避免卡住 Agent。

DIR=$(cd "$(dirname "$0")" && pwd)

if command -v python3 >/dev/null 2>&1; then
    python3 "$DIR/vibe_hook.py" "$@"
elif command -v python >/dev/null 2>&1; then
    python "$DIR/vibe_hook.py" "$@"
fi

exit 0
