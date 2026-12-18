"""Akses workbook Excel: file tertutup (openpyxl) atau Excel yang terbuka (COM).

Kedua backend punya antarmuka yang sama (``Book``):
``sheet_names``, ``get``, ``set``, ``last_row``, ``last_col``, ``save``, ``close``.
Baris dan kolom dihitung mulai 1, seperti di Excel.

Aturan keamanan data:
- Sebelum penulisan pertama, file disalin ke folder ``backups``.
- Nilai yang ditulis sebagai teks diberi format sel ``@`` supaya nomor resi
  panjang atau angka berawalan 0 tidak berubah.
- Nilai yang dibaca selalu teks: angka bulat 12.0 dibaca "12", tanggal
  dd/mm/yyyy.
"""
from __future__ import annotations

import os
import re
import shutil
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from app.storage.logger import get_logger

log = get_logger("excel")

CELL_RE = re.compile(r"^\s*\$?([A-Za-z]{1,3})\$?(\d{1,7})\s*$")
COL_RE = re.compile(r"^[A-Za-z]{1,3}$")
MAX_BACKUPS_PER_FILE = 20
EXCEL_EXT = {".xlsx", ".xlsm", ".xltx", ".xltm"}
COM_EXT = EXCEL_EXT | {".xls", ".xlsb", ".csv"}
RPC_E_CALL_REJECTED = -2147418111
RPC_E_SERVERCALL_RETRYLATER = -2147417846
COM_BUSY_TIMEOUT_S = 15.0


class ExcelError(Exception):
    """Kesalahan Excel dengan pesan untuk pengguna."""


# ------------------------------------------------------------ alamat sel
def col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def col_letter(index: int) -> str:
    out = ""
    while index > 0:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def parse_cell(ref: str) -> tuple[int, int]:
    """'B12' -> (12, 2). Melempar ExcelError jika format salah."""
    m = CELL_RE.match(str(ref))
    if not m:
        raise ExcelError(f"Alamat sel '{ref}' tidak valid. Contoh yang benar: A1, C12.")
    col, row = col_index(m.group(1)), int(m.group(2))
    if col > 16384 or row < 1 or row > 1_048_576:
        raise ExcelError(f"Alamat sel '{ref}' di luar batas Excel.")
    return row, col


