#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一的程序入口。

- 无参数          打开图形界面
- --service       后台常驻服务（无窗口）
- --install / --uninstall / --stop / --status   服务管理
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SERVICE_FLAGS = ("--service", "--install", "--uninstall", "--stop", "--status")


def main():
    argv = sys.argv[1:]
    if any(f in argv for f in SERVICE_FLAGS):
        import vibe_service
        return vibe_service.main(argv)
    import vibe_gui
    vibe_gui.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
