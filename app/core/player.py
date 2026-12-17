"""Mesin playback macro.

Tidak bergantung pada Qt: UI menjalankannya di QThread dan menerima kabar lewat
``PlayerCallbacks``. Input dikirim lewat backend (``PynputBackend`` atau
``DryRunBackend``), jadi mesin ini bisa dites dengan backend palsu.

Aturan penting:
- Kecepatan (0.5x-3x) hanya membagi jeda ``delay_after_ms``, bukan timeout.
- Stop/F12 diperiksa terus lewat ``RunToken``; saat berhenti semua tombol
  yang tertahan dilepas.
- Step gagal: screenshot ke folder logs, catat log, lalu jalankan ``on_error``.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from app.actions.base import (CONDITIONS, LOOPS, LoopDriver, RunContext, StepError,
                              get_executor, load_all_actions)
from app.core.locator import Locator
from app.core.safety import RunToken, StopRequested
from app.core.report import StepRecord, report_paths, write_report
from app.core.schema import Macro, Step, analyze_structure, type_label
from app.core.variables import VariableStore
from app.storage.logger import get_logger

log = get_logger("player")

STRUCTURAL = ("else", "end")
MAX_RECORDS = 20_000          # batas catatan step di laporan (loop sangat panjang)


@dataclass
class RunOptions:
    start_index: int = 0
    single_step: bool = False
    dry_run: bool = False
    countdown_s: int = 3
    speed: float = 1.0


@dataclass
class RunResult:
    status: str                 # berhasil | dihentikan | gagal
    message: str = ""
    failed_index: int = -1
    executed: int = 0
    failed_steps: list[int] = field(default_factory=list)
    duration_s: float = 0.0
    screenshot: str = ""
    report: str = ""            # path laporan HTML (kosong jika tidak dibuat)

    @property
    def ok(self) -> bool:
        return self.status == "berhasil"


@dataclass
class PlayerCallbacks:
    countdown: Callable[[int], None] = lambda n: None
    step_state: Callable[[int, str], None] = lambda i, s: None  # mulai/berhasil/gagal/dilewati
    # Kotak pesan (judul, pesan, jenis info/peringatan/tanya) → jawaban ok/ya/tidak.
    # None = tidak ada UI; step pesan memakai jawaban bawaan.
    ask: Callable[[str, str, str], str] | None = None


class MacroFailed(Exception):
    def __init__(self, message: str, index: int, screenshot: str = "") -> None:
        super().__init__(message)
        self.index = index
        self.screenshot = screenshot


def take_failure_screenshot(logs_dir: Path, index: int) -> str:
    """Simpan screenshot seluruh desktop. Mengembalikan path, atau "" jika gagal."""
    try:
        import mss
        import mss.tools

        logs_dir.mkdir(parents=True, exist_ok=True)
        path = logs_dir / f"gagal_{datetime.now():%Y%m%d_%H%M%S}_step{index + 1}.png"
        with mss.MSS() as sct:
            shot = sct.grab(sct.monitors[0])
            mss.tools.to_png(shot.rgb, shot.size, output=str(path))
        return str(path)
    except Exception as exc:
        log.warning("Screenshot kegagalan tidak bisa diambil: %s", exc)
        return ""


class Player:
    def __init__(self, macro: Macro, macro_dir: Path, logs_dir: Path, options: RunOptions,
                 token: RunToken | None = None, backend: Any = None,
                 locator: Locator | None = None, callbacks: PlayerCallbacks | None = None,
                 screenshot: Callable[[Path, int], str] = take_failure_screenshot,
                 depth: int = 0) -> None:
        load_all_actions()
        self.depth = depth
        self.macro = macro
        self.steps: list[Step] = macro.steps
        self.logs_dir = Path(logs_dir)
        self.options = options
        self.token = token or RunToken()
        if backend is None:
            from app.actions.input_backend import DryRunBackend, PynputBackend
            backend = DryRunBackend() if options.dry_run else PynputBackend()
        self.backend = backend
        self.cb = callbacks or PlayerCallbacks()
        self.screenshot = screenshot
        self.info = analyze_structure(self.steps)
        self.ctx = RunContext(
            macro=macro, macro_dir=Path(macro_dir), token=self.token, backend=backend,
            locator=locator or Locator(self.token, macro.target_window,
                                       macro_dir=Path(macro_dir)),
            variables=VariableStore(macro.id, macro.variables), log=log,
            dry_run=options.dry_run, speed=min(3.0, max(0.5, float(options.speed))))
        self.ctx.extra["_player"] = self
        self.executed = 0
        self.failed_steps: list[int] = []
        self.records: list[StepRecord] = []
        self.records_dropped = 0
        self._contexts: list[str] = []
        self._step_started = (datetime.now(), time.monotonic())
        self.report_thread: threading.Thread | None = None

    def spawn(self, macro: Macro, macro_dir: Path) -> "Player":
        """Player untuk macro lain (step 'Jalankan macro lain'), berbagi stop dan input."""
        sub = Player(macro, macro_dir, self.logs_dir,
                     RunOptions(countdown_s=0, dry_run=self.options.dry_run,
                                speed=self.ctx.speed),
                     token=self.token, backend=self.backend, locator=self.ctx.locator,
                     callbacks=PlayerCallbacks(ask=self.cb.ask), screenshot=self.screenshot,
                     depth=self.depth + 1)
        for key in ("grab", "area_rect", "ocr", "pixel", "foreground", "winops", "launch",
                    "backups_dir"):
            if key in self.ctx.extra:
                sub.ctx.extra[key] = self.ctx.extra[key]
        parent = self.ctx.variables
        for key, value in parent.values.items():
            if key not in parent.secret_names:
                sub.ctx.variables.set(key, value)
        return sub

    # ------------------------------------------------------------ utama
    def run(self) -> RunResult:
        start = time.monotonic()
        started_at = datetime.now()
        result = RunResult(status="berhasil")
        mode = " (dry run, tanpa input sungguhan)" if self.options.dry_run else ""
        try:
            self._check_runnable()
            log.info("Menjalankan macro '%s'%s.", self.macro.name, mode)
            self._countdown()
            self._run_range()
            result.message = "Macro selesai."
            if self.failed_steps:
                result.message += f" {len(self.failed_steps)} step gagal dan dilewati."
        except StopRequested as exc:
            result.status = "dihentikan"
            result.message = str(exc) or "Dihentikan pengguna."
        except MacroFailed as exc:
            result.status = "gagal"
            result.message = str(exc)
            result.failed_index = exc.index
            result.screenshot = exc.screenshot
        finally:
            try:
                self.backend.release_all()
            except Exception:
                log.exception("Gagal melepas tombol yang tertahan")
            self._run_cleanups()
        result.executed = self.executed
        result.failed_steps = list(self.failed_steps)
        result.duration_s = time.monotonic() - start
        self._log_result(result)
        if self.depth == 0 and not self.options.single_step and self.records:
            result.report = self._write_report(started_at, result)
        return result

    def _write_report(self, started_at: datetime, result: RunResult) -> str:
        """Tulis laporan di thread latar (menutup file bisa lambat karena antivirus)."""
        try:
            paths = report_paths(self.logs_dir, self.macro.name, started_at)
        except OSError as exc:
            log.warning("Laporan run tidak bisa ditulis: %s", exc)
            return ""
        records, dropped = list(self.records), self.records_dropped

        def work() -> None:
            try:
                write_report(self.logs_dir, self.macro.name, started_at, result.status,
                             result.message, result.duration_s, records, dropped,
                             self.options.dry_run, paths=paths)
            except OSError as exc:
                log.warning("Laporan run tidak bisa ditulis: %s", exc)

        self.report_thread = threading.Thread(target=work, name="laporan-run")
        self.report_thread.start()
        log.info("Laporan run: %s", paths[0])
        return str(paths[0])

    # ------------------------------------------------------------- laporan
    def _record(self, index: int, status: str, message: str = "") -> None:
        if self.depth > 0:
            return
        if len(self.records) >= MAX_RECORDS:
            self.records_dropped += 1
            return
        started, t0 = self._step_started
        step = self.steps[index]
        name = type_label(step.type) + (f" – {step.label}" if step.label else "")
        self.records.append(StepRecord(index, name, status, started,
                                       time.monotonic() - t0 if status != "dilewati" else 0.0,
                                       message, " / ".join(self._contexts)))

    def _run_cleanups(self) -> None:
        """Penutup dari aksi (misalnya simpan dan tutup workbook Excel)."""
        cleanups = self.ctx.extra.pop("_cleanups", [])
        for fn in reversed(cleanups):
            try:
                fn()
            except Exception as exc:
                log.error("Gagal menutup sumber daya setelah macro: %s", exc)

    def _log_result(self, r: RunResult) -> None:
        dur = f"{r.duration_s:.1f} detik"
        if r.status == "berhasil":
            log.info("Selesai: %d step dijalankan dalam %s. %s", r.executed, dur, r.message)
        elif r.status == "dihentikan":
            log.warning("Macro dihentikan (%s) setelah %d step.", r.message, r.executed)
        else:
            log.error("Macro gagal di step %d: %s", r.failed_index + 1, r.message)

    def _check_runnable(self) -> None:
        if not self.steps:
            raise MacroFailed("Macro belum punya step.", -1)
        if not 0 <= self.options.start_index < len(self.steps):
            raise MacroFailed("Step awal tidak valid.", -1)
        if self.info.problems:
            row, msg = sorted(self.info.problems.items())[0]
            raise MacroFailed(f"Struktur blok bermasalah di step {row + 1}: {msg} "
                              "Perbaiki dulu sebelum dijalankan.", row)

    def _countdown(self) -> None:
        for n in range(int(self.options.countdown_s), 0, -1):
            self.cb.countdown(n)
            log.info("Mulai dalam %d…", n)
            self.token.sleep(1.0)
        self.cb.countdown(0)

    # ------------------------------------------------------- penelusuran
    def _block_end(self, index: int) -> int:
        """Index step 'end' penutup blok yang dibuka di ``index``."""
        depth = self.info.depths[index]
        for j in range(index + 1, len(self.steps)):
            if self.steps[j].type == "end" and self.info.depths[j] == depth:
                return j
        return len(self.steps) - 1

    def _block_else(self, index: int) -> int | None:
        """Index step 'else' milik blok yang dibuka di ``index``, atau None."""
        depth = self.info.depths[index]
        for j in range(index + 1, len(self.steps)):
            s = self.steps[j]
            if self.info.depths[j] == depth and s.type in ("else", "end"):
                return j if s.type == "else" else None
        return None

    def _run_range(self) -> None:
        self._run_seq(self.options.start_index, len(self.steps))

    def _run_seq(self, start: int, stop: int) -> None:
        """Jalankan step ``start`` sampai sebelum ``stop`` (satu tingkat blok)."""
        i = start
        while i < stop:
            step = self.steps[i]
            if step.type == "block":
                # Blok penanganan error hanya jalan lewat on_error.
                if self.options.single_step:
                    break
                i = self._block_end(i) + 1
                continue
            if step.type == "else":
                # Sampai di 'Selain itu' berarti cabang Jika sudah dijalankan.
                i = self._block_end(i) + 1
                continue
            if step.type in STRUCTURAL:
                i += 1
                continue
            if step.type in CONDITIONS:
                result = self._run_one(i)
                if self.options.single_step:
                    break
                if result is True:
                    i += 1
                else:
                    if not step.enabled:
                        i = self._block_end(i) + 1  # blok nonaktif: lewati semuanya
                        continue
                    other = self._block_else(i)
                    i = (other if other is not None else self._block_end(i)) + 1
                continue
            if step.type in LOOPS:
                driver = self._run_one(i)
                if self.options.single_step:
                    break
                end = self._block_end(i)
                if isinstance(driver, LoopDriver):
                    self._run_loop(i, end, driver)
                i = end + 1
                continue
            self._run_one(i)
            if self.options.single_step:
                break
            i += 1

    def _run_loop(self, index: int, end: int, driver: LoopDriver) -> None:
        """Jalankan isi blok pengulang (step index+1 .. end-1) sesuai driver."""
        iterator = iter(driver)
        while True:
            self._step_started = (datetime.now(), time.monotonic())
            try:
                label = next(iterator)
            except StopIteration:
                break
            except StepError as exc:
                # Error dari pengulang sendiri (misalnya batas putaran habis).
                self._fail_loop(index, str(exc))
            self.token.check()
            if label:
                log.info("Step %d: putaran %s", index + 1, label)
            failed_before = len(self.failed_steps)
            self._contexts.append(str(label))
            try:
                self._run_seq(index + 1, end)
            except StopRequested:
                driver.stopped()
                raise
            except MacroFailed as exc:
                if not driver.continue_on_error:
                    raise
                driver.iteration_failed(str(exc))
                continue
            finally:
                self._contexts.pop()
            if len(self.failed_steps) > failed_before:
                rows = ", ".join(str(j + 1) for j in self.failed_steps[failed_before:])
                if driver.continue_on_error:
                    driver.iteration_failed(f"Step {rows} gagal dan dilewati.")
                    continue
            driver.iteration_ok()
        driver.finished()

    def _fail_loop(self, index: int, message: str) -> None:
        shot = "" if self.options.dry_run else self.screenshot(self.logs_dir, index)
        log.error("Step %d (%s) gagal: %s", index + 1, type_label(self.steps[index].type),
                  message)
        self.cb.step_state(index, "gagal")
        self.failed_steps.append(index)
        self._record(index, "gagal", message)
        raise MacroFailed(message, index, shot)

    def _run_one(self, index: int) -> Any:
        """Jalankan satu step. Mengembalikan hasil executor (None jika dilewati)."""
        step = self.steps[index]
        self.token.check()
        self._step_started = (datetime.now(), time.monotonic())
        if not step.enabled:
            self.cb.step_state(index, "dilewati")
            log.info("Step %d (%s) nonaktif, dilewati.", index + 1, type_label(step.type))
            self._record(index, "dilewati", "Step nonaktif")
            return None
        self.cb.step_state(index, "mulai")
        ok, value = self._execute_with_policy(index)
        if not ok:
            return None
        self.executed += 1
        self._record(index, "berhasil")
        self.cb.step_state(index, "berhasil")
        delay = step.delay_after_ms / 1000.0 / self.ctx.speed
        if delay > 0 and not self.options.dry_run and not self.options.single_step:
            self.token.sleep(delay)
        return value

    def _execute_with_policy(self, index: int) -> tuple[bool, Any]:
        """(True, hasil) jika berhasil; (False, None) jika gagal tapi dilewati."""
        step = self.steps[index]
        attempts = 1 + step.retry
        if step.on_error == "retry":
            attempts = max(2, attempts)
        last_error = ""
        for attempt in range(1, attempts + 1):
            self.token.check()
            try:
                log.info("Step %d: %s", index + 1, type_label(step.type))
                value = get_executor(step.type)(self.ctx, step)
                return True, value
            except StopRequested:
                raise
            except StepError as exc:
                last_error = str(exc)
            except Exception as exc:  # error tak terduga tetap jadi kegagalan step
                log.exception("Error tak terduga di step %d", index + 1)
                last_error = f"Error tak terduga: {exc}"
            if attempt < attempts:
                log.warning("Step %d gagal (percobaan %d dari %d): %s", index + 1, attempt,
                            attempts, last_error)
                self.token.sleep(0.5)

        shot = "" if self.options.dry_run else self.screenshot(self.logs_dir, index)
        detail = f" Screenshot: {shot}" if shot else ""
        log.error("Step %d (%s) gagal: %s%s", index + 1, type_label(step.type), last_error,
                  detail)
        self.cb.step_state(index, "gagal")
        self.failed_steps.append(index)
        self._record(index, "gagal", last_error)

        if step.on_error == "skip":
            log.warning("Step %d dilewati sesuai pengaturan 'Lewati step ini'.", index + 1)
            return False, None
        if step.on_error == "jalankan_blok":
            self._run_error_block(step.on_error_block, index)
            raise MacroFailed(f"{last_error} Blok error '{step.on_error_block}' sudah "
                              "dijalankan, macro dihentikan.", index, shot)
        raise MacroFailed(last_error, index, shot)

    def _run_error_block(self, name: str, failed_index: int) -> None:
        start = self.info.block_names.get(name.strip())
        if start is None:
            log.error("Blok error '%s' tidak ditemukan.", name)
            return
        end = self._block_end(start)
        log.warning("Menjalankan blok error '%s' (step %d-%d).", name, start + 2, end)
        for j in range(start + 1, end):
            step = self.steps[j]
            if step.type in STRUCTURAL or not step.enabled:
                continue
            self.token.check()
            self.cb.step_state(j, "mulai")
            try:
                get_executor(step.type)(self.ctx, step)
                self.cb.step_state(j, "berhasil")
            except StopRequested:
                raise
            except Exception as exc:
                self.cb.step_state(j, "gagal")
                log.error("Step %d di blok error gagal: %s. Blok error dihentikan.", j + 1, exc)
                return
