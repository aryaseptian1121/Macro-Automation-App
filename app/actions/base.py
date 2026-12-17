"""Dasar eksekusi step: konteks jalan, error step, dan registri aksi."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from app.core.locator import Locator
from app.core.safety import RunToken
from app.core.schema import Macro, Step
from app.core.variables import VariableStore


class StepError(Exception):
    """Step gagal dijalankan. Pesan ditampilkan ke pengguna."""


@dataclass
class RunContext:
    macro: Macro
    macro_dir: Path
    token: RunToken
    backend: Any
    locator: Locator
    variables: VariableStore
    log: Any
    dry_run: bool = False
    speed: float = 1.0
    extra: dict[str, Any] = field(default_factory=dict)

    def render(self, text: str) -> str:
        from app.core.variables import VariableError
        try:
            return self.variables.render(text)
        except VariableError as exc:
            raise StepError(str(exc)) from exc


# Executor biasa mengembalikan None. Step kondisi pembuka blok (CONDITIONS)
# mengembalikan bool: True = isi blok dijalankan. Step pengulang (LOOPS)
# mengembalikan LoopDriver yang menentukan berapa kali isi blok dijalankan.
Executor = Callable[[RunContext, Step], Any]
EXECUTORS: dict[str, Executor] = {}
CONDITIONS = frozenset({"if_text_exists", "if_else"})
LOOPS = frozenset({"loop", "repeat_until", "excel_for_each_row"})


class LoopDriver:
    """Pengatur putaran blok pengulang.

    Player mengiterasi objek ini; setiap nilai yang dihasilkan = satu putaran
    isi blok. Setelah tiap putaran player memanggil ``iteration_ok`` atau
    ``iteration_failed``. Jika ``continue_on_error`` True, putaran yang gagal
    dicatat lalu putaran berikutnya tetap jalan (dipakai loop per baris Excel).
    """

    continue_on_error = False

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def iteration_ok(self) -> None:
        """Isi blok selesai tanpa error."""

    def iteration_failed(self, message: str) -> None:
        """Isi blok gagal (hanya dipanggil jika ``continue_on_error``)."""

    def stopped(self) -> None:
        """Pengguna menekan Stop/F12 di tengah putaran."""

    def finished(self) -> None:
        """Semua putaran selesai."""


def action(*type_names: str) -> Callable[[Executor], Executor]:
    def deco(fn: Executor) -> Executor:
        for name in type_names:
            EXECUTORS[name] = fn
        return fn
    return deco


# Jenis step yang belum dikerjakan, beserta fasenya (untuk pesan error yang jelas).
PLANNED_PHASE: dict[str, str] = {
    **{t: "Fase 7" for t in ("set_variable", "if_else", "loop", "repeat_until", "run_macro",
                             "message_box", "screenshot")},
}


def get_executor(type_name: str) -> Executor:
    fn = EXECUTORS.get(type_name)
    if fn is not None:
        return fn
    phase = PLANNED_PHASE.get(type_name)
    if phase:
        raise StepError(f"Jenis step ini belum bisa dijalankan (dikerjakan di {phase}).")
    raise StepError(f"Jenis step '{type_name}' tidak dikenal.")


def load_all_actions() -> None:
    """Impor semua modul aksi supaya terdaftar di EXECUTORS."""
    from app.actions import excel, image, keyboard, mouse, ocr, wait, window  # noqa: F401
