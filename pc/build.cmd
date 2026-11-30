@echo off
rem ---------------------------------------------------------------
rem  打包成单文件 exe（自带 Python 运行时，用户不用装任何东西）
rem  产物：dist\VibeBoard.exe
rem ---------------------------------------------------------------
setlocal
cd /d "%~dp0"
chcp 65001 >nul

set "PY=D:\SDKs\Python3.9\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" -c "import PyInstaller, pystray, PIL, serial, zstandard" >nul 2>nul
if errorlevel 1 (
    echo 正在准备打包依赖 ...
    "%PY%" -m pip install -U pyinstaller pystray pillow pyserial zstandard
    if errorlevel 1 goto :err
)

if not exist "assets\app.ico" (
    "%PY%" tools\make_icon.py
)

echo.
echo 开始打包 ...
"%PY%" -m PyInstaller --noconfirm --clean ^
  --onefile --windowed ^
  --name VibeBoard ^
  --icon "assets\app.ico" ^
  --add-data "assets;assets" ^
  --hidden-import pystray._win32 ^
  --hidden-import serial.tools.list_ports ^
  --exclude-module pystray._xorg ^
  --exclude-module pystray._gtk ^
  --exclude-module pystray._darwin ^
  --exclude-module pystray._appindicator ^
  --exclude-module numpy ^
  --exclude-module matplotlib ^
  --exclude-module test ^
  vibe_launcher.py
if errorlevel 1 goto :err

echo.
echo 完成：%~dp0dist\VibeBoard.exe
echo   双击打开面板；首次运行后托盘图标常驻，可设为开机自启。
exit /b 0

:err
echo.
echo 打包失败，请把上面的报错发出来。
exit /b 1
