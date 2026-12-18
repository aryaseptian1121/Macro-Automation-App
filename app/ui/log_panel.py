"""Panel "Log & Debugger" di bagian bawah jendela.

Semua record log disimpan di memori (maksimal ``MAX_LINES``) supaya filter
Semua / Info / Error / Warning bisa diganti kapan saja tanpa kehilangan isi,
dan bisa diekspor ke file teks.
"""
from __future__ import annotations

import html
import logging
import os
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QMessageBox,
                               QPlainTextEdit, QPushButton, QTabBar, QVBoxLayout, QWidget)

from app.storage.logger import LEVEL_LABELS, ROOT_LOGGER
from app.ui.glass import GlassFrame

LEVEL_COLORS = {
    logging.DEBUG: "#8a8a8a",
    logging.INFO: "#d9cfd1",
    logging.WARNING: "#e5b45a",
    logging.ERROR: "#ff7a88",
    logging.CRITICAL: "#ff5555",
}

# (label dasar, fungsi filter level)
FILTERS = (
    ("Semua", lambda lv: lv >= logging.INFO),
    ("Info", lambda lv: lv == logging.INFO),
    ("Error", lambda lv: lv >= logging.ERROR),
    ("Peringatan", lambda lv: lv == logging.WARNING),
)
FILTER_ALL, FILTER_INFO, FILTER_ERROR, FILTER_WARNING = range(4)


class _Bridge(QObject):
    """Meneruskan record log dari thread mana pun ke thread UI lewat signal Qt."""
    record = Signal(str, int)


class QtLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.bridge = _Bridge()
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.bridge.record.emit(self.format(record), record.levelno)
        except RuntimeError:
            # Objek Qt sudah dihapus saat aplikasi ditutup.
            pass


class LogPanel(GlassFrame):
    MAX_LINES = 5000

    def __init__(self, logs_dir: Path, parent: QWidget | None = None):
        super().__init__("panel", parent)
        self.logs_dir = Path(logs_dir)
        self.records: deque[tuple[str, int]] = deque(maxlen=self.MAX_LINES)
        self._filter = FILTER_ALL

        title = QLabel("Log & Debugger")
        title.setObjectName("panelTitle")
        self.filter_tabs = QTabBar()
        self.filter_tabs.setObjectName("segTabs")
        self.filter_tabs.setExpanding(False)
        for label, _fn in FILTERS:
            self.filter_tabs.addTab(label)
        self.filter_tabs.currentChanged.connect(self.set_filter)

        self.export_btn = QPushButton("⇪  Export Log")
        self.export_btn.clicked.connect(self.export_log)
        clear_btn = QPushButton("🗑  Bersihkan")
        clear_btn.clicked.connect(self.clear)
        open_btn = QPushButton("📂  Buka folder log")
        open_btn.clicked.connect(self.open_log_folder)

        top = QHBoxLayout()
        top.addWidget(title)
        top.addSpacing(12)
        top.addWidget(self.filter_tabs)
        top.addStretch(1)
        top.addWidget(self.export_btn)
        top.addWidget(clear_btn)
        top.addWidget(open_btn)

        self.view = QPlainTextEdit()
        self.view.setObjectName("logView")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(self.MAX_LINES)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        layout = QVBoxLayout(self)
        for btn in (self.export_btn, clear_btn, open_btn):
            btn.setObjectName("btnSmall")
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addWidget(self.view)

        self.handler = QtLogHandler()
        self.handler.setLevel(logging.DEBUG)
        self.handler.bridge.record.connect(self.append)
        logging.getLogger(ROOT_LOGGER).addHandler(self.handler)
        self._update_counts()

    def detach(self) -> None:
        """Lepas handler dari logger; panggil saat jendela ditutup."""
        logging.getLogger(ROOT_LOGGER).removeHandler(self.handler)

    # ---------------------------------------------------------------- isi
    @Slot(str, int)
    def append(self, message: str, levelno: int) -> None:
        self.records.append((message, levelno))
        if levelno >= logging.WARNING:
            self._update_counts()
        if FILTERS[self._filter][1](levelno):
            self._append_line(message, levelno)
            sb = self.view.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _append_line(self, message: str, levelno: int) -> None:
        color = LEVEL_COLORS.get(levelno, "#d9cfd1")
        label = LEVEL_LABELS.get(levelno, logging.getLevelName(levelno))
        time_part, _, rest = message.partition("  ")
        self.view.appendHtml(
            f'<span style="color:#7d7173">{html.escape(time_part)}</span> '
            f'<span style="color:{color}"><b>{label}</b> {html.escape(rest)}</span>')

    def count(self, kind: int) -> int:
        fn = FILTERS[kind][1]
        return sum(1 for _m, lv in self.records if fn(lv))

    def _update_counts(self) -> None:
        for kind in (FILTER_ERROR, FILTER_WARNING):
            n = self.count(kind)
            base = FILTERS[kind][0]
            self.filter_tabs.setTabText(kind, f"{base} ({n})" if n else base)

    def set_filter(self, kind: int) -> None:
        if kind < 0:
            return
        self._filter = kind
        if self.filter_tabs.currentIndex() != kind:
            self.filter_tabs.setCurrentIndex(kind)
        self._render()

    def visible_lines(self) -> list[str]:
        fn = FILTERS[self._filter][1]
        return [m for m, lv in self.records if fn(lv)]

    def _render(self) -> None:
        fn = FILTERS[self._filter][1]
        self.view.setUpdatesEnabled(False)
        try:
            self.view.clear()
            for message, levelno in self.records:
                if fn(levelno):
                    self._append_line(message, levelno)
        finally:
            self.view.setUpdatesEnabled(True)
        sb = self.view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear(self) -> None:
        self.records.clear()
        self.view.clear()
        self._update_counts()

    # ------------------------------------------------------------- berkas
    def export_text(self) -> str:
        """Teks log sesuai filter aktif, satu baris per record."""
        lines = []
        fn = FILTERS[self._filter][1]
        for message, levelno in self.records:
            if fn(levelno):
                label = LEVEL_LABELS.get(levelno, logging.getLevelName(levelno))
                time_part, _, rest = message.partition("  ")
                lines.append(f"{time_part}  {label:<8} {rest}")
        return "\n".join(lines) + ("\n" if lines else "")

    def export_log(self) -> None:
        default = self.logs_dir / f"log-ekspor-{datetime.now():%Y%m%d-%H%M%S}.txt"
        path, _ = QFileDialog.getSaveFileName(self, "Export log", str(default),
                                              "File teks (*.txt);;Semua file (*)")
        if not path:
            return
        try:
            Path(path).write_text(self.export_text(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Export log gagal", f"Log tidak bisa disimpan: {exc}")
            return
        logging.getLogger(ROOT_LOGGER).getChild("ui").info("Log diekspor ke %s", path)

    def open_log_folder(self) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(self.logs_dir))  # type: ignore[attr-defined]
