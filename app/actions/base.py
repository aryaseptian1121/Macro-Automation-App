"""Dasar eksekusi step: konteks jalan, error step, dan registri aksi."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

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
# mengembalikan bool: True = isi blok dijalankan.
Executor = Callable[[RunContext, Step], Any]
EXECUTORS: dict[str, Executor] = {}
CONDITIONS = frozenset({"if_text_exists"})


def action(*type_names: str) -> Callable[[Executor], Executor]:
    def deco(fn: Executor) -> Executor:
        for name in type_names:
            EXECUTORS[name] = fn
        return fn
    return deco


# Jenis step yang belum dikerjakan, beserta fasenya (untuk pesan error yang jelas).
PLANNED_PHASE: dict[str, str] = {
    **{t: "Fase 5" for t in ("open_app", "focus_window", "maximize_window", "close_window")},
    **{t: "Fase 6" for t in ("excel_open", "excel_read_cell", "excel_write_cell",
                             "excel_for_each_row", "excel_find_row", "excel_append_row",
                             "excel_save")},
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
    from app.actions import image, keyboard, mouse, ocr, wait  # noqa: F401
