"""DPI awareness Per-Monitor V2.

Harus dipanggil sebelum QApplication dibuat dan sebelum modul lain (misalnya
pywinauto) sempat mengatur DPI awareness proses. Dengan Per-Monitor V2 semua
koordinat (hook mouse, SetCursorPos, mss, GetWindowRect) memakai piksel fisik
yang sama di semua monitor, termasuk monitor dengan skala berbeda dan
koordinat negatif.
"""
from __future__ import annotations

import ctypes
import sys

# Nilai handle DPI_AWARENESS_CONTEXT dari WinUser.h
DPI_AWARENESS_CONTEXT_UNAWARE = -1
DPI_AWARENESS_CONTEXT_SYSTEM_AWARE = -2
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE = -3
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4

_MODE_NAMES = {
    0: "Tidak sadar DPI (koordinat bisa meleset)",
    1: "Sadar DPI sistem (koordinat bisa meleset di monitor lain)",
    2: "Per-Monitor",
}

_result = ""


def enable_per_monitor_v2() -> str:
    """Aktifkan DPI awareness Per-Monitor V2. Mengembalikan keterangan hasil."""
    global _result
    if sys.platform != "win32":
        _result = "Bukan Windows, DPI awareness tidak diatur."
        return _result
    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        ok = user32.SetProcessDpiAwarenessContext(
            ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))
    except AttributeError:
        ok = False
    if ok:
        _result = "Per-Monitor V2 aktif."
    elif is_per_monitor_v2():
        _result = "Per-Monitor V2 sudah aktif."
    else:
        _result = f"Per-Monitor V2 gagal diaktifkan. Mode sekarang: {current_mode()}."
    return _result


def is_per_monitor_v2() -> bool:
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    try:
        user32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user32.AreDpiAwarenessContextsEqual.restype = ctypes.c_bool
        user32.AreDpiAwarenessContextsEqual.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        ctx = user32.GetThreadDpiAwarenessContext()
        return bool(user32.AreDpiAwarenessContextsEqual(
            ctypes.c_void_p(ctx), ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)))
    except AttributeError:
        return False


def current_mode() -> str:
    """Keterangan mode DPI awareness proses saat ini, dalam bahasa Indonesia."""
    if sys.platform != "win32":
        return "Bukan Windows"
    if is_per_monitor_v2():
        return "Per-Monitor V2"
    try:
        value = ctypes.c_int(-1)
        ctypes.windll.shcore.GetProcessDpiAwareness(None, ctypes.byref(value))
        return _MODE_NAMES.get(value.value, f"Tidak dikenal ({value.value})")
    except (AttributeError, OSError):
        return "Tidak diketahui"


def last_result() -> str:
    return _result