# --------------------------------------------------------- konversi nilai
def to_text(value: Any) -> str:
    """Nilai sel sebagai teks yang rapi."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        if (value.hour, value.minute, value.second) == (0, 0, 0):
            return f"{value.day:02d}/{value.month:02d}/{value.year:04d}"
        return (f"{value.day:02d}/{value.month:02d}/{value.year:04d} "
                f"{value.hour:02d}:{value.minute:02d}")
    if isinstance(value, date):
        return f"{value.day:02d}/{value.month:02d}/{value.year:04d}"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.15g}"
    if isinstance(value, int):
        return str(value)
    return str(value)


_NUMBER_RE = re.compile(r"^-?(0|[1-9]\d{0,14})(\.\d+)?$")


def smart_value(text: str) -> Any:
    """Teks → angka jika aman (tanpa nol di depan, maks 15 digit), selain itu teks."""
    t = str(text)
    if _NUMBER_RE.match(t):
        return float(t) if "." in t else int(t)
    return t


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


# ------------------------------------------------------------- backup
def make_backup(path: Path, backups_dir: Path) -> Path | None:
    """Salin file ke folder backup. Menyimpan maksimal 20 cadangan per file."""
    if not path.is_file():
        return None
    backups_dir.mkdir(parents=True, exist_ok=True)
    target = backups_dir / f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S}{path.suffix}"
    n = 1
    while target.exists():
        target = backups_dir / f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S}_{n}{path.suffix}"
        n += 1
    shutil.copy2(path, target)
    old = sorted(backups_dir.glob(f"{glob_escape(path.stem)}_*{path.suffix}"),
                 key=lambda p: p.stat().st_mtime)
    for extra in old[:-MAX_BACKUPS_PER_FILE]:
        try:
            extra.unlink()
        except OSError:
            pass
    return target


def glob_escape(text: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", text)


def _canon(p: str | Path) -> str:
    # realpath juga mengubah nama pendek 8.3 (ARYA~1) menjadi nama panjang.
    try:
        return os.path.normcase(os.path.realpath(str(p)))
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(str(p)))


def same_path(a: str | Path, b: str | Path) -> bool:
    if "://" in str(a) or "://" in str(b):
        return str(a).casefold() == str(b).casefold()
    return _canon(a) == _canon(b)


# =========================================================== backend
class Book:
    """Antarmuka bersama. ``path`` = file di disk."""

    kind = ""

    def __init__(self, path: Path, backups_dir: Path | None) -> None:
        self.path = Path(path)
        self.backups_dir = backups_dir
        self.dirty = False
        self.backed_up = False
        self.active_sheet = ""

    # --- harus diisi backend
    def sheet_names(self) -> list[str]:
        raise NotImplementedError

    def _get(self, sheet: str, row: int, col: int) -> Any:
        raise NotImplementedError

    def _set(self, sheet: str, row: int, col: int, value: Any, as_text: bool) -> None:
        raise NotImplementedError

    def _last_row(self, sheet: str) -> int:
        raise NotImplementedError

    def _last_col(self, sheet: str, row: int) -> int:
        raise NotImplementedError

    def _save(self, path: Path | None) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    # --- umum
    def _names(self, refresh: bool = False) -> list[str]:
        if refresh or not getattr(self, "_names_cache", None):
            self._names_cache = self.sheet_names()
        return self._names_cache

    def sheet(self, name: str = "") -> str:
        """Nama sheet yang dipakai: ``name``, sheet aktif, atau sheet pertama."""
        names = self._names()
        if name and name not in names:
            names = self._names(refresh=True)
        if name:
            for n in names:
                if n == name:
                    return n
            for n in names:
                if n.casefold() == name.strip().casefold():
                    return n
            raise ExcelError(f"Sheet '{name}' tidak ada di {self.path.name}. "
                             f"Sheet yang ada: {', '.join(names)}.")
        if self.active_sheet and self.active_sheet in names:
            return self.active_sheet
        return names[0]

    def get(self, sheet: str, row: int, col: int) -> Any:
        return self._get(self.sheet(sheet), row, col)

    def last_row(self, sheet: str) -> int:
        return self._last_row(self.sheet(sheet))

    def last_col(self, sheet: str, row: int) -> int:
        return self._last_col(self.sheet(sheet), row)

    def get_text(self, sheet: str, row: int, col: int) -> str:
        return to_text(self.get(sheet, row, col))

    def set(self, sheet: str, row: int, col: int, value: Any, as_text: bool = True) -> None:
        sheet = self.sheet(sheet)
        if not self.backed_up and self.backups_dir is not None:
            try:
                saved = make_backup(self.path, self.backups_dir)
                if saved is not None:
                    log.info("Cadangan file dibuat: %s", saved)
            except OSError as exc:
                raise ExcelError(f"Cadangan file tidak bisa dibuat ({exc}). Penulisan "
                                 "dibatalkan supaya data aman.") from exc
            self.backed_up = True
        if as_text:
            value = "" if value is None else str(value)
        self._set(sheet, row, col, value, as_text)
        self.dirty = True

    def save(self, path: Path | None = None) -> None:
        self._save(path)
        if path is not None:
            self.path = Path(path)
        self.dirty = False

    def headers(self, sheet: str, header_row: int) -> dict[str, int]:
        """Nama kolom (dari baris header) → nomor kolom."""
        sheet = self.sheet(sheet)
        result: dict[str, int] = {}
        for c in range(1, self.last_col(sheet, header_row) + 1):
            name = " ".join(self.get_text(sheet, header_row, c).split())
            if name and name not in result:
                result[name] = c
        return result

    def row_is_blank(self, sheet: str, row: int, cols: list[int]) -> bool:
        sheet = self.sheet(sheet)
        return all(is_blank(self.get(sheet, row, c)) for c in cols)

    def last_data_row(self, sheet: str, cols: list[int], first: int) -> int:
        """Baris terakhir yang berisi data di kolom ``cols`` (minimal ``first``-1)."""
        sheet = self.sheet(sheet)
        row = self.last_row(sheet)
        while row >= first and self.row_is_blank(sheet, row, cols):
            row -= 1
        return row


# ------------------------------------------------------------ openpyxl
class OpenpyxlBook(Book):
    kind = "openpyxl"

    def __init__(self, path: Path, backups_dir: Path | None) -> None:
        super().__init__(path, backups_dir)
        import openpyxl
        if self.path.suffix.lower() not in EXCEL_EXT:
            raise ExcelError(f"Format {self.path.suffix} tidak didukung mode file tertutup. "
                             "Pakai .xlsx/.xlsm, atau buka file di Excel dan pilih mode COM.")
        keep_vba = self.path.suffix.lower() in (".xlsm", ".xltm")
        try:
            self.wb = openpyxl.load_workbook(self.path, keep_vba=keep_vba)
            # Salinan nilai hasil rumus (nilai terakhir yang disimpan Excel).
            self.values = openpyxl.load_workbook(self.path, data_only=True, keep_vba=False)
        except PermissionError as exc:
            raise ExcelError(f"File {self.path.name} sedang dikunci program lain.") from exc
        except Exception as exc:
            raise ExcelError(f"File {self.path.name} tidak bisa dibaca sebagai Excel: "
                             f"{exc}") from exc
        self.active_sheet = self.wb.active.title if self.wb.active is not None else ""
        self._written: set[tuple[str, int, int]] = set()
        self._warn_lossy()

    def _warn_lossy(self) -> None:
        found = []
        for ws in self.wb.worksheets:
            if getattr(ws, "_charts", None):
                found.append("grafik")
            if getattr(ws, "_images", None):
                found.append("gambar")
            if getattr(ws, "_pivots", None):
                found.append("pivot table")
        if found:
            log.warning("File %s berisi %s. Mode file tertutup (openpyxl) bisa "
                        "menghilangkannya saat menyimpan. Agar aman: buka file di Excel lalu "
                        "pakai mode COM. Cadangan tetap dibuat sebelum menulis.",
                        self.path.name, ", ".join(sorted(set(found))))

    def sheet_names(self) -> list[str]:
        return list(self.wb.sheetnames)

    def _get(self, sheet: str, row: int, col: int) -> Any:
        if (sheet, row, col) in self._written:
            return self.wb[sheet].cell(row=row, column=col).value
        value = self.values[sheet].cell(row=row, column=col).value
        if value is None:
            raw = self.wb[sheet].cell(row=row, column=col).value
            if isinstance(raw, str) and not raw.startswith("="):
                return raw
        return value

    def _set(self, sheet: str, row: int, col: int, value: Any, as_text: bool) -> None:
        cell = self.wb[sheet].cell(row=row, column=col)
        if as_text:
            cell.number_format = "@"
            cell.value = str(value)
        else:
            cell.value = smart_value(value) if isinstance(value, str) else value
        self._written.add((sheet, row, col))

    def _last_row(self, sheet: str) -> int:
        return max(self.wb[sheet].max_row, self.values[sheet].max_row)

    def _last_col(self, sheet: str, row: int) -> int:
        ws = self.wb[sheet]
        col = ws.max_column
        while col > 0 and is_blank(self._get(sheet, row, col)):
            col -= 1
        return col

    def _save(self, path: Path | None) -> None:
        target = Path(path) if path else self.path
        try:
            self.wb.save(target)
        except PermissionError as exc:
            raise ExcelError(f"File {target.name} tidak bisa disimpan karena sedang dibuka di "
                             "Excel atau program lain. Tutup file itu, atau buka di Excel "
                             "dan pakai mode COM.") from exc

    def close(self) -> None:
        for wb in (self.wb, self.values):
            try:
                wb.close()
            except Exception:
                pass


# ----------------------------------------------------------------- COM
def com_init() -> None:
    """Siapkan COM di thread ini (aman dipanggil berulang)."""
    import pythoncom
    try:
        pythoncom.CoInitialize()
    except pythoncom.com_error:
        pass  # thread sudah memakai mode COM lain; tetap bisa dipakai


def running_workbook(path: Path) -> Any | None:
    """Workbook Excel yang sedang membuka ``path`` (lewat Running Object Table)."""
    import pythoncom
    import win32com.client
    com_init()
    try:
        rot = pythoncom.GetRunningObjectTable()
        ctx = pythoncom.CreateBindCtx(0)
        for moniker in rot:
            try:
                name = moniker.GetDisplayName(ctx, None)
            except pythoncom.com_error:
                continue
            if name and same_path(name, path):
                obj = rot.GetObject(moniker)
                return win32com.client.Dispatch(obj.QueryInterface(pythoncom.IID_IDispatch))
    except pythoncom.com_error as exc:
        log.debug("Running Object Table tidak bisa dibaca: %s", exc)
    # Cadangan: workbook di instance Excel aktif (workbook yang dibuka lewat
    # otomasi tidak selalu terdaftar di Running Object Table).
    try:
        app = win32com.client.GetActiveObject("Excel.Application")
        books = app.Workbooks
        for i in range(1, int(books.Count) + 1):
            wb = books(i)
            if same_path(str(wb.FullName), path):
                return wb
    except pythoncom.com_error:
        pass
    return None


def _com_retry(fn: Any, *args: Any) -> Any:
    """Panggil COM; ulangi selama Excel sibuk (misalnya sel sedang diedit)."""
    import pywintypes
    deadline = time.monotonic() + COM_BUSY_TIMEOUT_S
    while True:
        try:
            return fn(*args)
        except pywintypes.com_error as exc:
            code = exc.args[0] if exc.args else 0
            if code in (RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER) \
                    and time.monotonic() < deadline:
                time.sleep(0.3)
                continue
            if code in (RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER):
                raise ExcelError("Excel sedang sibuk dan menolak perintah (mungkin ada sel "
                                 "yang sedang diedit atau dialog terbuka). Tekan Enter/Esc "
                                 "di Excel lalu jalankan lagi.") from exc
            raise ExcelError(f"Perintah ke Excel gagal: {com_message(exc)}") from exc


def com_message(exc: Any) -> str:
    try:
        details = exc.args[2]
        if details and details[2]:
            return str(details[2])
    except (IndexError, TypeError):
        pass
    return str(exc)


class ComBook(Book):
    kind = "com"

    def __init__(self, path: Path, backups_dir: Path | None, workbook: Any = None,
                 app: Any = None) -> None:
        super().__init__(path, backups_dir)
        com_init()
        self.opened_here = False
        self.started_excel = False
        self._thread = threading.get_ident()
        if workbook is None:
            workbook = running_workbook(self.path)
        if workbook is None:
            workbook, app = self._open(app)
            self.opened_here = True
        self.wb = workbook
        self.app = app or workbook.Application
        try:
            self.active_sheet = str(self.wb.ActiveSheet.Name)
        except Exception:
            self.active_sheet = ""

    def _open(self, app: Any) -> tuple[Any, Any]:
        import pywintypes
        import win32com.client
        if app is None:
            try:
                app = win32com.client.GetActiveObject("Excel.Application")
            except pywintypes.com_error:
                try:
                    app = win32com.client.DispatchEx("Excel.Application")
                except pywintypes.com_error as exc:
                    raise ExcelError("Microsoft Excel tidak terpasang atau tidak bisa "
                                     "dijalankan. Pakai mode file tertutup (openpyxl).") from exc
                self.started_excel = True
                app.Visible = True
        wb = _com_retry(app.Workbooks.Open, str(self.path))
        return wb, app

    def _ws(self, sheet: str) -> Any:
        return self.wb.Worksheets(sheet)

    def sheet_names(self) -> list[str]:
        sheets = self.wb.Worksheets
        return [str(sheets(i).Name) for i in range(1, int(sheets.Count) + 1)]

    def _get(self, sheet: str, row: int, col: int) -> Any:
        return _com_retry(lambda: self._ws(sheet).Cells(row, col).Value)

    def _set(self, sheet: str, row: int, col: int, value: Any, as_text: bool) -> None:
        def write() -> None:
            cell = self._ws(sheet).Cells(row, col)
            if as_text:
                cell.NumberFormat = "@"
                cell.Value = str(value)
            else:
                cell.Value = smart_value(value) if isinstance(value, str) else value
        _com_retry(write)

    def _last_row(self, sheet: str) -> int:
        def used() -> int:
            rng = self._ws(sheet).UsedRange
            return int(rng.Row) + int(rng.Rows.Count) - 1
        return _com_retry(used)

    def _last_col(self, sheet: str, row: int) -> int:
        def used() -> int:
            rng = self._ws(sheet).UsedRange
            return int(rng.Column) + int(rng.Columns.Count) - 1
        col = _com_retry(used)
        while col > 0 and is_blank(self._get(sheet, row, col)):
            col -= 1
        return col

    def _save(self, path: Path | None) -> None:
        if path is None or same_path(path, self.path):
            _com_retry(self.wb.Save)
            return
        fmt = {".xlsx": 51, ".xlsm": 52, ".xlsb": 50, ".xls": 56, ".csv": 6}.get(
            Path(path).suffix.lower())
        target = str(Path(path).resolve())
        app = self.app
        alerts = app.DisplayAlerts
        try:
            app.DisplayAlerts = False   # jangan tanya "timpa file?"
            if fmt is None:
                _com_retry(self.wb.SaveAs, target)
            else:
                _com_retry(self.wb.SaveAs, target, fmt)
        finally:
            app.DisplayAlerts = alerts

    def close(self) -> None:
        """Tutup hanya jika workbook dibuka oleh MacroFlow."""
        if not self.opened_here:
            return
        try:
            self.wb.Close(False)
            if self.started_excel and int(self.app.Workbooks.Count) == 0:
                self.app.Quit()
        except Exception as exc:
            log.debug("Workbook COM tidak bisa ditutup: %s", exc)


# ------------------------------------------------- sel aktif (saat merekam)
class ActiveCell:
    """Sel yang sedang dipilih di Excel yang terbuka."""

    def __init__(self, path: str, book: str, sheet: str, row: int, col: int,
                 last_row: int, last_col: int) -> None:
        self.path = path          # "" jika workbook belum pernah disimpan
        self.book = book          # nama workbook, misalnya Data.xlsx
        self.sheet = sheet
        self.row = row
        self.col = col
        self.last_row = last_row  # batas data terpakai di sheet (UsedRange)
        self.last_col = last_col

    @property
    def address(self) -> str:
        return f"{col_letter(self.col)}{self.row}"

    def __repr__(self) -> str:
        return f"ActiveCell({self.book}!{self.sheet}!{self.address})"


def active_cell(app: Any = None) -> ActiveCell | None:
    """Sel aktif di Excel yang sedang terbuka; None jika Excel tidak terbuka.

    Dipanggil dari thread mana pun (COM disiapkan di thread pemanggil).
    """
    try:
        import pywintypes
        import win32com.client
    except ImportError:
        return None
    com_init()
    try:
        if app is None:
            app = win32com.client.GetActiveObject("Excel.Application")

        def read() -> ActiveCell | None:
            cell = app.ActiveCell
            if cell is None:
                return None
            ws = cell.Worksheet
            wb = ws.Parent
            used = ws.UsedRange
            path = str(wb.Path or "")
            full = str(wb.FullName) if path else ""
            return ActiveCell(full, str(wb.Name), str(ws.Name), int(cell.Row),
                              int(cell.Column),
                              int(used.Row) + int(used.Rows.Count) - 1,
                              int(used.Column) + int(used.Columns.Count) - 1)
        # Tanpa _com_retry: jangan sampai UI/perekam menunggu lama saat Excel
        # sedang sibuk (misalnya sel sedang diedit).
        return read()
    except (pywintypes.com_error, AttributeError, TypeError) as exc:
        log.debug("Sel aktif Excel tidak bisa dibaca: %s", exc)
        return None


# ---------------------------------------------------------------- buka
def open_book(path: Path, mode: str = "auto", backups_dir: Path | None = None) -> Book:
    path = Path(path)
    if not path.is_file():
        raise ExcelError(f"File Excel tidak ditemukan: {path}")
    if mode == "openpyxl":
        return OpenpyxlBook(path, backups_dir)
    if mode == "com":
        return ComBook(path, backups_dir)
    wb = None
    try:
        wb = running_workbook(path)
    except Exception as exc:  # pywin32 tidak ada / COM error
        log.debug("Cek file terbuka di Excel gagal: %s", exc)
    if wb is not None:
        log.info("%s sedang terbuka di Excel, memakai mode COM.", path.name)
        return ComBook(path, backups_dir, workbook=wb)
    if path.suffix.lower() not in EXCEL_EXT:
        return ComBook(path, backups_dir)
    return OpenpyxlBook(path, backups_dir)


__all__ = ["Book", "OpenpyxlBook", "ComBook", "ExcelError", "open_book", "parse_cell",
           "col_index", "col_letter", "to_text", "smart_value", "make_backup", "is_blank",
           "running_workbook", "com_init", "ActiveCell", "active_cell"]
