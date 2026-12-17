from dataclasses import dataclass

import pytest

from app.core.locator import Locator, TargetNotFound, choose_window
from app.core.safety import RunToken


@dataclass(frozen=True)
class W:
    hwnd: int
    title: str
    process: str
    pid: int = 100
    left: int = 0
    top: int = 0
    right: int = 800
    bottom: int = 600

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top


OWN = 1


def test_choose_exact_title_frontmost_first():
    ws = [W(1, "Lain", "x.exe"), W(2, "Untitled - Notepad", "notepad.exe"),
          W(3, "Untitled - Notepad", "notepad.exe")]
    assert choose_window(ws, "Untitled - Notepad", "notepad.exe", OWN).hwnd == 2


def test_choose_ignores_star_and_case():
    ws = [W(5, "*untitled - Notepad", "Notepad.exe")]
    assert choose_window(ws, "Untitled - Notepad", "notepad.exe", OWN).hwnd == 5


def test_choose_single_process_window_when_title_changed():
    ws = [W(7, "laporan.txt - Notepad", "notepad.exe"), W(8, "Untitled", "chrome.exe")]
    assert choose_window(ws, "Untitled - Notepad", "notepad.exe", OWN).hwnd == 7


def test_choose_ambiguous_or_missing_fails():
    ws = [W(7, "a.txt - Notepad", "notepad.exe"), W(8, "b.txt - Notepad", "notepad.exe")]
    with pytest.raises(TargetNotFound, match="tidak bisa dipastikan"):
        choose_window(ws, "Tagihan", "notepad.exe", OWN)
    with pytest.raises(TargetNotFound, match="tidak ditemukan"):
        choose_window(ws, "Excel", "excel.exe", OWN)
    with pytest.raises(TargetNotFound, match="tidak bisa dipastikan"):
        choose_window(ws, "", "notepad.exe", OWN)


def test_choose_untitled_taskbar_by_position_and_class():
    taskbar = W(77, "", "explorer.exe", left=0, top=1032, right=1920, bottom=1080)
    desktop = W(78, "Program Manager", "explorer.exe", left=0, top=0, right=1920, bottom=1080)
    folder = W(79, "Downloads", "explorer.exe", left=50, top=50, right=900, bottom=700)
    tray2 = W(80, "", "explorer.exe", left=-1920, top=1032, right=0, bottom=1080)
    ws = [folder, tray2, taskbar, desktop]
    # Rekaman lama tanpa kelas jendela: jendela tanpa judul di titik rekaman.
    assert choose_window(ws, "", "explorer.exe", OWN, pos=(960, 1056)).hwnd == 77
    assert choose_window(ws, "", "explorer.exe", OWN, pos=(-500, 1056)).hwnd == 80
    @dataclass(frozen=True)
    class WC(W):
        class_name: str = ""

    ws_cls = [WC(**w.__dict__, class_name="Shell_TrayWnd" if w.hwnd == 77 else "Other")
              for w in ws]
    assert choose_window(ws_cls, "", "explorer.exe", OWN, class_name="Shell_TrayWnd").hwnd == 77


def test_choose_skips_own_windows():
    ws = [W(1, "MacroFlow", "python.exe", pid=OWN)]
    with pytest.raises(TargetNotFound):
        choose_window(ws, "MacroFlow", "python.exe", OWN)


def make_locator(windows, default=None):
    return Locator(RunToken(), default or {}, list_windows=lambda: windows, own_pid=OWN)


def click_params(**over):
    p = {"pos": {"x": 50, "y": 60}, "rel_pos": {"x": 30, "y": 40},
         "window_title": "Untitled - Notepad", "window_process": "notepad.exe",
         "locator_order": ["uia", "image", "ocr", "relative"]}
    p.update(over)
    return p


def test_relative_follows_moved_window():
    loc = make_locator([W(9, "Untitled - Notepad", "notepad.exe", left=-1500, top=200,
                          right=-700, bottom=800)])
    t = loc.locate(click_params(), timeout_s=0)
    assert (t.x, t.y, t.hwnd, t.method) == (-1470, 240, 9, "relative")


def test_relative_point_outside_window_fails():
    loc = make_locator([W(9, "Untitled - Notepad", "notepad.exe", right=20, bottom=20)])
    with pytest.raises(TargetNotFound, match="di luar jendela"):
        loc.locate(click_params(), timeout_s=0)


def test_missing_window_waits_until_timeout_then_fails():
    import time
    loc = make_locator([])
    start = time.monotonic()
    with pytest.raises(TargetNotFound, match="tidak ditemukan dalam 0.5 detik"):
        loc.locate(click_params(), timeout_s=0.5)
    assert time.monotonic() - start >= 0.45


def test_window_appearing_later_is_found():
    windows = []
    loc = Locator(RunToken(), {}, list_windows=lambda: list(windows), own_pid=OWN)
    import threading
    threading.Timer(0.3, windows.append, args=(W(4, "Untitled - Notepad", "notepad.exe"),)).start()
    t = loc.locate(click_params(), timeout_s=3)
    assert t.hwnd == 4


def test_only_unusable_methods_is_clear_error():
    loc = make_locator([])
    with pytest.raises(TargetNotFound, match="tidak punya info elemen UIA.*tidak punya gambar"):
        loc.locate(click_params(locator_order=["uia", "image"]), timeout_s=0)
    with pytest.raises(TargetNotFound, match="tidak punya teks OCR"):
        loc.locate(click_params(locator_order=["ocr"]), timeout_s=0)
    with pytest.raises(TargetNotFound, match="kosong"):
        loc.locate(click_params(locator_order=[]), timeout_s=0)


def test_absolute_and_default_window():
    loc = make_locator([W(3, "Kasir", "kasir.exe", left=10, top=10)],
                       default={"title": "Kasir", "process": "kasir.exe"})
    t = loc.locate({"pos": {"x": -20, "y": 5}, "locator_order": ["absolute"]}, 0)
    assert (t.x, t.y, t.hwnd, t.method) == (-20, 5, 3, "absolute")
    t2 = loc.locate({"rel_pos": {"x": 1, "y": 2}, "locator_order": ["relative"]}, 0)
    assert (t2.x, t2.y) == (11, 12)
