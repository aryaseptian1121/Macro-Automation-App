"""Pembungkus kecil Windows API lewat ctypes: jendela, monitor, kursor, fokus.

Semua koordinat dalam piksel fisik (proses memakai DPI awareness
Per-Monitor V2, lihat ``app.core.dpi``).
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from functools import lru_cache

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("app.core.winapi hanya untuk Windows.")

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
try:
    shcore = ctypes.WinDLL("shcore")
except OSError:  # pragma: no cover - Windows < 8.1
    shcore = None

GA_ROOT = 2
SW_RESTORE = 9
SW_MAXIMIZE = 3
WM_CLOSE = 0x0010
DWMWA_CLOAKED = 14
MDT_EFFECTIVE_DPI = 0
MONITORINFOF_PRIMARY = 1
MONITOR_DEFAULTTONEAREST = 2
HWND_TOPMOST = -1
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
SM_CXDOUBLECLK, SM_CYDOUBLECLK = 36, 37
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_MOVE = 0x0001
PROCESS_SYNCHRONIZE = 0x00100000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                     ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32)]


user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, MONITORENUMPROC,
                                       wintypes.LPARAM]
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                               ctypes.c_void_p]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
user32.WaitForInputIdle.argtypes = [wintypes.HANDLE, wintypes.DWORD]
user32.WaitForInputIdle.restype = wintypes.DWORD
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsHungAppWindow.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p,
                                         wintypes.DWORD]


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    process: str
    pid: int
    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0
    class_name: str = ""

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    left: int
    top: int
    width: int
    height: int
    primary: bool
    scale: float  # 1.0 = 100 %
    device: str


# ------------------------------------------------------------------ jendela
def root_window(hwnd: int) -> int:
    if not hwnd:
        return 0
    return user32.GetAncestor(hwnd, GA_ROOT) or hwnd


def window_from_point(x: int, y: int) -> int:
    """Handle jendela tingkat atas di titik layar (x, y); 0 jika tidak ada."""
    return root_window(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))) or 0)


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return (0, 0, 0, 0)
    return (rect.left, rect.top, rect.right, rect.bottom)


@lru_cache(maxsize=512)
def _process_name_cached(pid: int, _bucket: int) -> str:
    try:
        return psutil.Process(pid).name()
    except (psutil.Error, OSError):
        return ""


def process_name(pid: int) -> str:
    # PID bisa dipakai ulang oleh proses lain; cache hanya berlaku ±30 detik.
    return _process_name_cached(pid, int(time.monotonic() // 30)) if pid else ""


def window_info(hwnd: int) -> WindowInfo | None:
    if not hwnd or not user32.IsWindow(hwnd):
        return None
    pid = window_pid(hwnd)
    left, top, right, bottom = window_rect(hwnd)
    return WindowInfo(hwnd=int(hwnd), title=window_title(hwnd), process=process_name(pid),
                      pid=pid, left=left, top=top, right=right, bottom=bottom,
                      class_name=window_class(hwnd))


def is_cloaked(hwnd: int) -> bool:
    value = ctypes.c_int(0)
    res = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value),
                                       ctypes.sizeof(value))
    return res == 0 and value.value != 0


def list_windows() -> list[WindowInfo]:
    """Jendela tingkat atas yang terlihat, urut dari paling depan.

    Jendela tanpa judul ikut didaftar karena sebagian target penting memang
    tidak berjudul, misalnya taskbar Windows (kelas Shell_TrayWnd).
    """
    handles: list[int] = []

    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd) and not is_cloaked(hwnd):
            handles.append(int(hwnd))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    result = []
    for hwnd in handles:
        info = window_info(hwnd)
        if info is not None and info.width > 0 and info.height > 0:
            result.append(info)
    return result


def is_own_window(hwnd: int) -> bool:
    return bool(hwnd) and window_pid(hwnd) == os.getpid()


def foreground_window() -> int:
    return root_window(user32.GetForegroundWindow() or 0)


def _try_foreground(hwnd: int) -> bool:
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    return foreground_window() == hwnd


def focus_window(hwnd: int, timeout_s: float = 1.5) -> bool:
    """Bawa jendela ke depan. True jika berhasil menjadi jendela aktif.

    Windows menolak SetForegroundWindow dari proses yang bukan pemilik input
    terakhir. Cara membukanya TANPA menekan tombol apa pun (tombol Alt bisa
    membuka menu di jendela target lalu mengacaukan ketikan berikutnya):
    1. langsung, 2. menumpang antrean input thread jendela depan
    (AttachThreadInput), 3. kirim gerakan mouse 0 piksel supaya proses ini
    menjadi pemilik input terakhir.
    """
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    if foreground_window() == hwnd:
        return True
    deadline = time.monotonic() + timeout_s
    while True:
        if _try_foreground(hwnd):
            return True
        fg = user32.GetForegroundWindow()
        fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        own_thread = kernel32.GetCurrentThreadId()
        if fg_thread and fg_thread != own_thread:
            if user32.AttachThreadInput(own_thread, fg_thread, True):
                try:
                    ok = _try_foreground(hwnd)
                finally:
                    user32.AttachThreadInput(own_thread, fg_thread, False)
                if ok:
                    return True
        user32.mouse_event(MOUSEEVENTF_MOVE, 0, 0, 0, None)
        if _try_foreground(hwnd):
            return True
        time.sleep(0.05)
        if foreground_window() == hwnd:
            return True
        if time.monotonic() >= deadline:
            return False


def is_window(hwnd: int) -> bool:
    """Jendela masih ada dan terlihat."""
    return bool(hwnd) and bool(user32.IsWindow(hwnd)) and bool(user32.IsWindowVisible(hwnd))


def is_maximized(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsZoomed(hwnd))


def is_minimized(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsIconic(hwnd))


def is_hung(hwnd: int) -> bool:
    """True jika jendela tidak merespons (Windows menandainya "Not Responding")."""
    return bool(hwnd) and bool(user32.IsHungAppWindow(hwnd))


def wait_input_idle(pid: int, timeout_ms: int = 3000) -> bool:
    """Tunggu thread UI proses ``pid`` siap menerima input (WaitForInputIdle)."""
    if not pid:
        return False
    handle = kernel32.OpenProcess(PROCESS_SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION,
                                  False, pid)
    if not handle:
        return False
    try:
        return user32.WaitForInputIdle(handle, timeout_ms) == 0
    finally:
        kernel32.CloseHandle(handle)


def maximize_window(hwnd: int) -> bool:
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    user32.ShowWindow(hwnd, SW_MAXIMIZE)
    return True


def close_window(hwnd: int) -> bool:
    """Minta jendela menutup diri (seperti klik tombol X)."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    return bool(user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))


