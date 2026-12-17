"""Fase 6: Excel (openpyxl) dan loop per baris."""
from datetime import datetime

import openpyxl
import pytest

from app.actions.base import StepError
from app.core import excel as xl
from app.core.compare import compare, parse_number
from app.core.player import Player, PlayerCallbacks, RunOptions
from app.core.safety import RunToken
from app.core.schema import Macro
from app.actions.input_backend import DryRunBackend
from app.core.locator import Locator
from tests.test_phase4 import step


def make_book(path, rows, header=("No Resi", "Nama", "Jumlah")):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(list(header))
    for r in rows:
        ws.append(list(r))
    wb.create_sheet("Lain")["A1"] = "x"
    wb.save(path)
    return path


def run(steps, tmp_path, token=None, dry_run=False, on_state=None):
    token = token or RunToken()
    backend = DryRunBackend()
    macro = Macro(name="Uji", steps=steps)
    cb = PlayerCallbacks(step_state=on_state or (lambda i, s: None))
    player = Player(macro, tmp_path / "macros" / "uji", tmp_path / "logs",
                    RunOptions(countdown_s=0, dry_run=dry_run), token=token, backend=backend,
                    locator=Locator(token, {}, list_windows=lambda: [], own_pid=1),
                    callbacks=cb, screenshot=lambda *_: "")
    result = player.run()
    typed = [c[1] for c in backend.calls if c[0] == "type"]
    return result, typed, player


def read(path, sheet="Data"):
    wb = openpyxl.load_workbook(path)
    ws = wb[sheet]
    return [[c.value for c in row] for row in ws.iter_rows()]


# ---------------------------------------------------------- utilitas
def test_cell_and_value_helpers():
    assert xl.parse_cell("b12") == (12, 2) and xl.parse_cell("$AA$3") == (3, 27)
    with pytest.raises(xl.ExcelError):
        xl.parse_cell("12B")
    assert xl.col_letter(28) == "AB" and xl.col_index("AB") == 28
    assert xl.to_text(12.0) == "12" and xl.to_text(0.1 + 0.2) == "0.3"
    assert xl.to_text(datetime(2026, 1, 5)) == "05/01/2026"
    assert xl.to_text(None) == "" and xl.to_text(True) == "TRUE"
    assert xl.smart_value("0812") == "0812" and xl.smart_value("125") == 125
    assert xl.smart_value("12.5") == 12.5 and xl.smart_value("1234567890123456") \
        == "1234567890123456"


def test_compare_numbers_and_text():
    assert parse_number("1.250.000") == 1250000 and parse_number("12,5") == 12.5
    assert parse_number("Rp 15.000") == 15000 and parse_number("abc") is None
    assert compare("10", ">", "9") and not compare("10", "<", "9")
    assert compare("Berhasil ", "==", "berhasil") and compare("abc", "!=", "abd")
    assert compare("Total lunas", "mengandung", "LUNAS")
    assert compare(" ", "kosong") and compare("x", "tidak_kosong")
    with pytest.raises(ValueError):
        compare("a", "??", "b")


# ---------------------------------------------------------- sel tunggal
def test_read_write_find_append_save(tmp_path):
    f = make_book(tmp_path / "data.xlsx", [("JP001", "Ani", 3), ("JP002", "Budi", 5)])
    steps = [
        step("excel_open", path=str(f), sheet="data"),
        step("excel_read_cell", cell="B3", variable="nama"),
        step("type_text", text="{{nama}}"),
        step("excel_find_row", column="No Resi", value="jp001", variable="b"),
        step("excel_write_cell", cell="D{{b}}", value="000123456789012345678", as_text=True),
        step("excel_append_row", values="No Resi=JP003\nNama=Citra\nJumlah=7"),
        step("excel_save"),
    ]
    result, typed, _ = run(steps, tmp_path)
    assert result.ok, result.message
    assert typed == ["Budi"]
    data = read(f)
    assert data[1][3] == "000123456789012345678"
    assert data[3][:3] == ["JP003", "Citra", 7]
    backups = list((tmp_path / "backups").glob("data_*.xlsx"))
    assert len(backups) == 1 and len(read(backups[0])[1]) == 3   # isi sebelum ditulis


