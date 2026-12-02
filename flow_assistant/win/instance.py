"""Single-instance lock via a named mutex (released automatically when the process exits)."""

import ctypes
from ctypes import wintypes

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
ERROR_ALREADY_EXISTS = 183

_handle = None


def acquire(name: str = "Local\\FlowAssistantService") -> bool:
    """Return True if this is the only instance. Keep the process alive to hold the lock."""
    global _handle
    _handle = _kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS
