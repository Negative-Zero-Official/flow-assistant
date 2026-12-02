"""Bring a window to the foreground despite Windows' focus-stealing rules.

The Flow Launcher plugin calls AllowSetForegroundWindow(ASFW_ANY) before posting to the service,
so a plain SetForegroundWindow normally succeeds. If something else grabbed focus in between
(e.g. Flow handing focus back to the previous window when it hides), fall back to temporarily
attaching to the foreground thread's input queue, which Windows permits.
"""

import ctypes
import logging
from ctypes import wintypes

log = logging.getLogger(__name__)

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
_user32.BringWindowToTop.argtypes = [wintypes.HWND]
_user32.SetFocus.argtypes = [wintypes.HWND]
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD

SW_SHOW = 5


def foreground_hwnd() -> int:
    return _user32.GetForegroundWindow() or 0


def force_foreground(hwnd: int) -> bool:
    if foreground_hwnd() == hwnd:
        return True
    if _user32.SetForegroundWindow(hwnd) and foreground_hwnd() == hwnd:
        return True

    fg = foreground_hwnd()
    fg_thread = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
    me = _kernel32.GetCurrentThreadId()
    attached = False
    try:
        if fg_thread and fg_thread != me:
            attached = bool(_user32.AttachThreadInput(me, fg_thread, True))
        _user32.ShowWindow(hwnd, SW_SHOW)
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
        _user32.SetFocus(hwnd)
    finally:
        if attached:
            _user32.AttachThreadInput(me, fg_thread, False)
    ok = foreground_hwnd() == hwnd
    if not ok:
        log.warning("Could not take foreground (foreground is still %s)", foreground_hwnd())
    return ok