def test_clear_errors(tmp_path):
    f = make_book(tmp_path / "d.xlsx", [("A", "B", 1)])
    for s, msg in [
        (step("excel_read_cell", cell="A1", variable="x"), "Belum ada file Excel"),
    ]:
        result, _, _ = run([s], tmp_path)
        assert not result.ok and msg in result.message
    result, _, _ = run([step("excel_open", path=str(tmp_path / "tidak.xlsx"))], tmp_path)
    assert "tidak ditemukan" in result.message
    result, _, _ = run([step("excel_open", path=str(f), sheet="Salah")], tmp_path)
    assert "Sheet 'Salah' tidak ada" in result.message and "Data" in result.message
    result, _, _ = run([step("excel_open", path=str(f)),
                        step("excel_find_row", column="Kota", value="x")], tmp_path)
    assert "Kolom 'Kota' tidak ada" in result.message and "No Resi" in result.message
    result, _, _ = run([step("excel_open", path=str(f)),
                        step("excel_find_row", column="Nama", value="Z")], tmp_path)
    assert "tidak ditemukan" in result.message
    result, _, _ = run([step("excel_open", path=str(f)),
                        step("excel_read_cell", cell="1A", variable="x")], tmp_path)
    assert "tidak valid" in result.message


# ------------------------------------------------------- loop per baris
def loop_steps(f, body, **loop_params):
    return [step("excel_open", path=str(f)),
            step("excel_for_each_row", **loop_params),
            *body,
            step("end")]


def test_for_each_row_variables_status_and_failures(tmp_path):
    rows = [(f"JP{i:03d}", f"Orang {i}", f"B{i + 1}") for i in range(1, 6)]
    rows[2] = ("JP003", "Orang 3", "X1Y")       # alamat sel tidak valid → baris ini gagal
    f = make_book(tmp_path / "loop.xlsx", rows)
    body = [step("type_text", text="{{No Resi}}|{{No_Resi}}|{{baris}}"),
            step("excel_read_cell", cell="{{Jumlah}}", variable="nama"),
            step("type_text", text="{{nama}}")]
    result, typed, _ = run(loop_steps(f, body), tmp_path)
    assert result.ok  # loop Excel lanjut walau ada baris gagal
    assert typed[:2] == ["JP001|JP001|2", "Orang 1"]
    assert len(typed) == 5 + 4
    data = read(f)
    assert data[0][3:5] == ["Status", "Keterangan"]
    assert [r[3] for r in data[1:]] == ["Berhasil", "Berhasil", "Gagal", "Berhasil", "Berhasil"]
    assert "tidak valid" in data[3][4] and data[1][4].startswith("Selesai")


def test_for_each_row_marks_success_and_resume_skips_done_rows(tmp_path):
    f = make_book(tmp_path / "r.xlsx", [(f"JP{i}", "n", i) for i in range(1, 51)])
    token = RunToken()
    seen = []

    def on_state(i, s):
        if i == 2 and s == "mulai":
            seen.append(i)
            if len(seen) == 20:
                token.stop("uji berhenti")

    steps = loop_steps(f, [step("type_text", text="{{No Resi}}")])
    result, typed, _ = run(steps, tmp_path, token=token, on_state=on_state)
    assert result.status == "dihentikan" and len(typed) == 19
    data = read(f)
    statuses = [r[3] for r in data[1:]]
    assert statuses[:19] == ["Berhasil"] * 19 and statuses[19] == "Dihentikan"
    assert all(s is None for s in statuses[20:])

    # Jalankan lagi: baris yang sudah Berhasil dilewati, lanjut dari baris 20.
    result, typed, _ = run(steps, tmp_path)
    assert result.ok and typed[0] == "JP20" and len(typed) == 31
    assert {r[3] for r in read(f)[1:]} == {"Berhasil"}