# ------------------------------------------------------------- layar & kursor
def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def set_cursor_pos(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))


def scale_at(x: int, y: int) -> float:
    """Skala tampilan (1.0 = 100 %) monitor yang memuat titik layar (x, y)."""
    if shcore is None:
        return 1.0
    hmon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
    dpi_x, dpi_y = wintypes.UINT(0), wintypes.UINT(0)
    if not hmon or shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x),
                                           ctypes.byref(dpi_y)) != 0:
        return 1.0
    return dpi_x.value / 96.0


def place_window(hwnd: int, left: int, top: int, width: int, height: int,
                 topmost: bool = True, activate: bool = False) -> bool:
    """Pindahkan jendela ke koordinat FISIK layar (tidak bergantung skala Qt)."""
    flags = SWP_SHOWWINDOW | (0 if activate else SWP_NOACTIVATE)
    after = wintypes.HWND(HWND_TOPMOST) if topmost else None
    return bool(user32.SetWindowPos(hwnd, after, int(left), int(top), int(width),
                                    int(height), flags))


def virtual_screen() -> tuple[int, int, int, int]:
    """(left, top, width, height) seluruh desktop gabungan semua monitor."""
    gsm = user32.GetSystemMetrics
    return (gsm(SM_XVIRTUALSCREEN), gsm(SM_YVIRTUALSCREEN),
            gsm(SM_CXVIRTUALSCREEN), gsm(SM_CYVIRTUALSCREEN))


def double_click_time_ms() -> int:
    return int(user32.GetDoubleClickTime())


def double_click_size() -> tuple[int, int]:
    return (user32.GetSystemMetrics(SM_CXDOUBLECLK), user32.GetSystemMetrics(SM_CYDOUBLECLK))


def monitors() -> list[MonitorInfo]:
    handles: list[int] = []

    def cb(hmon, _hdc, _rect, _lparam):
        handles.append(hmon)
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    result = []
    for i, hmon in enumerate(handles):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            continue
        scale = 1.0
        if shcore is not None:
            dpi_x, dpi_y = wintypes.UINT(0), wintypes.UINT(0)
            if shcore.GetDpiForMonitor(wintypes.HMONITOR(hmon), MDT_EFFECTIVE_DPI,
                                       ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
                scale = dpi_x.value / 96.0
        r = info.rcMonitor
        result.append(MonitorInfo(index=i + 1, left=r.left, top=r.top,
                                  width=r.right - r.left, height=r.bottom - r.top,
                                  primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
                                  scale=scale, device=info.szDevice))
    result.sort(key=lambda m: (not m.primary, m.left, m.top))
    return [MonitorInfo(**{**m.__dict__, "index": i + 1}) for i, m in enumerate(result)]
