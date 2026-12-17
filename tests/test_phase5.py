"""Fase 5: buka aplikasi dan kontrol jendela (dengan jendela palsu)."""
import os
import sys

import pytest

from app.actions import window as wa
from app.actions.base import StepError
from app.core.winapi import WindowInfo
from tests.test_phase4 import OWN, run_steps, step


class FakeOps:
    """Pengganti winapi untuk operasi jendela."""

    def __init__(self, windows):
        self.windows = windows          # list yang sama dengan list_windows palsu
        self.focused = []
        self.fg = 0
        self.maximized = set()
        self.closed = []
        self.refuse_close = set()
        self.refuse_focus = False

    def foreground_window(self):
        return self.fg

    def focus_window(self, hwnd, timeout_s=1.5):
        if self.refuse_focus:
            return False
        self.focused.append(hwnd)
        self.fg = hwnd
        return True

    def is_window(self, hwnd):
        return any(w.hwnd == hwnd for w in self.windows)

    def is_hung(self, hwnd):
        return False

    def is_maximized(self, hwnd):
        return hwnd in self.maximized

    def maximize_window(self, hwnd):
        self.maximized.add(hwnd)
        return True

    def close_window(self, hwnd):
        self.closed.append(hwnd)
        if hwnd not in self.refuse_close:
            self.windows[:] = [w for w in self.windows if w.hwnd != hwnd]
        return True


def win(hwnd, title, process="app.exe", pid=500):
    return WindowInfo(hwnd=hwnd, title=title, process=process, pid=pid,
                      left=0, top=0, right=800, bottom=600)


def run_with(steps, tmp_path, windows, ops, launch=None, dry_run=False):
    extra = {"winops": ops}
    if launch is not None:
        extra["launch"] = launch
    return run_steps(steps, tmp_path, windows=windows, extra=extra, dry_run=dry_run)


@pytest.fixture
def exe(tmp_path):
    path = tmp_path / "kasir.exe"
    path.write_bytes(b"MZ")
    return path


# ------------------------------------------------------------- resolve
def test_resolve_path_variants(tmp_path, exe):
    assert wa.resolve_path(str(exe)) == str(exe)
    assert wa.resolve_path(f'"{exe}"') == str(exe)
    assert wa.resolve_path("https://contoh.id/login") == "https://contoh.id/login"
    assert wa.resolve_path("kasir.exe", tmp_path) == str(exe.resolve())
    assert wa.resolve_path("notepad.exe").lower().endswith("notepad.exe")
    with pytest.raises(StepError, match="tidak ditemukan"):
        wa.resolve_path(str(tmp_path / "tidak_ada.exe"))
    with pytest.raises(StepError, match="tidak ditemukan"):
        wa.resolve_path("aplikasi_yang_tidak_ada_123.exe")
    with pytest.raises(StepError, match="Isi path"):
        wa.resolve_path("  ")


# ------------------------------------------------------------- open_app
def test_open_app_launches_and_waits_for_window(tmp_path, exe):
    windows = [win(1, "Lain", "lain.exe", 10)]
    ops = FakeOps(windows)
    launched = []

    def launch(target, args, cwd):
        launched.append((target, args, cwd))
        windows.insert(0, win(7, "Kasir - Login", "kasir.exe", 77))
        return 77

    s = step("open_app", path=str(exe), args="--mode {{m}}", window_title="Kasir",
             reuse_existing=True)
    s.timeout_s = 2
    result, _, player = run_steps([s], tmp_path, windows=windows,
                                  extra={"winops": ops, "launch": launch},
                                  variables={"m": {"value": "uji"}})
    assert result.status == "berhasil", result.message
    assert launched == [(str(exe), "--mode uji", "")]
    assert ops.focused[-1] == 7 and player.ctx.extra["last_window"] == 7


def test_open_app_reuses_existing_window(tmp_path, exe):
    windows = [win(3, "Kasir - Menu", "kasir.exe")]
    ops = FakeOps(windows)
    s = step("open_app", path=str(exe), window_process="KASIR.exe", reuse_existing=True)
    result, _, _ = run_with([s], tmp_path, windows, ops,
                            launch=lambda *a: pytest.fail("tidak boleh dijalankan"))
    assert result.status == "berhasil" and ops.focused == [3]


def test_open_app_without_criteria_takes_new_window_of_process(tmp_path, exe):
    windows = [win(1, "Lama", "x.exe", 10)]
    ops = FakeOps(windows)

    def launch(target, args, cwd):
        windows.append(win(9, "Jendela lain baru", "y.exe", 20))
        windows.append(win(8, "Kasir", "kasir.exe", os.getpid() + 999))
        return os.getpid() + 999

    s = step("open_app", path=str(exe), reuse_existing=True)
    s.timeout_s = 2
    result, _, _ = run_with([s], tmp_path, windows, ops, launch=launch)
    assert result.status == "berhasil" and ops.focused == [8]


