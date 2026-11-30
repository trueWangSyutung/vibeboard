@echo off
rem VibeBoard 图形控制台启动器
rem   优先用打包好的 dist\VibeBoard.exe；没有才找带 tkinter 的 Python
setlocal enabledelayedexpansion
cd /d "%~dp0"

if exist "%~dp0dist\VibeBoard.exe" (
    start "" "%~dp0dist\VibeBoard.exe"
    exit /b 0
)

set "PY="
call :try "D:\SDKs\Python\python.exe"
call :try "D:\SDKs\Python3.9\python.exe"
call :try "C:\Espressif\tools\python\v6.0.3\venv\Scripts\python.exe"
call :try "python"
call :try "python3"

if not defined PY (
    echo.
    echo 没找到带 tkinter 的 Python，也没有 dist\VibeBoard.exe。
    echo 请先运行 build.cmd 打包，或安装官方 Python 3.10+（勾选 tcl/tk）。
    echo.
    pause
    exit /b 1
)

echo 使用 Python: %PY%
start "" "%PY%" "%~dp0vibe_launcher.py"
exit /b 0

:try
if defined PY exit /b
if not exist "%~1" if /i not "%~1"=="python" if /i not "%~1"=="python3" exit /b
"%~1" -c "import tkinter" >nul 2>nul
if not errorlevel 1 set "PY=%~1"
exit /b
