#!/bin/sh
# 在 macOS / Linux 上打本机安装包。
#   ./build.sh            # 出包
#   ./build.sh --skip-pyi # 复用已有 dist/（调试用）
#
# 注意：mac 只能出 dmg，Linux 只能出 deb，PyInstaller 不支持交叉编译。

set -e
cd "$(dirname "$0")"

PY=${PYTHON:-python3}

if [ ! -d .venv ]; then
    echo "创建虚拟环境（Linux 需要先 sudo apt install python3-tk）..."
    # --system-site-packages 是为了让 venv 能用到系统自带的 tkinter
    "$PY" -m venv .venv --system-site-packages
fi

. .venv/bin/activate

if ! python -c "import PyInstaller" >/dev/null 2>&1; then
    python -m pip install --upgrade pip
    python -m pip install pillow pyserial pyinstaller
fi

exec python tools/build_dist.py "$@"
