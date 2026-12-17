"""Halaman Beranda: pusat uji coba MacroFlow.

Berisi status, tombol aksi cepat, indikator hotkey global, info layar/DPI
dengan posisi kursor langsung, tombol menjalankan tes otomatis, dan progres
fase pengembangan.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from app.ui.run_controller import STATE_LABELS
from app.ui.theme import ACCENT, OK_GREEN, RECORD_RED, WARN_YELLOW

PHASES: tuple[tuple[str, bool], ...] = (
    ("Kerangka aplikasi, format JSON, simpan/muat, daftar step", True),
    ("Rekam & playback mouse/keyboard, F12, DPI awareness", True),
    ("Overlay picker, locator UIA & template gambar", True),
    ("OCR dan semua step tunggu", True),
    ("Buka aplikasi & kontrol jendela", False),
    ("Excel dan loop per baris", False),
    ("Logika, penanganan error, laporan hasil", False),
    ("Unit test, build .exe, panduan pengguna", False),
)

STATE_COLORS = {"siap": OK_GREEN, "merekam": RECORD_RED, "jeda_rekam": WARN_YELLOW,
                "hitung_mundur": ACCENT, "memutar": ACCENT, "jeda_putar": WARN_YELLOW}


def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(14, 10, 14, 12)
    lay.setSpacing(6)
    label = QLabel(title)
    label.setObjectName("cardTitle")
    lay.addWidget(label)
    return frame, lay


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("hint")
    label.setWordWrap(True)
    return label


class HotkeyBadge(QLabel):
    def __init__(self, key: str, desc: str) -> None:
        super().__init__(f"{key}\n{desc}")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(96, 52)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._paint(False))
        self._paint(False)

    def _paint(self, lit: bool) -> None:
        bg, border = ("#2f5d2f", OK_GREEN) if lit else ("#2b2b2c", "#4a4a4a")
        self.setStyleSheet(f"QLabel {{ background: {bg}; border: 1px solid {border};"
                           " border-radius: 6px; font-weight: bold; padding: 4px; }")

    def flash(self) -> None:
        self._paint(True)
        self._timer.start(700)


class DashboardPage(QWidget):
    recordRequested = Signal()
    playRequested = Signal()
    pauseRequested = Signal()
    stopRequested = Signal()
    openEditorRequested = Signal()
    newMacroRequested = Signal()
    demoRequested = Signal()
    dryRunToggled = Signal(bool)

    def __init__(self, base_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir)
        self._proc: QProcess | None = None

        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(12, 12, 12, 12)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.addWidget(self._build_status(), 0, 0)
        grid.addWidget(self._build_actions(), 0, 1)
        grid.addWidget(self._build_hotkeys(), 1, 0)
        grid.addWidget(self._build_screen(), 1, 1)
        grid.addWidget(self._build_tests(), 2, 0)
        grid.addWidget(self._build_phases(), 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(3, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(150)
        self._cursor_timer.timeout.connect(self._update_cursor)
        self.set_state("siap")

    # ----------------------------------------------------------- kartu
    def _build_status(self) -> QFrame:
        frame, lay = _card("Status")
        self.state_label = QLabel()
        self.state_label.setObjectName("bigState")
        self.macro_label = QLabel()
        self.macro_label.setWordWrap(True)
        self.record_label = QLabel()
        self.result_label = QLabel("Belum ada macro yang dijalankan.")
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.state_label)
        lay.addWidget(self.macro_label)
        lay.addWidget(self.record_label)
        lay.addWidget(QLabel("Hasil terakhir:"))
        lay.addWidget(self.result_label)
        lay.addStretch(1)
        self.set_macro_summary(None, 0, 0)
        self.set_record_count(None)
        return frame

    def _build_actions(self) -> QFrame:
        frame, lay = _card("Aksi cepat")
        self.btn_record = QPushButton("●  Rekam  (F9)")
        self.btn_play = QPushButton("▶  Play")
        self.btn_pause = QPushButton("❚❚  Jeda  (F10)")
        self.btn_stop = QPushButton("■  Stop  (F12)")
        self.btn_record.setObjectName("btnRecord")
        self.btn_play.setObjectName("btnPlay")
        self.btn_stop.setObjectName("btnStop")
        row = QGridLayout()
        for i, btn in enumerate((self.btn_record, self.btn_play, self.btn_pause, self.btn_stop)):
            btn.setMinimumHeight(40)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            row.addWidget(btn, i // 2, i % 2)
        self.btn_record.clicked.connect(self.recordRequested)
        self.btn_play.clicked.connect(self.playRequested)
        self.btn_pause.clicked.connect(self.pauseRequested)
        self.btn_stop.clicked.connect(self.stopRequested)
        lay.addLayout(row)

        self.dry_run_check = QCheckBox("Dry run: jalankan tanpa klik/ketik sungguhan")
        self.dry_run_check.toggled.connect(self.dryRunToggled)
        lay.addWidget(self.dry_run_check)

        row2 = QHBoxLayout()
        self.btn_editor = QPushButton("Buka Editor")
        self.btn_new = QPushButton("Macro baru")
        self.btn_demo = QPushButton("Buat macro demo Notepad")
        self.btn_editor.clicked.connect(self.openEditorRequested)
        self.btn_new.clicked.connect(self.newMacroRequested)
        self.btn_demo.clicked.connect(self.demoRequested)
        for btn in (self.btn_editor, self.btn_new, self.btn_demo):
            row2.addWidget(btn)
        lay.addLayout(row2)
        lay.addWidget(_hint(
            "Rekam merekam ke macro yang sedang dibuka (macro baru dibuat otomatis jika belum "
            "ada). Saat rekam/play jendela ini mengecil; pakai F9 untuk berhenti merekam dan "
            "F12 untuk menghentikan playback kapan saja."))
        lay.addStretch(1)
        return frame

    def _build_hotkeys(self) -> QFrame:
        frame, lay = _card("Hotkey global")
        row = QHBoxLayout()
        self.badges = {"wait": HotkeyBadge("F8", "Tunggu loading (saat rekam)"),
                       "record": HotkeyBadge("F9", "Rekam / stop rekam"),
                       "pause": HotkeyBadge("F10", "Jeda / lanjut"),
                       "stop": HotkeyBadge("F12", "STOP DARURAT")}
        for badge in self.badges.values():
            row.addWidget(badge)
        lay.addLayout(row)
        self.hotkey_status = QLabel()
        self.hotkey_status.setWordWrap(True)
        lay.addWidget(self.hotkey_status)
        lay.addWidget(_hint("Tes: tekan F8, F9, F10, atau F12 di jendela mana pun. Kotak yang "
                            "sesuai akan menyala hijau. Saat siap, F9 langsung mulai merekam. "
                            "Saat merekam, F8 menyisipkan step tunggu sampai tombol/teks muncul."))
        lay.addStretch(1)
        self.set_hotkey_status(False, "Belum aktif.")
        return frame

    def _build_screen(self) -> QFrame:
        frame, lay = _card("Layar & DPI")
        self.dpi_label = QLabel()
        self.dpi_label.setWordWrap(True)
        self.monitor_label = QLabel()
        self.monitor_label.setWordWrap(True)
        self.monitor_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.cursor_label = QLabel()
        self.cursor_label.setObjectName("mono")
        self.under_label = QLabel()
        self.under_label.setWordWrap(True)
        refresh = QPushButton("Muat ulang info layar")
        refresh.clicked.connect(self.refresh_screen_info)
        lay.addWidget(self.dpi_label)
        lay.addWidget(self.monitor_label)
        lay.addWidget(self.cursor_label)
        lay.addWidget(self.under_label)
        lay.addWidget(refresh, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(_hint("Koordinat dalam piksel fisik. Gerakkan mouse ke monitor lain: "
                            "koordinat negatif berarti monitor di kiri/atas monitor utama."))
        lay.addStretch(1)
        self.refresh_screen_info()
        return frame

    def _build_tests(self) -> QFrame:
        frame, lay = _card("Tes otomatis (pytest)")
        row = QHBoxLayout()
        self.btn_tests = QPushButton("Jalankan semua tes")
        self.btn_tests.clicked.connect(self.run_tests)
        self.tests_label = QLabel()
        row.addWidget(self.btn_tests)
        row.addWidget(self.tests_label, 1)
        lay.addLayout(row)
        self.tests_output = QPlainTextEdit()
        self.tests_output.setObjectName("logView")
        self.tests_output.setReadOnly(True)
        self.tests_output.setMinimumHeight(130)
        lay.addWidget(self.tests_output, 1)
        tests_dir = self.base_dir / "tests"
        if getattr(sys, "frozen", False) or not tests_dir.is_dir():
            self.btn_tests.setEnabled(False)
            self.tests_label.setText("Hanya tersedia saat dijalankan dari kode sumber.")
        else:
            self.tests_label.setText("Belum dijalankan.")
        return frame

    def _build_phases(self) -> QFrame:
        frame, lay = _card("Progres fase")
        for i, (name, done) in enumerate(PHASES, start=1):
            mark, color = ("✓", OK_GREEN) if done else ("○", "#7a7a7a")
            label = QLabel(f'<span style="color:{color}; font-weight:bold">{mark}</span>'
                           f"&nbsp; Fase {i}: {name}")
            lay.addWidget(label)
        lay.addStretch(1)
        return frame

    # -------------------------------------------------------- pembaruan
    def set_state(self, state: str) -> None:
        color = STATE_COLORS.get(state, "#dddddd")
        self.state_label.setText(STATE_LABELS.get(state, state))
        self.state_label.setStyleSheet(f"color: {color};")
        ready = state == "siap"
        recording = state in ("merekam", "jeda_rekam")
        self.btn_record.setText("■  Stop rekam  (F9)" if recording else "●  Rekam  (F9)")
        self.btn_record.setEnabled(ready or recording)
        self.btn_play.setEnabled(ready)
        self.btn_pause.setEnabled(not ready)
        self.btn_pause.setText("▶  Lanjut  (F10)" if state in ("jeda_rekam", "jeda_putar")
                               else "❚❚  Jeda  (F10)")
        self.btn_stop.setEnabled(not ready)
        for btn in (self.btn_new, self.btn_demo, self.dry_run_check):
            btn.setEnabled(ready)

    def set_macro_summary(self, name: str | None, steps: int, problems: int) -> None:
        if name is None:
            self.macro_label.setText("Macro aktif: <i>belum ada</i>")
            return
        text = f"Macro aktif: <b>{name}</b> — {steps} step"
        if problems:
            text += f' <span style="color:{WARN_YELLOW}">· ⚠ {problems} masalah struktur</span>'
        self.macro_label.setText(text)

    def set_record_count(self, count: int | None) -> None:
        self.record_label.setVisible(count is not None)
        if count is not None:
            self.record_label.setText(f"Step terekam sejauh ini: <b>{count}</b>")

    def set_countdown(self, n: int) -> None:
        if n > 0:
            self.state_label.setText(f"Mulai dalam {n}…")

    def set_last_result(self, result) -> None:
        colors = {"berhasil": OK_GREEN, "dihentikan": WARN_YELLOW, "gagal": RECORD_RED}
        words = {"berhasil": "Berhasil", "dihentikan": "Dihentikan", "gagal": "Gagal"}
        color = colors.get(result.status, "#dddddd")
        text = (f'<span style="color:{color}; font-weight:bold">{words.get(result.status)}</span>'
                f" · {result.executed} step dalam {result.duration_s:.1f} detik<br>")
        if result.failed_index >= 0:
            text += f"Step {result.failed_index + 1}: "
        text += result.message.replace("<", "&lt;")
        if result.screenshot:
            text += f"<br>Screenshot: {result.screenshot}"
        self.result_label.setText(text)

    def set_hotkey_status(self, ok: bool, text: str) -> None:
        color = OK_GREEN if ok else RECORD_RED
        self.hotkey_status.setText(f'<span style="color:{color}">●</span> {text}')

    def flash_hotkey(self, action: str) -> None:
        badge = self.badges.get(action)
        if badge is not None:
            badge.flash()

    # ------------------------------------------------------- layar/DPI
    def refresh_screen_info(self) -> None:
        try:
            from app.core import dpi, winapi
            mode = dpi.current_mode()
            ok = mode == "Per-Monitor V2"
            color = OK_GREEN if ok else RECORD_RED
            self.dpi_label.setText(f'DPI awareness: <span style="color:{color}">'
                                   f"<b>{mode}</b></span>")
            lines = []
            for m in winapi.monitors():
                tag = " (utama)" if m.primary else ""
                lines.append(f"Monitor {m.index}{tag}: {m.width}×{m.height} di "
                             f"({m.left}, {m.top}), skala {round(m.scale * 100)}%")
            self.monitor_label.setText("<br>".join(lines) or "Tidak ada monitor terbaca.")
        except Exception as exc:  # misalnya bukan Windows
            self.dpi_label.setText(f"Info layar tidak tersedia: {exc}")
            self.monitor_label.setText("")

    def _update_cursor(self) -> None:
        try:
            from app.core import winapi
            x, y = winapi.cursor_pos()
            self.cursor_label.setText(f"Kursor: ({x}, {y})")
            info = winapi.window_info(winapi.window_from_point(x, y))
            if info is None:
                self.under_label.setText("Di bawah kursor: -")
                return
            title = info.title or "(tanpa judul)"
            rel = f"relatif ({x - info.left}, {y - info.top})"
            self.under_label.setText(f"Di bawah kursor: '{title[:60]}' · {info.process} · {rel}")
        except Exception:
            self._cursor_timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._cursor_timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._cursor_timer.stop()
        super().hideEvent(event)

    # ------------------------------------------------------------ tes
    def run_tests(self) -> None:
        if self._proc is not None:
            return
        self.tests_output.clear()
        self.tests_label.setText("Menjalankan tes…")
        self.btn_tests.setEnabled(False)
        proc = QProcess(self)
        proc.setWorkingDirectory(str(self.base_dir))
        env = QProcessEnvironment.systemEnvironment()
        env.insert("QT_QPA_PLATFORM", "offscreen")
        env.insert("PYTHONIOENCODING", "utf-8")
        proc.setProcessEnvironment(env)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(self._read_tests)
        proc.finished.connect(self._tests_finished)
        proc.errorOccurred.connect(self._tests_error)
        self._proc = proc
        proc.start(sys.executable, ["-m", "pytest", "-q", "-p", "no:cacheprovider",
                                    "--color=no"])

    def _read_tests(self) -> None:
        if self._proc is None:
            return
        data = bytes(self._proc.readAllStandardOutput().data()).decode("utf-8", "replace")
        self.tests_output.moveCursor(self.tests_output.textCursor().MoveOperation.End)
        self.tests_output.insertPlainText(data)
        self.tests_output.ensureCursorVisible()

    def _tests_finished(self, code: int, _status) -> None:
        self._read_tests()
        lines = [ln for ln in self.tests_output.toPlainText().splitlines() if ln.strip()]
        summary = lines[-1] if lines else ""
        if code == 0:
            self.tests_label.setText(f'<span style="color:{OK_GREEN}">✓ Lulus</span> — {summary}')
        else:
            self.tests_label.setText(f'<span style="color:{RECORD_RED}">✗ Ada yang gagal</span>'
                                     f" — {summary}")
        self._proc = None
        self.btn_tests.setEnabled(True)

    def _tests_error(self, _error) -> None:
        if self._proc is None:
            return
        self.tests_label.setText(f"Tes tidak bisa dijalankan: {self._proc.errorString()}")
        if self._proc.state() == QProcess.ProcessState.NotRunning:
            self._proc = None
            self.btn_tests.setEnabled(True)
