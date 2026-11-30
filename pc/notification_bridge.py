#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""已废弃：通知改为直接读取系统数据库（见 notify_center.py）。

这个模块只保留转发，旧代码里 ``from notification_bridge import read_notifications``
仍然可用，不再需要 MSIX 组件或证书。
"""

from notify_center import NotifyCenter, read_notifications, snapshot


def open_listener():
    """不再需要单独的通知组件。"""
    return False


__all__ = ["NotifyCenter", "read_notifications", "snapshot", "open_listener"]
