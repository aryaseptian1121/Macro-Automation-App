"""Merapikan satu putaran rekaman menjadi isi blok "Ulangi tiap sel" (F7).

Saat merekam, pengguna menandai awal dan akhir satu putaran dengan F7.
Langkah di antaranya dirapikan supaya bisa diulang dengan andal:

- Ctrl+C di Excel  → step ``excel_copy_cell``: isi sel dibaca langsung dari
  Excel (ikut bergeser tiap putaran) lalu ditaruh di clipboard, sehingga
  Ctrl+V yang direkam tetap menempelkan isi sel yang benar.
- Alt+Tab          → step ``focus_window`` ke jendela tujuan, berdasarkan
  nama aplikasi/judul, supaya tidak nyasar ke jendela lain.

Modul ini murni logika (tanpa hook/COM) supaya bisa dites.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.core.schema import Step, new_step

EXCEL_PROCESS = "excel.exe"
OWN_PROCESSES = ("macroflow.exe",)
LAST_STEP_DELAY_CAP_MS = 1000     # jeda sebelum F7 kedua tidak perlu diulang penuh
_TITLE_SPLIT = re.compile(r"\s[-—–]\s")


@dataclass
class WinRef:
    """Jendela tempat sebuah aksi terjadi (judul + nama proses)."""
    title: str = ""
    process: str = ""

    @property
    def known(self) -> bool:
        return bool(self.title or self.process)


@dataclass
class CellRef:
    """Sel aktif Excel saat Ctrl+C ditekan."""
    book: str
    sheet: str
    address: str
    path: str = ""


def stable_title(title: str, process: str) -> str:
    """Bagian judul jendela yang tidak berubah antar putaran.

    Excel: nama workbook ("Data.xlsx - Excel" → "Data.xlsx").
    Aplikasi lain: nama aplikasi di akhir judul ("Portal - Google Chrome"
    → "Google Chrome"), karena judul halaman/dokumen bisa berganti.
    """
    title = " ".join(str(title).split())
    parts = [p.strip() for p in _TITLE_SPLIT.split(title) if p.strip()]
    if len(parts) < 2:
        return title
    if process.casefold() == EXCEL_PROCESS:
        return parts[0]
    return parts[-1]


def is_copy(step: Step) -> bool:
    return step.type == "hotkey" and str(step.params.get("keys", "")).lower() == "ctrl+c"


def is_window_switch(step: Step) -> bool:
    if step.type != "hotkey":
        return False
    keys = set(str(step.params.get("keys", "")).lower().split("+"))
    return "alt" in keys and "tab" in keys and keys <= {"alt", "tab", "shift"}


def step_window(step: Step, windows: dict[str, WinRef]) -> WinRef:
    p = step.params
    if p.get("window_title") or p.get("window_process"):
        return WinRef(str(p.get("window_title", "")), str(p.get("window_process", "")))
    return windows.get(step.id, WinRef())


def focus_step_for(win: WinRef, delay_after_ms: int) -> Step:
    step = new_step("focus_window")
    step.params["window_title"] = stable_title(win.title, win.process)
    step.params["title_match"] = "mengandung"
    step.params["window_process"] = win.process
    step.delay_after_ms = delay_after_ms
    name = step.params["window_title"] or win.process
    step.label = f"Pindah ke jendela “{name}” (pengganti Alt+Tab)"
    return step


def copy_step_for(cell: CellRef, loop_sheet: str, variable: str,
                  delay_after_ms: int) -> Step:
    step = new_step("excel_copy_cell")
    step.params["cell"] = cell.address
    step.params["sheet"] = "" if cell.sheet == loop_sheet else cell.sheet
    step.params["follow_loop"] = True
    step.params["variable"] = variable
    step.params["to_clipboard"] = True
    step.delay_after_ms = delay_after_ms
    return step


def _same_book(cell: CellRef, loop_book: str, loop_path: str) -> bool:
    if loop_path and cell.path:
        return cell.path.casefold() == loop_path.casefold()
    return cell.book.casefold() == loop_book.casefold()


def tidy_block(steps: list[Step], windows: dict[str, WinRef], cells: dict[str, CellRef],
               end_window: WinRef, loop_book: str, loop_sheet: str,
               loop_path: str = "", variable: str = "sel") -> tuple[list[Step], dict[str, int]]:
    """Rapikan isi satu putaran. Kembalikan (step baru, hitungan perubahan)."""
    result: list[Step] = []
    stats = {"copy": 0, "switch": 0}
    copies = 0
    for i, step in enumerate(steps):
        cell = cells.get(step.id)
        if is_copy(step) and cell is not None and _same_book(cell, loop_book, loop_path):
            copies += 1
            var = variable if copies == 1 else f"{variable}{copies}"
            result.append(copy_step_for(cell, loop_sheet, var, step.delay_after_ms))
            stats["copy"] += 1
            continue
        if is_window_switch(step):
            target = WinRef()
            if i + 1 < len(steps):
                target = step_window(steps[i + 1], windows)
            if not target.known:
                target = end_window
            if target.known and target.process.casefold() not in OWN_PROCESSES:
                result.append(focus_step_for(target, step.delay_after_ms))
                stats["switch"] += 1
                continue
        result.append(step)
    if result:
        result[-1].delay_after_ms = min(result[-1].delay_after_ms, LAST_STEP_DELAY_CAP_MS)
    return result, stats


def default_status_at(direction: str, last_row: int, last_col: int) -> str:
    """Tempat status bawaan: kolom/baris kosong pertama setelah data."""
    from app.core.excel import col_letter
    if direction == "samping":
        return str(max(1, last_row) + 1)
    return col_letter(max(1, last_col) + 1)


def apply_loop_options(step: Step, options: dict[str, Any]) -> None:
    for key in ("direction", "stop_mode", "stop_at", "delay_ms", "status_at"):
        if key in options:
            step.params[key] = options[key]


__all__ = ["WinRef", "CellRef", "stable_title", "tidy_block", "is_copy", "is_window_switch",
           "default_status_at", "apply_loop_options", "focus_step_for", "copy_step_for"]