def test_for_each_row_filter_and_range(tmp_path):
    f = make_book(tmp_path / "f.xlsx", [("A", "x", 5), ("B", "y", 15), ("C", "z", 25),
                                        (None, None, None), ("D", "w", 35)])
    steps = loop_steps(f, [step("type_text", text="{{No Resi}}")], filter_column="Jumlah",
                       filter_operator=">", filter_value="10", status_column="",
                       note_column="")
    result, typed, _ = run(steps, tmp_path)
    assert result.ok and typed == ["B", "C", "D"]
    assert len(read(f)[0]) == 3                       # tanpa kolom status
    steps = loop_steps(f, [step("type_text", text="{{No Resi}}")], start_row=3, end_row=4,
                       status_column="", note_column="")
    result, typed, _ = run(steps, tmp_path)
    assert typed == ["B", "C"]


def test_for_each_row_dry_run_writes_nothing(tmp_path):
    f = make_book(tmp_path / "d.xlsx", [("A", "x", 1), ("B", "y", 2)])
    before = f.read_bytes()
    result, typed, _ = run(loop_steps(f, [step("excel_write_cell", cell="C2", value="9")]),
                           tmp_path, dry_run=True)
    assert result.ok and f.read_bytes() == before
    assert not (tmp_path / "backups").exists()


def test_auto_save_at_end(tmp_path):
    f = make_book(tmp_path / "s.xlsx", [("A", "x", 1)])
    result, _, _ = run([step("excel_open", path=str(f)),
                        step("excel_write_cell", cell="B2", value="baru")], tmp_path)
    assert result.ok and read(f)[1][1] == "baru"


def test_openpyxl_locked_file_message(tmp_path, monkeypatch):
    f = make_book(tmp_path / "k.xlsx", [("A", "x", 1)])
    book = xl.OpenpyxlBook(f, None)

    def denied(*a, **k):
        raise PermissionError("locked")
    monkeypatch.setattr(book.wb, "save", denied)
    with pytest.raises(xl.ExcelError, match="sedang dibuka"):
        book.save()
    book.close()


def test_backup_rotation(tmp_path):
    f = tmp_path / "rot.xlsx"
    f.write_bytes(b"x")
    for _ in range(xl.MAX_BACKUPS_PER_FILE + 3):
        xl.make_backup(f, tmp_path / "b")
    assert len(list((tmp_path / "b").glob("rot_*.xlsx"))) == xl.MAX_BACKUPS_PER_FILE


def test_step_error_alias():
    from app.actions.excel import alias, parse_assignments
    assert alias("No. Resi") == "No_Resi" and alias("Kode-Pos") == "Kode_Pos"
    assert parse_assignments("A=1\n\nB = x=y") == [("A", "1"), ("B", "x=y")]
    with pytest.raises(StepError):
        parse_assignments("tanpa sama dengan")


# ------------------------------------------------------ Excel sungguhan (COM)
@pytest.mark.skipif(__import__("os").environ.get("MACROFLOW_REAL_EXCEL") != "1",
                    reason="Set MACROFLOW_REAL_EXCEL=1 untuk tes dengan Microsoft Excel")
def test_real_excel_com_loop_on_open_workbook(tmp_path):
    import win32com.client
    f = make_book(tmp_path / "com_loop.xlsx", [(f"JP{i:012d}", "n", i) for i in range(1, 51)])
    app = win32com.client.DispatchEx("Excel.Application")   # instance terpisah
    try:
        app.Visible = True
        app.UserControl = True
        cwb = app.Workbooks.Open(str(f))
        steps = loop_steps(f, [step("type_text", text="{{No Resi}}")])
        result, typed, _ = run(steps, tmp_path)
        assert result.ok, result.message
        assert len(typed) == 50 and typed[0] == "JP000000000001"
        ws = cwb.Worksheets("Data")
        assert ws.Cells(1, 4).Value == "Status" and ws.Cells(51, 4).Value == "Berhasil"
        cwb.Close(False)
    finally:
        app.UserControl = False
        app.Quit()
    assert {r[3] for r in read(f)[1:]} == {"Berhasil"}   # tersimpan ke disk
