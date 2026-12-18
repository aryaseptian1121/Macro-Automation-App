"""Pengendali rekam dan playback untuk UI.

Menjembatani hook global (thread pynput), thread pemroses rekaman, dan thread
playback ke thread UI lewat signal Qt. UI tidak pernah menunggu (blocking)
pekerjaan rekam/putar.

Status: siap, merekam, jeda_rekam, hitung_mundur, memutar, jeda_putar.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtWidgets import QMessageBox

from app.core.player import Player, PlayerCallbacks, RunOptions, RunResult
from app.core.safety import GlobalHotkeys, RunToken
from app.core.schema import Macro, Step
from app.storage.logger import get_logger

log = get_logger("ui")

STATE_LABELS = {
    "siap": "Siap",
    "merekam": "● Merekam",
    "jeda_rekam": "❚❚ Rekaman dijeda",
    "hitung_mundur": "Hitung mundur",
    "memutar": "▶ Memutar macro",
    "jeda_putar": "❚❚ Playback dijeda",
}


class _PlayerWorker(QObject):
    countdown = Signal(int)
    stepState = Signal(int, str)
    finished = Signal(object)
    askRequested = Signal(str, str, str, object)   # judul, pesan, jenis, wadah jawaban

    def __init__(self, player: Player) -> None:
        super().__init__()
        self.player = player
        player.cb = PlayerCallbacks(countdown=self.countdown.emit,
                                    step_state=self.stepState.emit, ask=self.ask)

    def ask(self, title: str, message: str, kind: str) -> str:
        """Dipanggil dari thread playback: tampilkan pesan di thread UI lalu tunggu.

        Menunggu tetap memeriksa tombol Stop/F12.
        """
        holder: dict[str, Any] = {"answer": "ok", "event": threading.Event()}
        self.askRequested.emit(title, message, kind, holder)
        while not holder["event"].wait(0.1):
            try:
                self.player.token.check()
            except BaseException:
                holder["cancelled"] = True
                raise
        return str(holder["answer"])

    @Slot()
    def run(self) -> None:
        try:
            result = self.player.run()
        except Exception as exc:  # pengaman terakhir; Player sudah menangkap error step
            log.exception("Playback berhenti karena error tak terduga")
            result = RunResult(status="gagal", message=f"Error tak terduga: {exc}")
        self.finished.emit(result)


class RunController(QObject):
    stateChanged = Signal(str)
    countdown = Signal(int)
    stepState = Signal(int, str)
    runFinished = Signal(object)        # RunResult
    recordFinished = Signal(list)       # list[Step]
    recordCount = Signal(int)
    hotkeyPressed = Signal(str)         # record / pause / stop
    recordHotkey = Signal()             # F9 saat siap: UI memutuskan macro mana
    waitHotkey = Signal()               # F8 saat merekam: sisipkan step tunggu
    loopHotkey = Signal()               # F7 saat merekam: tanda awal/akhir pengulangan

    _stopFromHook = Signal()
    _pauseFromHook = Signal()
    _recordFromHook = Signal()
    _waitFromHook = Signal()
    _loopFromHook = Signal()

    def __init__(self, logs_dir: Path, hotkey_names: dict[str, str] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.logs_dir = Path(logs_dir)
        names = hotkey_names or {}
        self.state = "siap"
        self.recorder = None
        self.token: RunToken | None = None
        self._thread: QThread | None = None
        self._worker: _PlayerWorker | None = None
        self.last_result: RunResult | None = None

        self._stopFromHook.connect(self._on_stop_hotkey)
        self._pauseFromHook.connect(self.toggle_pause)
        self._recordFromHook.connect(self._on_record_hotkey)
        self._waitFromHook.connect(self._on_wait_hotkey)
        self._loopFromHook.connect(self._on_loop_hotkey)

        self.hotkeys = GlobalHotkeys(
            record_key=names.get("record", "f9"), pause_key=names.get("pause", "f10"),
            stop_key=names.get("stop", "f12"), wait_key=names.get("wait", "f8"),
            on_record=self._hook_record, on_pause=self._hook_pause, on_stop=self._hook_stop,
            on_wait=self._hook_wait, loop_key=names.get("loop", "f7"),
            on_loop=self._hook_loop)

    # ------------------------------------------------------------- hotkey
    def start_hotkeys(self) -> bool:
        ok = self.hotkeys.start()
        if ok:
            k = self.hotkeys.keys
            log.info("Hotkey global aktif: %s rekam/stop rekam, %s jeda, %s STOP DARURAT, "
                     "%s tunggu loading, %s tanda pengulangan (saat merekam).",
                     k["record"].upper(), k["pause"].upper(), k["stop"].upper(),
                     k["wait"].upper(), k["loop"].upper())
        return ok

    def shutdown(self) -> None:
        self.stop()
        self.hotkeys.stop()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)

    # Dipanggil dari thread hook: harus cepat.
    def _hook_stop(self) -> None:
        token = self.token
        if token is not None:
            token.stop("Stop darurat (F12)")  # langsung, tanpa menunggu thread UI
        self.hotkeyPressed.emit("stop")
        self._stopFromHook.emit()

    def _hook_pause(self) -> None:
        self.hotkeyPressed.emit("pause")
        self._pauseFromHook.emit()

    def _hook_wait(self) -> None:
        self.hotkeyPressed.emit("wait")
        self._waitFromHook.emit()

    def _hook_loop(self) -> None:
        self.hotkeyPressed.emit("loop")
        self._loopFromHook.emit()

    @Slot()
    def _on_loop_hotkey(self) -> None:
        if self.state == "merekam":
            self.loopHotkey.emit()

    @Slot()
    def _on_wait_hotkey(self) -> None:
        if self.state == "merekam":
            self.waitHotkey.emit()

    def _hook_record(self) -> None:
        self.hotkeyPressed.emit("record")
        self._recordFromHook.emit()

    @Slot()
    def _on_stop_hotkey(self) -> None:
        if self.state != "siap":
            log.warning("STOP DARURAT ditekan.")
        self.stop(trim_taskbar_clicks=False)

    @Slot()
    def _on_record_hotkey(self) -> None:
        if self.state in ("merekam", "jeda_rekam"):
            self.stop_recording(trim_taskbar_clicks=False)
        elif self.state == "siap":
            self.recordHotkey.emit()

    # --------------------------------------------------------------- status
    def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.stateChanged.emit(state)

    @property
    def busy(self) -> bool:
        return self.state != "siap"

    # ------------------------------------------------------------- rekam
    def start_recording(self, assets_dir: Path, record_moves: bool,
                        default_timeout_s: float) -> bool:
        if self.busy:
            return False
        from app.core.recorder import Recorder

        try:
            self.recorder = Recorder(assets_dir, ignore_keys=self.hotkeys.hotkey_names,
                                     record_moves=record_moves,
                                     default_timeout_s=default_timeout_s,
                                     on_count=self.recordCount.emit)
            self.recorder.start()
        except Exception as exc:
            log.exception("Perekaman tidak bisa dimulai")
            self.recorder = None
            raise RuntimeError(f"Perekaman tidak bisa dimulai: {exc}") from exc
        self._set_state("merekam")
        return True

    def stop_recording(self, trim_taskbar_clicks: bool = True) -> list[Step]:
        if self.recorder is None:
            return []
        recorder, self.recorder = self.recorder, None
        steps = recorder.stop(trim_taskbar_clicks=trim_taskbar_clicks)
        self._set_state("siap")
        self.recordFinished.emit(steps)
        return steps

    # ----------------------------------------------------------- playback
    def start_playback(self, macro: Macro, macro_dir: Path, options: RunOptions) -> bool:
        if self.busy:
            return False
        self.token = RunToken()
        player = Player(macro, macro_dir, self.logs_dir, options, token=self.token)
        self._worker = _PlayerWorker(player)
        self._thread = QThread()
        self._thread.setObjectName("playback")
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.countdown.connect(self._on_countdown)
        self._worker.stepState.connect(self.stepState)
        self._worker.finished.connect(self._on_play_finished)
        self._worker.askRequested.connect(self._on_ask)
        self._set_state("hitung_mundur" if options.countdown_s > 0 else "memutar")
        self._thread.start()
        return True

    @Slot(int)
    def _on_countdown(self, n: int) -> None:
        self.countdown.emit(n)
        if n == 0 and self.state == "hitung_mundur":
            self._set_state("memutar")

    @Slot(object)
    @Slot(str, str, str, object)
    def _on_ask(self, title: str, message: str, kind: str, holder: dict) -> None:
        box = QMessageBox()
        box.setWindowTitle(title or "MacroFlow")
        box.setText(message)
        box.setIcon({"peringatan": QMessageBox.Icon.Warning,
                     "tanya": QMessageBox.Icon.Question}.get(kind, QMessageBox.Icon.Information))
        if kind == "tanya":
            box.setStandardButtons(QMessageBox.StandardButton.Yes
                                   | QMessageBox.StandardButton.No)
            box.button(QMessageBox.StandardButton.Yes).setText("Ya")
            box.button(QMessageBox.StandardButton.No).setText("Tidak")
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self._ask_box = box
        try:
            box.show()
            box.raise_()
            box.activateWindow()
            clicked = box.exec()
        finally:
            self._ask_box = None
        if kind == "tanya":
            holder["answer"] = "ya" if clicked == QMessageBox.StandardButton.Yes else "tidak"
        else:
            holder["answer"] = "ok"
        holder["event"].set()

    def _close_ask_box(self) -> None:
        box = getattr(self, "_ask_box", None)
        if box is not None:
            box.reject()

    def _on_play_finished(self, result: RunResult) -> None:
        self._close_ask_box()
        self.last_result = result
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)
        self._thread = None
        self._worker = None
        self.token = None
        self._set_state("siap")
        self.runFinished.emit(result)

    def begin_recorded_loop(self, step: Step) -> None:
        if self.recorder is not None:
            self.recorder.begin_loop(step)

    def end_recorded_loop(self, options: dict | None, end_window=None) -> None:
        if self.recorder is not None:
            self.recorder.end_loop(options, end_window)

    @property
    def recording_loop_active(self) -> bool:
        return self.recorder is not None and self.recorder.loop_active

    def insert_recorded_step(self, step: Step) -> None:
        """Sisipkan step (misalnya tunggu loading) ke rekaman yang sedang berjalan."""
        if self.recorder is not None:
            self.recorder.insert_step(step)

    # -------------------------------------------------------------- umum
    @Slot()
    def toggle_pause(self) -> None:
        if self.state == "merekam" and self.recorder is not None:
            self.recorder.pause()
            log.info("Rekaman dijeda. Tekan F10 lagi untuk melanjutkan.")
            self._set_state("jeda_rekam")
        elif self.state == "jeda_rekam" and self.recorder is not None:
            self.recorder.resume()
            log.info("Rekaman dilanjutkan.")
            self._set_state("merekam")
        elif self.state in ("memutar", "hitung_mundur") and self.token is not None:
            self.token.pause()
            log.info("Playback dijeda. Tekan F10 lagi untuk melanjutkan.")
            self._set_state("jeda_putar")
        elif self.state == "jeda_putar" and self.token is not None:
            self.token.resume()
            log.info("Playback dilanjutkan.")
            self._set_state("memutar")

    @Slot()
    def stop(self, trim_taskbar_clicks: bool = True) -> None:
        if self.state in ("merekam", "jeda_rekam"):
            self.stop_recording(trim_taskbar_clicks=trim_taskbar_clicks)
        elif self.token is not None:
            self.token.stop("Dihentikan pengguna")
