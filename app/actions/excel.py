"""Fase 6: step Excel, loop per baris, dan loop per sel.

Workbook yang dibuka ``excel_open`` disimpan di sesi run (``ctx.extra``) dan
dipakai step Excel berikutnya. Di akhir run, workbook yang berubah disimpan
otomatis lalu ditutup (workbook yang sudah terbuka di Excel tidak ditutup).

Dry run: file dibaca seperti biasa, tetapi tidak ada yang ditulis atau disimpan.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from app.actions.base import LoopDriver, RunContext, StepError, action
from app.core.compare import compare
from app.core.excel import (COL_RE, Book, ExcelError, col_index, col_letter, is_blank,
                            open_book, parse_cell)
from app.core.ocr import normalize
from app.core.schema import Step

SESSION_KEY = "excel"
STATUS_OK = "Berhasil"
STATUS_FAIL = "Gagal"
STATUS_STOP = "Dihentikan"


# ------------------------------------------------------------- sesi
class ExcelSession:
    def __init__(self, ctx: RunContext) -> None:
        self.ctx = ctx
        self.book: Book | None = None
        self.books: list[Book] = []
        ctx.extra.setdefault("_cleanups", []).append(self.close_all)

    def open(self, path: Path, mode: str) -> Book:
        for b in self.books:
            if b.path.resolve() == path.resolve():
                self.book = b
                return b
        book = open_book(path, mode, backups_dir(self.ctx))
        self.books.append(book)
        self.book = book
        return book

    def close_all(self) -> None:
        for book in self.books:
            try:
                if book.dirty and not self.ctx.dry_run:
                    book.save()
                    self.ctx.log.info("Workbook %s disimpan otomatis di akhir macro.",
                                      book.path.name)
            except ExcelError as exc:
                self.ctx.log.error("Workbook %s tidak bisa disimpan: %s", book.path.name, exc)
            finally:
                book.close()
        self.books.clear()
        self.book = None


def backups_dir(ctx: RunContext) -> Path:
    custom = ctx.extra.get("backups_dir")
    if custom:
        return Path(custom)
    # macros/<folder> → folder data aplikasi → backups
    return Path(ctx.macro_dir).resolve().parent.parent / "backups"


def session(ctx: RunContext) -> ExcelSession:
    s = ctx.extra.get(SESSION_KEY)
    if s is None:
        s = ExcelSession(ctx)
        ctx.extra[SESSION_KEY] = s
    return s


def current_book(ctx: RunContext) -> Book:
    book = session(ctx).book
    if book is None:
        raise StepError("Belum ada file Excel yang dibuka. Tambahkan step 'Buka Excel' "
                        "sebelum step ini.")
    return book


def _guard(fn: Any, *args: Any) -> Any:
    try:
        return fn(*args)
    except ExcelError as exc:
        raise StepError(str(exc)) from exc


def resolve_file(ctx: RunContext, raw: str) -> Path:
    text = ctx.render(raw).strip().strip('"')
    if not text:
        raise StepError("Isi path file Excel.")
    path = Path(text)
    if not path.is_absolute():
        path = Path(ctx.macro_dir) / path
    return path


def sheet_param(ctx: RunContext, step: Step) -> str:
    return ctx.render(str(step.params.get("sheet", ""))).strip()


def resolve_col(book: Book, sheet: str, header_row: int, name: str) -> int:
    """Kolom dari nama header (tidak peka huruf besar/kecil) atau huruf kolom (A, B…)."""
    name = " ".join(str(name).split())
    if not name:
        raise StepError("Isi nama kolom.")
    headers = _guard(book.headers, sheet, header_row)
    for h, c in headers.items():
        if h.casefold() == name.casefold():
            return c
    if COL_RE.match(name):
        return col_index(name)
    known = ", ".join(list(headers)[:15]) or "(baris header kosong)"
    raise StepError(f"Kolom '{name}' tidak ada di baris header {header_row}. "
                    f"Kolom yang ada: {known}.")


def alias(name: str) -> str:
    """Nama variabel tanpa spasi/tanda baca: 'No. Resi' → 'No_Resi'."""
    return re.sub(r"[^0-9A-Za-z_]+", "_", name).strip("_")


def set_row_variables(ctx: RunContext, book: Book, sheet: str, row: int,
                      headers: dict[str, int]) -> None:
    for name, col in headers.items():
        value = _guard(book.get_text, sheet, row, col)
        ctx.variables.set(name, value)
        short = alias(name)
        if short and short != name and short[0].isalpha():
            ctx.variables.set(short, value)
    ctx.variables.set("baris", str(row))


# ------------------------------------------------------------- step
@action("excel_open")
def run_excel_open(ctx: RunContext, step: Step) -> None:
    path = resolve_file(ctx, str(step.params.get("path", "")))
    mode = str(step.params.get("mode", "auto"))
    book = _guard(session(ctx).open, path, mode)
    sheet = sheet_param(ctx, step)
    if sheet:
        book.active_sheet = _guard(book.sheet, sheet)
    ctx.log.info("Excel dibuka: %s (sheet '%s', mode %s)", path.name, book.sheet(""),
                 "Excel terbuka/COM" if book.kind == "com" else "file tertutup")


@action("excel_read_cell")
def run_excel_read_cell(ctx: RunContext, step: Step) -> None:
    book = current_book(ctx)
    sheet = sheet_param(ctx, step)
    ref = ctx.render(str(step.params.get("cell", "")))
    row, col = _guard(parse_cell, ref)
    name = str(step.params.get("variable", "")).strip()
    if not name:
        raise StepError("Isi nama variabel untuk menyimpan isi sel.")
    value = _guard(book.get_text, sheet, row, col)
    ctx.variables.set(name, value)
    ctx.log.info("Sel %s = “%s” → {{%s}}", ref.upper(), value[:80], name)


@action("excel_write_cell")
def run_excel_write_cell(ctx: RunContext, step: Step) -> None:
    book = current_book(ctx)
    sheet = sheet_param(ctx, step)
    ref = ctx.render(str(step.params.get("cell", "")))
    row, col = _guard(parse_cell, ref)
    value = ctx.render(str(step.params.get("value", "")))
    shown = "(rahasia)" if ctx.variables.uses_secret(str(step.params.get("value", ""))) \
        else f"“{value[:80]}”"
    if ctx.dry_run:
        ctx.log.info("(dry run) Tulis %s ke sel %s. Tidak ditulis.", shown, ref.upper())
        return
    _guard(book.set, sheet, row, col, value, bool(step.params.get("as_text", True)))
    ctx.log.info("Sel %s ditulis: %s", ref.upper(), shown)


@action("excel_find_row")
def run_excel_find_row(ctx: RunContext, step: Step) -> None:
    p = step.params
    book = current_book(ctx)
    sheet = _guard(book.sheet, sheet_param(ctx, step))
    header_row = int(p.get("header_row", 1))
    col = resolve_col(book, sheet, header_row, ctx.render(str(p.get("column", ""))))
    wanted = ctx.render(str(p.get("value", "")))
    mode = str(p.get("match_mode", "persis"))
    var = str(p.get("variable", "")).strip() or "baris"
    last = _guard(book.last_data_row, sheet, [col], header_row + 1)
    target = normalize(wanted, True)
    for row in range(header_row + 1, last + 1):
        text = _guard(book.get_text, sheet, row, col)
        if _text_match(normalize(text, True), target, mode):
            ctx.variables.set(var, str(row))
            ctx.log.info("“%s” ditemukan di baris %d → {{%s}}", wanted[:60], row, var)
            return
    raise StepError(f"“{wanted}” tidak ditemukan di kolom '{p.get('column')}' "
                    f"(baris {header_row + 1}-{last}).")


def _text_match(text: str, target: str, mode: str) -> bool:
    if mode == "mengandung":
        return target in text
    if mode == "mirip":
        from difflib import SequenceMatcher
        return SequenceMatcher(None, text, target).ratio() >= 0.8
    return text == target


def parse_assignments(text: str) -> list[tuple[str, str]]:
    result = []
    for n, line in enumerate(str(text).splitlines(), start=1):
        if not line.strip():
            continue
        if "=" not in line:
            raise StepError(f"Baris {n} isi kolom harus berformat NamaKolom=nilai.")
        name, value = line.split("=", 1)
        result.append((name.strip(), value.strip()))
    if not result:
        raise StepError("Isi minimal satu kolom (NamaKolom=nilai).")
    return result


@action("excel_append_row")
def run_excel_append_row(ctx: RunContext, step: Step) -> None:
    p = step.params
    book = current_book(ctx)
    sheet = _guard(book.sheet, sheet_param(ctx, step))
    header_row = int(p.get("header_row", 1))
    pairs = [(resolve_col(book, sheet, header_row, name), name, ctx.render(value))
             for name, value in parse_assignments(str(p.get("values", "")))]
    headers = _guard(book.headers, sheet, header_row)
    cols = sorted(set(headers.values()) | {c for c, _, _ in pairs})
    row = max(_guard(book.last_data_row, sheet, cols, header_row + 1), header_row) + 1
    if ctx.dry_run:
        ctx.log.info("(dry run) Tambah baris %d: %s. Tidak ditulis.", row,
                     ", ".join(f"{n}={v[:30]}" for _, n, v in pairs))
        return
    for col, _name, value in pairs:
        # Teks seperti nomor resi tetap teks; angka biasa jadi angka.
        _guard(book.set, sheet, row, col, value, False)
    ctx.variables.set("baris", str(row))
    ctx.log.info("Baris %d ditambahkan (%d kolom).", row, len(pairs))


@action("excel_save")
def run_excel_save(ctx: RunContext, step: Step) -> None:
    book = current_book(ctx)
    raw = str(step.params.get("save_as", "")).strip()
    target = resolve_file(ctx, raw) if raw else None
    if ctx.dry_run:
        ctx.log.info("(dry run) Simpan %s. Tidak disimpan.", (target or book.path).name)
        return
    if target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
    _guard(book.save, target)
    ctx.log.info("Workbook disimpan: %s", book.path)


# ------------------------------------------------------- loop per baris
class RowLoop(LoopDriver):
    continue_on_error = True

    def __init__(self, ctx: RunContext, step: Step) -> None:
        p = step.params
        self.ctx = ctx
        self.book = current_book(ctx)
        self.sheet = _guard(self.book.sheet, sheet_param(ctx, step))
        self.header_row = int(p.get("header_row", 1))
        self.headers = _guard(self.book.headers, self.sheet, self.header_row)
        if not self.headers:
            raise StepError(f"Baris header {self.header_row} di sheet '{self.sheet}' kosong.")
        data_cols = sorted(self.headers.values())
        first = int(p.get("start_row", 0)) or self.header_row + 1
        if first <= self.header_row:
            raise StepError("Baris mulai harus setelah baris header.")
        last = int(p.get("end_row", 0)) or _guard(self.book.last_data_row, self.sheet,
                                                  data_cols, first)
        self.rows = range(first, last + 1)
        self.data_cols = data_cols
        self.skip_success = bool(p.get("skip_success", True))
        fcol = ctx.render(str(p.get("filter_column", ""))).strip()
        self.filter_col = resolve_col(self.book, self.sheet, self.header_row, fcol) if fcol else 0
        self.filter_op = str(p.get("filter_operator", "=="))
        self.filter_value = str(p.get("filter_value", ""))
        self.status_col = self._result_col(str(p.get("status_column", "")).strip())
        self.note_col = self._result_col(str(p.get("note_column", "")).strip())
        self.row = 0
        self.counts = {"ok": 0, "fail": 0, "skip": 0}

    def _result_col(self, name: str) -> int:
        """Kolom status/keterangan; dibuat di kanan header jika belum ada."""
        if not name:
            return 0
        for h, c in self.headers.items():
            if h.casefold() == name.casefold():
                return c
        if COL_RE.match(name) and len(name) <= 2 and name.isupper():
            return col_index(name)
        col = max(self.headers.values()) + 1
        while col in self.headers.values():
            col += 1
        if self.ctx.dry_run:
            self.ctx.log.info("(dry run) Kolom '%s' belum ada; akan dibuat saat dijalankan.",
                              name)
            return 0
        _guard(self.book.set, self.sheet, self.header_row, col, name, True)
        self.headers[name] = col
        self.ctx.log.info("Kolom '%s' dibuat di header (kolom %d).", name, col)
        return col

    def __iter__(self) -> Iterator[str]:
        total = len(self.rows)
        self.ctx.log.info("Loop Excel: sheet '%s', baris %d-%d (%d baris).", self.sheet,
                          self.rows.start, self.rows.stop - 1, total)
        for row in self.rows:
            self.ctx.token.check()
            if _guard(self.book.row_is_blank, self.sheet, row, self.data_cols):
                continue
            if self.skip_success and self.status_col:
                status = _guard(self.book.get_text, self.sheet, row, self.status_col)
                if status.strip().casefold() == STATUS_OK.casefold():
                    self.counts["skip"] += 1
                    continue
            if self.filter_col:
                value = _guard(self.book.get_text, self.sheet, row, self.filter_col)
                try:
                    ok = compare(value, self.filter_op, self.ctx.render(self.filter_value))
                except ValueError as exc:
                    raise StepError(str(exc)) from exc
                if not ok:
                    continue
            self.row = row
            set_row_variables(self.ctx, self.book, self.sheet, row, self.headers)
            yield f"baris {row}"
        self.row = 0

    def _mark(self, status: str, note: str) -> None:
        if not self.row or self.ctx.dry_run:
            return
        if self.status_col:
            _guard(self.book.set, self.sheet, self.row, self.status_col, status, True)
        if self.note_col:
            _guard(self.book.set, self.sheet, self.row, self.note_col, note[:500], True)
        if self.status_col or self.note_col:
            # Simpan tiap baris supaya progres aman jika komputer mati/macro dihentikan.
            _guard(self.book.save)

    def iteration_ok(self) -> None:
        self.counts["ok"] += 1
        self._mark(STATUS_OK, f"Selesai {datetime.now():%d/%m/%Y %H:%M}")

    def iteration_failed(self, message: str) -> None:
        self.counts["fail"] += 1
        self.ctx.log.error("Baris %d gagal: %s Lanjut ke baris berikutnya.", self.row, message)
        self._mark(STATUS_FAIL, message)

    def stopped(self) -> None:
        try:
            self._mark(STATUS_STOP, f"Dihentikan {datetime.now():%d/%m/%Y %H:%M}")
        except StepError as exc:
            self.ctx.log.error("Status baris %d tidak bisa ditulis: %s", self.row, exc)

    def finished(self) -> None:
        c = self.counts
        msg = f"Loop Excel selesai: {c['ok']} berhasil, {c['fail']} gagal"
        if c["skip"]:
            msg += f", {c['skip']} dilewati karena sudah Berhasil"
        self.ctx.log.info("%s.", msg)
        if c["fail"]:
            self.ctx.extra.setdefault("excel_failed_rows", 0)
            self.ctx.extra["excel_failed_rows"] += c["fail"]


@action("excel_for_each_row")
def run_excel_for_each_row(ctx: RunContext, step: Step) -> RowLoop:
    return RowLoop(ctx, step)


# --------------------------------------------------------- loop per sel
SHIFT_KEY = "excel_cell_shift"     # geseran (baris, kolom) putaran sekarang


def _set_clipboard(text: str) -> None:
    import pyperclip
    pyperclip.copy(text)


def _line_number(text: str, what: str) -> int:
    """Nomor baris ('12') atau kolom ('C' / '3') dari teks pengguna."""
    text = str(text).strip()
    if text.isdigit() and int(text) > 0:
        return int(text)
    if COL_RE.match(text):
        return col_index(text)
    raise StepError(f"{what} “{text}” tidak valid. Isi nomor baris atau huruf kolom.")


class CellLoop(LoopDriver):
    """Ulangi isi blok untuk tiap sel, mulai ``start_cell`` ke bawah/ke samping."""

    continue_on_error = True

    def __init__(self, ctx: RunContext, step: Step) -> None:
        p = step.params
        self.ctx = ctx
        raw = str(p.get("path", "")).strip()
        if raw:
            self.book = _guard(session(ctx).open, resolve_file(ctx, raw), "auto")
        else:
            self.book = current_book(ctx)
        self.sheet = _guard(self.book.sheet, sheet_param(ctx, step))
        self.book.active_sheet = self.sheet
        start = ctx.render(str(p.get("start_cell", ""))).strip()
        if not start:
            raise StepError("Isi sel pertama, misalnya A2.")
        self.row0, self.col0 = _guard(parse_cell, start)
        self.down = str(p.get("direction", "bawah")) != "samping"
        self.mode = str(p.get("stop_mode", "kosong"))
        stop_at = ctx.render(str(p.get("stop_at", ""))).strip()
        self.last_pos = 0
        self.count_limit = 0
        if self.mode == "sampai":
            if not stop_at:
                raise StepError("Isi batas: nomor baris terakhir (ke bawah) atau huruf "
                                "kolom terakhir (ke samping).")
            self.last_pos = _line_number(stop_at, "Batas")
            first = self.row0 if self.down else self.col0
            if self.last_pos < first:
                raise StepError(f"Batas “{stop_at}” ada sebelum sel pertama {start.upper()}.")
        elif self.mode == "jumlah":
            if not stop_at.isdigit() or int(stop_at) < 1:
                raise StepError("Isi jumlah putaran (angka 1 atau lebih) di kolom Batas.")
            self.count_limit = int(stop_at)
        self.max_rounds = max(1, int(p.get("max_rounds", 10_000) or 10_000))
        self.delay_s = max(0, int(p.get("delay_ms", 0) or 0)) / 1000.0
        self.variable = str(p.get("variable", "")).strip() or "sel"
        self.skip_success = bool(p.get("skip_success", True))
        status = ctx.render(str(p.get("status_at", ""))).strip()
        self.status_line = 0
        if status:
            self.status_line = _line_number(status, "Tempat status")
            if self.status_line == (self.col0 if self.down else self.row0):
                raise StepError("Status tidak boleh ditulis di kolom/baris data itu sendiri. "
                                "Pilih kolom/baris lain untuk status.")
        self.cur: tuple[int, int] | None = None
        self._header_done = False
        self.counts = {"ok": 0, "fail": 0, "skip": 0}

    # -------------------------------------------------------- posisi
    def _cell(self, pos: int) -> tuple[int, int]:
        return (pos, self.col0) if self.down else (self.row0, pos)

    def _status_cell(self, row: int, col: int) -> tuple[int, int]:
        return (row, self.status_line) if self.down else (self.status_line, col)

    def _text(self, row: int, col: int) -> str:
        return _guard(self.book.get_text, self.sheet, row, col)

    def __iter__(self) -> Iterator[str]:
        ctx = self.ctx
        start = f"{col_letter(self.col0)}{self.row0}"
        ctx.log.info("Loop sel: sheet '%s', mulai %s %s.", self.sheet, start,
                     "ke bawah" if self.down else "ke samping")
        prev_shift = ctx.extra.get(SHIFT_KEY)
        pos = self.row0 if self.down else self.col0
        rounds = 0
        try:
            while True:
                ctx.token.check()
                if self.last_pos and pos > self.last_pos:
                    break
                if self.count_limit and rounds >= self.count_limit:
                    break
                if pos > (1_048_576 if self.down else 16_384):
                    break
                row, col = self._cell(pos)
                value = self._text(row, col)
                if is_blank(value) or not value.strip():
                    if self.mode == "kosong":
                        break
                    pos += 1
                    continue
                if self.skip_success and self.status_line:
                    status = self._text(*self._status_cell(row, col))
                    if status.strip().casefold() == STATUS_OK.casefold():
                        self.counts["skip"] += 1
                        pos += 1
                        continue
                if rounds >= self.max_rounds:
                    ctx.log.warning("Batas putaran pengaman (%d) tercapai; loop sel berhenti "
                                    "di %s%d.", self.max_rounds, col_letter(col), row)
                    break
                if rounds and self.delay_s:
                    ctx.token.sleep(self.delay_s / max(0.1, float(ctx.speed or 1.0)))
                rounds += 1
                self.cur = (row, col)
                ctx.extra[SHIFT_KEY] = (row - self.row0, col - self.col0)
                ctx.variables.set(self.variable, value)
                ctx.variables.set("baris", str(row))
                ctx.variables.set("kolom", col_letter(col))
                ctx.variables.set("putaran", str(rounds))
                yield f"sel {col_letter(col)}{row}"
                pos += 1
        finally:
            self.cur = None
            if prev_shift is None:
                ctx.extra.pop(SHIFT_KEY, None)
            else:
                ctx.extra[SHIFT_KEY] = prev_shift

    # -------------------------------------------------------- status
    def _write_header(self) -> None:
        """Tulis judul 'Status' jika data punya baris/kolom judul dan tempatnya kosong."""
        self._header_done = True
        if self.down and self.row0 > 1:
            data_head, status_head = (self.row0 - 1, self.col0), (self.row0 - 1, self.status_line)
        elif not self.down and self.col0 > 1:
            data_head, status_head = (self.row0, self.col0 - 1), (self.status_line, self.col0 - 1)
        else:
            return
        if self._text(*data_head).strip() and not self._text(*status_head).strip():
            _guard(self.book.set, self.sheet, status_head[0], status_head[1], "Status", True)

    def _mark(self, status: str) -> None:
        if self.cur is None or not self.status_line or self.ctx.dry_run:
            return
        if not self._header_done:
            self._write_header()
        row, col = self._status_cell(*self.cur)
        _guard(self.book.set, self.sheet, row, col, status[:500], True)
        # Simpan tiap putaran supaya progres aman jika macro dihentikan.
        _guard(self.book.save)

    def iteration_ok(self) -> None:
        self.counts["ok"] += 1
        self._mark(STATUS_OK)

    def iteration_failed(self, message: str) -> None:
        self.counts["fail"] += 1
        where = f"{col_letter(self.cur[1])}{self.cur[0]}" if self.cur else "?"
        self.ctx.log.error("Sel %s gagal: %s Lanjut ke sel berikutnya.", where, message)
        self._mark(f"{STATUS_FAIL}: {message}")

    def stopped(self) -> None:
        try:
            self._mark(f"{STATUS_STOP} {datetime.now():%d/%m/%Y %H:%M}")
        except StepError as exc:
            self.ctx.log.error("Status sel tidak bisa ditulis: %s", exc)

    def finished(self) -> None:
        c = self.counts
        msg = f"Loop sel selesai: {c['ok']} berhasil, {c['fail']} gagal"
        if c["skip"]:
            msg += f", {c['skip']} dilewati karena sudah Berhasil"
        self.ctx.log.info("%s.", msg)
        if c["fail"]:
            self.ctx.extra.setdefault("excel_failed_rows", 0)
            self.ctx.extra["excel_failed_rows"] += c["fail"]


@action("excel_for_each_cell")
def run_excel_for_each_cell(ctx: RunContext, step: Step) -> CellLoop:
    return CellLoop(ctx, step)


@action("excel_copy_cell")
def run_excel_copy_cell(ctx: RunContext, step: Step) -> None:
    p = step.params
    book = current_book(ctx)
    sheet = sheet_param(ctx, step)
    ref = ctx.render(str(p.get("cell", ""))).strip()
    row, col = _guard(parse_cell, ref)
    if p.get("follow_loop", True):
        dr, dc = ctx.extra.get(SHIFT_KEY) or (0, 0)
        row, col = row + dr, col + dc
    if row < 1 or col < 1:
        raise StepError(f"Sel hasil geseran di luar lembar kerja (baris {row}, kolom {col}).")
    value = _guard(book.get_text, sheet, row, col)
    name = str(p.get("variable", "")).strip() or "sel"
    ctx.variables.set(name, value)
    where = f"{col_letter(col)}{row}"
    if not p.get("to_clipboard", True):
        ctx.log.info("Sel %s = “%s” → {{%s}}", where, value[:80], name)
        return
    if ctx.dry_run:
        ctx.log.info("(dry run) Sel %s = “%s” → {{%s}}. Clipboard tidak diubah.", where,
                     value[:80], name)
        return
    setter = ctx.extra.get("set_clipboard") or _set_clipboard
    last_exc: Exception | None = None
    for _ in range(5):   # clipboard kadang sedang dikunci aplikasi lain
        try:
            setter(value)
            break
        except Exception as exc:
            last_exc = exc
            ctx.token.sleep(0.1)
    else:
        raise StepError(f"Clipboard tidak bisa diisi: {last_exc}")
    ctx.log.info("Sel %s disalin: “%s” → {{%s}} + clipboard", where, value[:80], name)


__all__ = ["RowLoop", "CellLoop", "ExcelSession", "session", "resolve_col", "alias", "parse_assignments"]
