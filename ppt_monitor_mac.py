"""macOS 平台 PPT / Keynote / WPS 全屏放映检测、全屏空间置顶与鼠标穿透模块。"""

from __future__ import annotations

import subprocess
import sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

IS_MAC = sys.platform == "darwin"

# macOS AppleScript 一次性检测 Keynote 与 Microsoft PowerPoint 的放映状态（精准且免屏幕录制权限）
_APPLESCRIPT_CHECK = r'''
set isPlaying to false
try
    tell application "System Events"
        set procNames to name of every process
    end tell
    if procNames contains "Keynote" then
        tell application "Keynote"
            if playing then set isPlaying to true
        end tell
    end if
    if (not isPlaying) and (procNames contains "Microsoft PowerPoint") then
        tell application "Microsoft PowerPoint"
            if (count of slide show windows) > 0 then set isPlaying to true
        end tell
    end if
    if (not isPlaying) and (procNames contains "wpsoffice") then
        tell application "System Events"
            tell process "wpsoffice"
                repeat with w in windows
                    try
                        if value of attribute "AXFullScreen" of w is true then
                            set isPlaying to true
                            exit repeat
                        end if
                    end try
                end repeat
            end tell
        end tell
    end if
end try
return isPlaying
'''


def is_presentation_playing() -> bool:
    """检测 macOS 上 Keynote / PowerPoint / WPS 是否正在全屏放映。"""
    if not IS_MAC:
        return False
    try:
        res = subprocess.run(
            ["osascript", "-e", _APPLESCRIPT_CHECK],
            capture_output=True,
            text=True,
            timeout=1.2,
        )
        return res.stdout.strip().lower() == "true"
    except Exception:
        return False


def configure_macos_floating_window(widget: QWidget, click_through: bool = False) -> None:
    """配置 macOS 原生 NSWindow 属性，使悬浮窗可稳稳浮在全屏 Keynote / PPT 桌面之上且不抢焦点。"""
    if not IS_MAC:
        widget.setAttribute(Qt.WA_TransparentForMouseEvents, click_through)
        return

    try:
        import ctypes
        import objc
        from Cocoa import (
            NSWindowCollectionBehaviorCanJoinAllSpaces,
            NSWindowCollectionBehaviorFullScreenAuxiliary,
            NSWindowCollectionBehaviorStationary,
            NSScreenSaverWindowLevel,
        )

        # PySide6 的 winId() 在 macOS 上返回 NSView* 指针
        view_ptr = int(widget.winId())
        if not view_ptr:
            return
        ns_view = objc.objc_object(c_void_p=ctypes.c_void_p(view_ptr))
        ns_window = ns_view.window()
        if ns_window is None:
            return

        # 置顶层级高于全屏 Keynote/PPT，且允许出现在所有全屏 Space 上
        ns_window.setLevel_(NSScreenSaverWindowLevel)
        behavior = (
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
            | NSWindowCollectionBehaviorStationary
        )
        ns_window.setCollectionBehavior_(behavior)
        ns_window.setIgnoresMouseEvents_(bool(click_through))
    except Exception:
        # 若未安装 pyobjc-framework-Cocoa，则优雅降级到 Qt 原生属性
        widget.setAttribute(Qt.WA_TransparentForMouseEvents, click_through)
