@echo off
rem VibeBoard 启动入口
rem   start.cmd              打开图形控制台
rem   start.cmd COM4         命令行版，指定串口
rem   start.cmd --dry-run    命令行版，不接设备只看状态

cd /d "%~dp0"
chcp 65001 >nul

if "%~1"=="" (
    call "%~dp0console.cmd"
    exit /b
)

where python >nul 2>nul
if errorlevel 1 (
    echo 找不到 python，请先装 Python 3.10+
    pause
    exit /b 1
)

echo %~1 | findstr /r /c:"^COM[0-9]" >nul
if not errorlevel 1 (
    python vibe-aggregator.py --port %*
) else (
    python vibe-aggregator.py %*
)

pause
