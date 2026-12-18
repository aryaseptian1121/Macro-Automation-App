"""Pengulangan tiap sel Excel (F7): rapikan rekaman, loop sel, salin sel, dialog."""
from types import SimpleNamespace

import openpyxl
import pytest

from app.actions.input_backend import DryRunBackend
from app.core.locator import Locator
from app.core.loop_record import (CellRef, WinRef, default_status_at, stable_title,
                                  tidy_block)
from app.core.player import Player, PlayerCallbacks, RunOptions
from app.core.recorder import Recorder, RecEvent
from app.core.safety import RunToken
from app.core.schema import Macro, analyze_structure, new_step
from tests.test_phase4 import step


@pytest.fixture
def qapp(_one_qapplication):
    return _one_qapplication


# ------------------------------------------------------------ bantu
def make_sheet(path, cells, title="Data"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    for ref, value in cells.items():
        ws[ref] = value
    wb.save(path)
    return path


def run(steps, tmp_path, dry_run=False, token=None):
    token = token or RunToken()
    backend = DryRunBackend()
    player = Player(Macro(name="Uji", steps=steps), tmp_path / "macros" / "uji",
                    tmp_path / "logs", RunOptions(countdown_s=0, dry_run=dry_run),
                    token=token, backend=backend,
                    locator=Locator(token, {}, list_windows=lambda: [], own_pid=1),
                    callbacks=PlayerCallbacks(step_state=lambda i, s: None),
                    screenshot=lambda *_: "")
    clip: list[str] = []
    player.ctx.extra["set_clipboard"] = clip.append
    result = player.run()
    typed = [c[1] for c in backend.calls if c[0] == "type"]
    hotkeys = [c for c in backend.calls if c[0] == "hotkey"]
    return result, typed, clip, hotkeys


def cell_values(path, col=None, row=None, sheet="Data"):
    ws = openpyxl.load_workbook(path)[sheet]
    if col is not None:
        return [ws[f"{col}{r}"].value for r in range(1, ws.max_row + 1)]
    return [ws.cell(row=row, column=c).value for c in range(1, ws.max_column + 1)]


def cell_loop(path, body, **params):
    p = {"path": str(path), "start_cell": "A2"}
    p.update(params)
    return [step("excel_for_each_cell", **p), *body, step("end")]


# ------------------------------------------------- rapikan rekaman
def hk(keys, delay=0):
    s = new_step("hotkey")
    s.params["keys"] = keys
    s.delay_after_ms = delay
    return s


def click_in(title, process):
    s = new_step("click")
    s.params.update(window_title=title, window_process=process)
    return s


def test_stable_title():
    assert stable_title("Data Resi.xlsx - Excel", "EXCEL.EXE") == "Data Resi.xlsx"
    assert stable_title("Portal Kirim - Google Chrome", "chrome.exe") == "Google Chrome"
    assert stable_title("Halaman — Mozilla Firefox", "firefox.exe") == "Mozilla Firefox"
    assert stable_title("Kalkulator", "calc.exe") == "Kalkulator"


def test_tidy_block_converts_copy_and_alt_tab():
    copy1, tab1, click_web, paste, enter, tab2 = (
        hk("ctrl+c", 120), hk("alt+tab", 300), click_in("Portal - Google Chrome", "chrome.exe"),
        hk("ctrl+v"), new_step("press_key"), hk("alt+tab", 5000))
    copy2 = hk("ctrl+c")
    block = [copy1, tab1, click_web, paste, enter, tab2, copy2]
    cells = {copy1.id: CellRef("Data.xlsx", "Data", "A2", "C:/x/Data.xlsx"),
             copy2.id: CellRef("Data.xlsx", "Data", "B2", "C:/x/Data.xlsx")}
    windows = {tab2.id: WinRef("Portal - Google Chrome", "chrome.exe"),
               copy2.id: WinRef("Data.xlsx - Excel", "EXCEL.EXE")}
    out, stats = tidy_block(block, windows, cells, WinRef(), loop_book="Data.xlsx",
                            loop_sheet="Data", loop_path="C:/x/Data.xlsx")
    assert stats == {"copy": 2, "switch": 2}
    assert [s.type for s in out] == ["excel_copy_cell", "focus_window", "click", "hotkey",
                                     "press_key", "focus_window", "excel_copy_cell"]
    assert out[0].params["cell"] == "A2" and out[0].params["variable"] == "sel"
    assert out[0].params["sheet"] == "" and out[0].delay_after_ms == 120
    assert out[6].params["cell"] == "B2" and out[6].params["variable"] == "sel2"
    # Alt+Tab pertama → jendela dari klik berikutnya (Chrome); kedua → Excel.
    assert out[1].params["window_process"] == "chrome.exe"
    assert out[1].params["window_title"] == "Google Chrome"
    assert out[5].params["window_title"] == "Data.xlsx"
    assert out[5].params["window_process"] == "EXCEL.EXE"
    assert out[1].delay_after_ms == 300


def test_tidy_block_keeps_what_it_cannot_resolve():
    other_book, tab_end, tab_unknown = hk("ctrl+c"), hk("alt+tab"), hk("alt+tab")
    cells = {other_book.id: CellRef("Lain.xlsx", "S", "A1")}
    block = [other_book, tab_unknown, hk("ctrl+v", 4000)]
    out, stats = tidy_block(block, {}, cells, WinRef(), "Data.xlsx", "Data")
    assert [s.type for s in out] == ["hotkey", "hotkey", "hotkey"] and stats["switch"] == 0
    # Batas jeda langkah terakhir sebelum F7.
    assert out[-1].delay_after_ms == 1000
    # Alt+Tab di akhir putaran: tujuan = jendela saat F7 kedua ditekan.
    out, _ = tidy_block([tab_end], {}, {}, WinRef("Data.xlsx - Excel", "EXCEL.EXE"),
                        "Data.xlsx", "Data")
    assert out[0].type == "focus_window" and out[0].params["window_title"] == "Data.xlsx"
    # Jendela MacroFlow sendiri tidak dijadikan tujuan.
    out, _ = tidy_block([tab_end], {}, {}, WinRef("MacroFlow", "MacroFlow.exe"), "D", "S")
    assert out[0].type == "hotkey"


def test_default_status_place():
    assert default_status_at("bawah", 20, 3) == "D"
    assert default_status_at("samping", 4, 9) == "5"


# ------------------------------------------------- perekam (tanpa hook)
def test_recorder_loop_markers(tmp_path, monkeypatch):
    rec = Recorder(tmp_path / "assets")
    fg = {"win": WinRef("Data.xlsx - Excel", "EXCEL.EXE")}
    monkeypatch.setattr(rec, "_foreground_ref", lambda: fg["win"])
    monkeypatch.setattr("app.core.excel.active_cell", lambda app=None: SimpleNamespace(
        book="Data.xlsx", sheet="Data", address="A2", path="C:/x/Data.xlsx"))
    b = rec.builder

    def keys(*names, t):
        for n in names:
            rec.builder.feed(RecEvent("key_down", t, key=n))
            rec._note_loop_steps() if rec._loop_step is not None else None
        for n in reversed(names):
            rec.builder.feed(RecEvent("key_up", t + 0.05, key=n))

    keys("ctrl", "s", t=0.0)                       # sebelum F7: tidak disentuh
    opener = new_step("excel_for_each_cell")
    opener.params.update(path="C:/x/Data.xlsx", sheet="Data", start_cell="A2")
    rec._loop_begin(opener, 1.0)
    assert rec.loop_active
    keys("ctrl", "c", t=2.0)
    fg["win"] = WinRef("Portal - Google Chrome", "chrome.exe")
    keys("alt", "tab", t=3.0)
    keys("ctrl", "v", t=4.0)
    rec._loop_end({"direction": "bawah", "stop_mode": "kosong", "stop_at": "",
                   "delay_ms": 300, "status_at": "C", "book": "Data.xlsx"}, 5.0,
                  WinRef("Data.xlsx - Excel", "EXCEL.EXE"))
    assert not rec.loop_active
    types = [s.type for s in b.steps]
    assert types == ["hotkey", "excel_for_each_cell", "excel_copy_cell", "focus_window",
                     "hotkey", "end"]
    assert b.steps[1].params["status_at"] == "C" and b.steps[1].params["delay_ms"] == 300
    assert b.steps[1].delay_after_ms == 0
    assert b.steps[3].params["window_process"] == "chrome.exe"
    assert not analyze_structure(b.steps).problems
    assert rec.loop_result == {"copy": 1, "switch": 1, "steps": 3}


def test_recorder_loop_cancel_and_unfinished(tmp_path):
    rec = Recorder(tmp_path / "assets")
    rec._loop_begin(new_step("excel_for_each_cell"), 1.0)
    rec.builder.feed(RecEvent("key_down", 2.0, key="enter"))
    rec._loop_end(None, 3.0, None)                 # Batal di dialog
    assert [s.type for s in rec.builder.steps] == ["press_key"]
    rec._loop_begin(new_step("excel_for_each_cell"), 4.0)
    rec._queue.put(None)                           # stop tanpa F7 kedua
    rec.running = False
    steps = rec.stop()
    assert [s.type for s in steps] == ["press_key"]


# ------------------------------------------------------- loop sel
def test_cell_loop_down_until_blank_with_status(tmp_path):
    f = make_sheet(tmp_path / "d.xlsx", {"A1": "Resi", "B1": "Nama", "A2": "JP01", "B2": "Ani",
                                         "A3": "JP02", "B3": "Budi", "A4": "JP03",
                                         "B4": "Citra", "A6": "JP05"})
    body = [step("excel_copy_cell", cell="A2"),
            step("excel_copy_cell", cell="B2", variable="nama", to_clipboard=False),
            step("type_text", text="{{sel}}|{{nama}}|{{baris}}{{kolom}}|{{putaran}}")]
    result, typed, clip, _ = run(cell_loop(f, body, status_at="C"), tmp_path)
    assert result.ok, result.message
    assert typed == ["JP01|Ani|2A|1", "JP02|Budi|3A|2", "JP03|Citra|4A|3"]  # A5 kosong → berhenti
    assert clip == ["JP01", "JP02", "JP03"]
    assert cell_values(f, col="C")[:5] == ["Status", "Berhasil", "Berhasil", "Berhasil", None]
    # Jalan lagi: sel berstatus Berhasil dilewati.
    result, typed, _, _ = run(cell_loop(f, body, status_at="C"), tmp_path)
    assert result.ok and typed == []


def test_cell_loop_sideways_range_and_count(tmp_path):
    f = make_sheet(tmp_path / "s.xlsx", {"A2": "Kode", "B2": "K1", "C2": "K2", "E2": "K4",
                                         "B3": "x1", "C3": "x2", "E3": "x4"})
    body = [step("excel_copy_cell", cell="B2"),
            step("excel_copy_cell", cell="B3", variable="isi"),
            step("type_text", text="{{sel}}={{isi}}")]
    result, typed, clip, _ = run(cell_loop(f, body, start_cell="B2", direction="samping",
                                           stop_mode="sampai", stop_at="E", status_at="4"),
                                 tmp_path)
    assert result.ok, result.message
    assert typed == ["K1=x1", "K2=x2", "K4=x4"]          # D2 kosong dilewati, berhenti di E
    # A2 berisi judul ("Kode") → judul "Status" ditulis di A4.
    assert cell_values(f, row=4) == ["Status", "Berhasil", "Berhasil", None, "Berhasil"]
    result, typed, _, _ = run(cell_loop(f, [step("type_text", text="{{sel}}")],
                                        start_cell="B2", direction="samping",
                                        stop_mode="jumlah", stop_at="2"), tmp_path)
    assert typed == ["K1", "K2"]


def test_cell_loop_failure_continues_and_marks(tmp_path):
    f = make_sheet(tmp_path / "f.xlsx", {"A2": "ok", "A3": "rusak", "A4": "ok2"})
    body = [step("excel_copy_cell", cell="A2"),
            step("if_else", left="{{sel}}", operator="==", right="rusak"),
            step("excel_read_cell", cell="ZZZ0", variable="x"),
            step("end"),
            step("type_text", text="{{sel}}")]
    result, typed, _, _ = run(cell_loop(f, body, status_at="B", delay_ms=10), tmp_path)
    assert result.ok
    assert typed == ["ok", "ok2"]
    status = cell_values(f, col="B")
    assert status[1] == "Berhasil" and status[2].startswith("Gagal") and status[3] == "Berhasil"


def test_cell_loop_dry_run_writes_nothing(tmp_path):
    f = make_sheet(tmp_path / "dry.xlsx", {"A2": "a", "A3": "b"})
    result, typed, clip, _ = run(cell_loop(f, [step("excel_copy_cell", cell="A2"),
                                               step("type_text", text="{{sel}}")],
                                           status_at="B"), tmp_path, dry_run=True)
    assert result.ok and clip == []
    assert cell_values(f, col="B") == [None, None, None]


@pytest.mark.parametrize("params, message", [
    ({"start_cell": ""}, "sel pertama"),
    ({"stop_mode": "sampai", "stop_at": ""}, "Isi batas"),
    ({"stop_mode": "sampai", "stop_at": "1"}, "sebelum sel pertama"),
    ({"stop_mode": "jumlah", "stop_at": "x"}, "jumlah putaran"),
    ({"status_at": "A"}, "data itu sendiri"),
])
def test_cell_loop_clear_errors(tmp_path, params, message):
    f = make_sheet(tmp_path / "e.xlsx", {"A2": "a"})
    result, _, _, _ = run(cell_loop(f, [step("type_text", text="x")], **params), tmp_path)
    assert not result.ok and message in result.message


def test_copy_cell_outside_loop_uses_open_book(tmp_path):
    f = make_sheet(tmp_path / "o.xlsx", {"C5": 12.0})
    result, typed, clip, _ = run([step("excel_open", path=str(f)),
                                  step("excel_copy_cell", cell="C5"),
                                  step("type_text", text="{{sel}}")], tmp_path)
    assert result.ok and typed == ["12"] and clip == ["12"]


# ------------------------------------------------------------ dialog
def test_loop_dialog_options_and_validation(qapp):
    from app.core.excel import ActiveCell
    from app.ui.loop_dialog import LoopOptionsDialog

    cell = ActiveCell("C:/x/Data.xlsx", "Data.xlsx", "Data", 2, 1, 40, 3)
    d = LoopOptionsDialog(cell)
    assert "A2" in d.source_label.text() and d.status_edit.text() == "D"
    assert "A2, A3, A4" in d.preview.text() and d.btn_ok.isEnabled()
    opts = d.options()
    assert opts["direction"] == "bawah" and opts["stop_mode"] == "kosong"
    assert opts["status_at"] == "D" and opts["delay_ms"] == 500 and opts["book"] == "Data.xlsx"
    d.radio_side.setChecked(True)
    assert d.status_edit.text() == "41" and "A2, B2, C2" in d.preview.text()
    d.stop_combo.setCurrentIndex(d.stop_combo.findData("sampai"))
    assert not d.btn_ok.isEnabled()
    d.stop_edit.setText("f")
    assert d.btn_ok.isEnabled() and d.options()["stop_at"] == "F"
    d.status_edit.setText("2")
    d.status_edit.textEdited.emit("2")
    assert "data itu sendiri" in d.error_label.text()
    d.status_check.setChecked(False)
    assert d.btn_ok.isEnabled() and d.options()["status_at"] == ""


def test_wrap_selected_in_loop(qapp):
    from app.ui.step_list import StepListWidget

    w = StepListWidget()
    w.set_active(True)
    steps = [step("click"), hk("ctrl+c"), hk("alt+tab"), hk("ctrl+v"), step("click")]
    w.load_steps(steps)
    w.view.selectRow(1)
    w.view.selectionModel().select(
        w.model.index(3, 0), w.view.selectionModel().SelectionFlag.Select
        | w.view.selectionModel().SelectionFlag.Rows)
    w.view.selectionModel().select(
        w.model.index(2, 0), w.view.selectionModel().SelectionFlag.Select
        | w.view.selectionModel().SelectionFlag.Rows)
    assert w.selected_rows() == [1, 2, 3] and w.wrap_check() == ""
    opener = new_step("excel_for_each_cell")
    copy = new_step("excel_copy_cell")
    assert w.wrap_selected(opener, {w.model.steps[1].id: copy})
    assert [s.type for s in w.steps()] == ["click", "excel_for_each_cell", "excel_copy_cell",
                                           "hotkey", "hotkey", "end", "click"]
    w.undo_stack.undo()
    assert [s.type for s in w.steps()] == ["click", "hotkey", "hotkey", "hotkey", "click"]
    # Pilihan yang memotong blok ditolak.
    w.load_steps([step("loop"), step("click"), step("end"), step("click")])
    w.view.selectRow(0)
    assert "memotong blok" in w.wrap_check()


# ------------------------------------------------- F7 di jendela utama
def test_main_window_f7_flow(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from app.core.excel import ActiveCell
    from app.storage.settings import AppPaths, AppSettings
    from app.ui import loop_dialog
    from app.ui.main_window import MainWindow

    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    paths = AppPaths.for_base(tmp_path)
    w = MainWindow(paths, AppSettings(paths.settings_file))
    calls = []

    class FakeRecorder:
        loop_active = False

        def begin_loop(self, s):
            calls.append(("begin", s))

        def end_loop(self, options, end_window):
            calls.append(("end", options))

        def pause(self):
            calls.append(("pause",))

        def resume(self):
            calls.append(("resume",))

    try:
        cell = ActiveCell("C:/x/Data.xlsx", "Data.xlsx", "Data", 2, 1, 30, 2)
        monkeypatch.setattr("app.core.excel.active_cell", lambda app=None: cell)
        w.controller.recorder = FakeRecorder()
        w.controller.state = "merekam"
        w.mark_loop()                                   # F7 pertama
        assert calls[0][0] == "begin" and w._loop_cell is cell
        opener = calls[0][1]
        assert opener.params["start_cell"] == "A2" and opener.params["status_at"] == "C"
        assert opener.params["path"] == "C:/x/Data.xlsx"
        monkeypatch.setattr(loop_dialog.LoopOptionsDialog, "exec",
                            lambda self: loop_dialog.LoopOptionsDialog.DialogCode.Accepted)
        w.mark_loop()                                   # F7 kedua
        kinds = [c[0] for c in calls]
        assert kinds == ["begin", "pause", "end", "resume"]
        assert calls[2][1]["direction"] == "bawah" and calls[2][1]["status_at"] == "C"
        assert w._loop_cell is None and w.controller.state == "merekam"
        # Excel tidak terbuka: tidak mulai, hanya peringatan.
        monkeypatch.setattr("app.core.excel.active_cell", lambda app=None: None)
        calls.clear()
        w.mark_loop()
        assert calls == [] and w._loop_cell is None
        # File belum disimpan.
        monkeypatch.setattr("app.core.excel.active_cell", lambda app=None: ActiveCell(
            "", "Book1", "Sheet1", 1, 1, 1, 1))
        w.mark_loop()
        assert calls == [] and w._loop_cell is None
    finally:
        w.controller.recorder = None
        w.controller.state = "siap"
        w.step_list.undo_stack.setClean()
        w._props_dirty = False
        w.close()
        w.deleteLater()
        qapp.processEvents()
