"""Win32 window management helper for TTDBOT-AI desktop companion mode.

Supports toggling always-on-top (HWND_TOPMOST) for the TTDBOT-AI app window
by title match without injecting anything into other windows or browsers.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import platform
from typing import Optional

_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOMOVE = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_NOACTIVATE = 0x0010


def _find_window_by_title(substring: str) -> Optional[int]:
    if platform.system() != "Windows":
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    matches: list[int] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if substring.lower() in buf.value.lower():
            matches.append(hwnd)
            return False
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return matches[0] if matches else None


def set_window_topmost(title_substring: str, enabled: bool) -> bool:
    """Toggle WS_EX_TOPMOST on the TTDBOT-AI companion window. Returns True on success."""
    if platform.system() != "Windows":
        return False
    hwnd = _find_window_by_title(title_substring)
    if not hwnd:
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    insert_after = wintypes.HWND(_HWND_TOPMOST if enabled else _HWND_NOTOPMOST)
    ok = user32.SetWindowPos(
        wintypes.HWND(hwnd),
        insert_after,
        0,
        0,
        0,
        0,
        _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
    )
    return bool(ok)
