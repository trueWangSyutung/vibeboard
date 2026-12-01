#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在当前系统上出一份能直接分发的安装包。

PyInstaller 不能交叉编译，所以这个脚本只负责「本机」：
Windows 出 exe，macOS 出 .app + .dmg，Linux 出 .deb + tar.gz。
在哪个系统上跑，就只出那个系统的包。

    py -3 tools/build_dist.py                # 当前平台
    py -3 tools/build_dist.py --skip-pyi     # 复用 build/ 里已有的产物（调试用）
"""

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

# Windows 上 stdout 默认是 cp1252（尤其是 CI 的英文 runner），
# 直接 print 中文会抛 UnicodeEncodeError 把整个打包判失败。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PC = Path(__file__).resolve().parent.parent
DIST = PC / "dist"
BUILD = PC / "build"
ASSETS = PC / "assets"
APP = "VibeBoard"

WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True, cwd=str(PC), **kw)


def arch():
    m = platform.machine().lower()
    return {"x86_64": "x64", "amd64": "x64", "arm64": "arm64",
            "aarch64": "arm64"}.get(m, m)


def icon_for(kind):
    """从 assets/app.ico 里取图标，mac 要 .icns，linux 要 .png。"""
    src = ASSETS / "app.ico"
    if kind == "ico" or not src.exists():
        return src if src.exists() else None
    try:
        from PIL import Image
    except Exception:
        return None
    im = Image.open(src)
    im = im.convert("RGBA")
    if kind == "png":
        out = BUILD / "vibeboard.png"
        out.parent.mkdir(exist_ok=True)
        im.resize((256, 256), Image.LANCZOS).save(out)
        return out
    # icns：按 macOS 要求的尺寸铺一个 iconset 再交给 iconutil
    if not MAC or not shutil.which("iconutil"):
        return None
    iconset = BUILD / "VibeBoard.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir(parents=True)
    base = im.resize((1024, 1024), Image.LANCZOS)
    for size in (16, 32, 64, 128, 256, 512):
        for scale, suffix in ((1, ""), (2, "@2x")):
            px = size * scale
            if px > 1024:
                continue
            base.resize((px, px), Image.LANCZOS).save(
                iconset / f"icon_{size}x{size}{suffix}.png")
    out = BUILD / "VibeBoard.icns"
    run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)])
    return out


def pyinstaller(version):
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--onefile", "--windowed", "--name", APP,
            "--add-data", f"{ASSETS}{os.pathsep}assets",
            "--hidden-import", "serial.tools.list_ports",
            "--hidden-import", "album",
            "--exclude-module", "numpy", "--exclude-module", "matplotlib",
            "--exclude-module", "test"]
    if WIN:
        ico = icon_for("ico")
        if ico:
            args += ["--icon", str(ico)]
        args += ["--hidden-import", "pystray._win32",
                 "--exclude-module", "pystray._xorg",
                 "--exclude-module", "pystray._gtk",
                 "--exclude-module", "pystray._darwin",
                 "--exclude-module", "pystray._appindicator"]
    elif MAC:
        icns = icon_for("icns")
        if icns:
            args += ["--icon", str(icns)]
        args += ["--osx-bundle-identifier", "com.vibeboard.app"]
    else:
        args += ["--exclude-module", "pystray"]
    args.append("vibe_launcher.py")
    run(args)


# ---------------------------------------------------------------- 各平台产物

def package_windows(version):
    exe = DIST / f"{APP}.exe"
    out = DIST / f"{APP}-{version}-win-x64.exe"
    shutil.copy2(exe, out)
    return [out]


def package_macos(version):
    app = DIST / f"{APP}.app"
    if not app.exists():
        raise SystemExit("没找到 dist/VibeBoard.app，PyInstaller 可能没成功")
    # 广告签名：没有开发者证书时至少让 Gatekeeper 少报一层错
    try:
        run(["codesign", "--force", "--deep", "--sign", "-", str(app)])
    except Exception as e:
        print("签名跳过：", e)

    stage = BUILD / "dmg"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    run(["cp", "-R", str(app), str(stage / f"{APP}.app")])
    readme = stage / "首次打开看这里.txt"
    readme.write_text(
        "这个应用没有 Apple 开发者签名，直接双击会被系统拦下来。\n\n"
        "第一次打开请：右键点 VibeBoard → 选「打开」→ 再点一次「打开」。\n"
        "如果提示「已损坏」，在终端里执行：\n\n"
        f"    xattr -dr com.apple.quarantine /Applications/{APP}.app\n\n"
        "然后把 VibeBoard.app 拖进「应用程序」文件夹即可。\n",
        encoding="utf-8")

    dmg = DIST / f"{APP}-{version}-macos-{arch()}.dmg"
    if dmg.exists():
        dmg.unlink()
    run(["hdiutil", "create", "-volname", APP, "-srcfolder", str(stage),
         "-ov", "-format", "UDZO", str(dmg)])
    return [dmg]


def _deb_control(version, size_kb, machine):
    depends = "libc6, libx11-6, libxext6, libxrender1, libfontconfig1, libfreetype6, libxkbcommon0"
    return (f"Package: vibeboard\n"
            f"Version: {version}\n"
            f"Section: utils\n"
            f"Priority: optional\n"
            f"Architecture: {machine}\n"
            f"Installed-Size: {size_kb}\n"
            f"Depends: {depends}\n"
            f"Maintainer: trueWangSyutung <https://github.com/trueWangSyutung>\n"
            f"Description: VibeBoard desktop client\n"
            f" AI coding agent status screen for an ESP32-S3 desk display.\n"
            f" Reads local agent sessions and Windows notifications, then pushes\n"
            f" them to the board over USB serial.\n")


def _desktop_entry():
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=VibeBoard\n"
            "Comment=AI 状态屏\n"
            f"Exec=/usr/bin/vibeboard\n"
            "Icon=vibeboard\n"
            "Terminal=false\n"
            "Categories=Utility;\n"
            "StartupWMClass=VibeBoard\n")


def package_linux(version):
    binary = DIST / APP
    if not binary.exists():
        raise SystemExit("没找到 dist/VibeBoard，PyInstaller 可能没成功")
    machine = "arm64" if arch() == "arm64" else "amd64"
    root = BUILD / "deb" / "vibeboard"

    if root.exists():
        shutil.rmtree(root)
    (root / "DEBIAN").mkdir(parents=True)
    (root / "usr" / "lib" / "vibeboard").mkdir(parents=True)
    (root / "usr" / "bin").mkdir(parents=True)
    (root / "usr" / "share" / "applications").mkdir(parents=True)
    (root / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps").mkdir(parents=True)

    shutil.copy2(binary, root / "usr" / "lib" / "vibeboard" / APP)
    os.chmod(root / "usr" / "lib" / "vibeboard" / APP, 0o755)
    os.symlink(f"/usr/lib/vibeboard/{APP}", root / "usr" / "bin" / "vibeboard")
    (root / "usr" / "share" / "applications" / "vibeboard.desktop").write_text(
        _desktop_entry(), encoding="utf-8")
    png = icon_for("png")
    if png:
        shutil.copy2(png, root / "usr" / "share" / "icons" / "hicolor" / "256x256"
                     / "apps" / "vibeboard.png")

    size_kb = int(sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) / 1024)
    (root / "DEBIAN" / "control").write_text(
        _deb_control(version, size_kb, machine), encoding="utf-8")

    deb = DIST / f"vibeboard_{version}_{machine}.deb"
    if deb.exists():
        deb.unlink()
    run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(root), str(deb)])

    tarball = DIST / f"{APP}-{version}-linux-{arch()}.tar.gz"
    if tarball.exists():
        tarball.unlink()
    stage = BUILD / "linux-tar" / APP
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    shutil.copy2(binary, stage / APP)
    os.chmod(stage / APP, 0o755)
    run(["tar", "-czf", str(tarball), "-C", str(stage.parent), APP])
    return [deb, tarball]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=None)
    ap.add_argument("--skip-pyi", action="store_true")
    a = ap.parse_args()

    version = a.version
    if not version:
        for line in (PC / "vibe_gui.py").read_text(encoding="utf-8").splitlines():
            if line.startswith("APP_VER"):
                version = line.split("=")[1].strip().strip('"')
                break
    print(f"VibeBoard {version} · {sys.platform} · {arch()}")

    if not a.skip_pyi:
        pyinstaller(version)

    if WIN:
        out = package_windows(version)
    elif MAC:
        out = package_macos(version)
    else:
        out = package_linux(version)

    for p in out:
        print(f"\n产物 {p.name}  {p.stat().st_size / 1048576:.1f} MB")


if __name__ == "__main__":
    main()
