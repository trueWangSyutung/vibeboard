@echo off
rem VibeBoard Hook 转发器（Windows 包装脚本）
rem AI 平台把事件 JSON 从 stdin 送进来，本脚本转给本地聚合器。
rem 无论成败都返回 0，避免卡住 Agent。

setlocal
set "HERE=%~dp0"

where python >nul 2>nul
if not errorlevel 1 (
    python "%HERE%vibe_hook.py" %*
    goto done
)

where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%HERE%vibe_hook.py" %*
    goto done
)

rem 找不到 Python 就静默放弃，不打扰 Agent
:done
exit /b 0