def test_open_app_timeout_message(tmp_path, exe):
    ops = FakeOps([])
    s = step("open_app", path=str(exe), window_title="Tidak Muncul")
    s.timeout_s = 0.3
    result, _, _ = run_with([s], tmp_path, [], ops, launch=lambda *a: 5)
    assert result.status == "gagal"
    assert "Batas waktu" in result.message and "Tidak Muncul" in result.message


def test_open_app_dry_run_does_not_launch(tmp_path, exe):
    s = step("open_app", path=str(exe), window_title="X")
    result, _, _ = run_with([s], tmp_path, [], FakeOps([]), dry_run=True,
                            launch=lambda *a: pytest.fail("dry run tidak boleh menjalankan"))
    assert result.status == "berhasil"


def test_open_app_missing_file_is_clear_error(tmp_path):
    s = step("open_app", path=str(tmp_path / "hilang.exe"))
    result, _, _ = run_with([s], tmp_path, [], FakeOps([]))
    assert result.status == "gagal" and "File tidak ditemukan" in result.message


def test_open_app_ignores_own_window(tmp_path, exe):
    windows = [win(2, "Kasir (MacroFlow)", "python.exe", OWN)]
    ops = FakeOps(windows)
    launched = []

    def launch(*a):
        launched.append(a)
        windows.append(win(4, "Kasir", "kasir.exe", 40))
        return 40

    s = step("open_app", path=str(exe), window_title="Kasir")
    s.timeout_s = 2
    result, _, _ = run_with([s], tmp_path, windows, ops, launch=launch)
    assert result.status == "berhasil" and launched and ops.focused == [4]


# ----------------------------------------------------- kontrol jendela
def test_focus_maximize_close(tmp_path):
    windows = [win(1, "Laporan - Excel", "excel.exe"), win(2, "Catatan", "notepad.exe")]
    ops = FakeOps(windows)
    steps = [step("focus_window", window_title="catatan"),
             step("maximize_window", window_process="excel.exe"),
             step("close_window", window_title="Catatan", title_match="persis")]
    result, _, _ = run_with(steps, tmp_path, windows, ops)
    assert result.status == "berhasil", result.message
    assert ops.focused == [2, 1] and ops.maximized == {1} and ops.closed == [2]
    assert [w.hwnd for w in windows] == [1]


def test_focus_prefers_foreground_match(tmp_path):
    windows = [win(1, "Data 1 - Excel", "excel.exe"), win(2, "Data 2 - Excel", "excel.exe")]
    ops = FakeOps(windows)
    ops.fg = 2
    result, _, _ = run_with([step("focus_window", window_process="excel.exe")], tmp_path,
                            windows, ops)
    assert result.status == "berhasil" and ops.focused == [2]


def test_window_not_found_and_no_criteria(tmp_path):
    s = step("focus_window", window_title="Tidak Ada")
    s.timeout_s = 0.2
    result, _, _ = run_with([s], tmp_path, [win(1, "Lain")], FakeOps([]))
    assert result.status == "gagal" and "Tidak Ada" in result.message
    result, _, _ = run_with([step("focus_window")], tmp_path, [], FakeOps([]))
    assert result.status == "gagal" and "Isi judul atau proses" in result.message


def test_close_window_reports_confirmation_dialog(tmp_path):
    windows = [win(5, "Dokumen*", "word.exe")]
    ops = FakeOps(windows)
    ops.refuse_close.add(5)
    s = step("close_window", window_title="Dokumen")
    s.timeout_s = 0.3
    result, _, _ = run_with([s], tmp_path, windows, ops)
    assert result.status == "gagal" and "konfirmasi" in result.message


def test_focus_refused_is_clear_error(tmp_path):
    windows = [win(5, "Admin App")]
    ops = FakeOps(windows)
    ops.refuse_focus = True
    result, _, _ = run_with([step("focus_window", window_title="Admin")], tmp_path,
                            windows, ops)
    assert result.status == "gagal" and "tidak bisa dibawa ke depan" in result.message


# ------------------------------------------------------ Notepad sungguhan
@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("MACROFLOW_REAL_UI") != "1",
                    reason="Set MACROFLOW_REAL_UI=1 untuk tes dengan Notepad sungguhan")
def test_real_notepad_open_focus_close(tmp_path):
    from app.core import winapi
    doc = tmp_path / "catatan_uji.txt"
    doc.write_text("halo", encoding="utf-8")
    steps = [step("open_app", path="notepad.exe", args=f'"{doc}"', window_title="catatan_uji",
                  reuse_existing=False),
             step("maximize_window", window_title="catatan_uji"),
             step("close_window", window_title="catatan_uji")]
    for s in steps:
        s.timeout_s = 15
    class Live:
        def __iter__(self):
            return iter(winapi.list_windows())

    result, _, _ = run_steps(steps, tmp_path, windows=Live(), extra={})
    leftover = [w for w in winapi.list_windows() if "catatan_uji" in w.title]
    for w in leftover:
        winapi.close_window(w.hwnd)
    assert result.status == "berhasil", result.message
    assert not leftover
