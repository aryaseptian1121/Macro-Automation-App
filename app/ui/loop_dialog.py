"""Dialog pengaturan "Ulangi tiap sel" (F7 kedua saat merekam / Jadikan pengulangan)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QRadioButton, QSpinBox, QVBoxLayout, QWidget)

from app.core.excel import CELL_RE, COL_RE, ActiveCell, col_index, col_letter, parse_cell
from app.core.loop_record import default_status_at
from app.core.schema import CELL_STOP_CHOICES

PREVIEW_COUNT = 3


class LoopOptionsDialog(QDialog):
    """Pilih arah, kapan berhenti, jeda, dan tempat status pengulangan.

    ``ask_source`` True: tampilkan juga isian file, sheet, dan sel pertama
    (dipakai "Jadikan pengulangan" di Editor; saat merekam semua itu sudah
    dibaca dari Excel yang terbuka).
    """

    def __init__(self, cell: ActiveCell | None, ask_source: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cell = cell
        self.ask_source = ask_source
        self._status_touched = False
        self.setWindowTitle("Pengulangan tiap sel")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(460)

        title = QLabel("🔁 Ulangi langkah ini untuk tiap sel Excel")
        title.setObjectName("panelTitle")
        self.source_label = QLabel()
        self.source_label.setWordWrap(True)
        self.source_label.setObjectName("hint")

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        # --- sumber (hanya mode Editor)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Kosong = workbook dari step 'Buka Excel'")
        self.btn_browse = QPushButton("Pilih…")
        self.btn_browse.clicked.connect(self._browse)
        self.btn_from_excel = QPushButton("Ambil dari Excel yang terbuka")
        self.btn_from_excel.clicked.connect(self._from_excel)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.btn_browse)
        self.sheet_edit = QLineEdit()
        self.sheet_edit.setPlaceholderText("Kosong = sheet aktif")
        self.start_edit = QLineEdit("A2")
        self.start_edit.setMaximumWidth(120)
        self.start_edit.textChanged.connect(self._refresh)
        if ask_source:
            form.addRow("File Excel", path_row)
            form.addRow("", self.btn_from_excel)
            form.addRow("Sheet", self.sheet_edit)
            form.addRow("Sel pertama", self.start_edit)

        # --- arah
        self.radio_down = QRadioButton("⬇  Ke bawah")
        self.radio_side = QRadioButton("➡  Ke samping")
        self.radio_down.setChecked(True)
        self.direction_group = QButtonGroup(self)
        self.direction_group.addButton(self.radio_down)
        self.direction_group.addButton(self.radio_side)
        self.radio_down.toggled.connect(self._on_direction)
        dir_row = QHBoxLayout()
        dir_row.addWidget(self.radio_down)
        dir_row.addWidget(self.radio_side)
        dir_row.addStretch(1)
        form.addRow("Arah", dir_row)

        # --- berhenti
        self.stop_combo = QComboBox()
        for value, label in CELL_STOP_CHOICES:
            self.stop_combo.addItem(label, value)
        self.stop_combo.currentIndexChanged.connect(self._refresh)
        self.stop_edit = QLineEdit()
        self.stop_edit.setMaximumWidth(120)
        self.stop_edit.textChanged.connect(self._refresh)
        stop_row = QHBoxLayout()
        stop_row.addWidget(self.stop_combo, 1)
        stop_row.addWidget(self.stop_edit)
        form.addRow("Berhenti", stop_row)

        # --- jeda
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(0, 600_000)
        self.delay_spin.setSingleStep(100)
        self.delay_spin.setSuffix(" ms")
        self.delay_spin.setValue(500)
        form.addRow("Jeda antar putaran", self.delay_spin)

        # --- status
        self.status_check = QCheckBox("Tulis Berhasil/Gagal di")
        self.status_check.setChecked(True)
        self.status_edit = QLineEdit()
        self.status_edit.setMaximumWidth(80)
        self.status_edit.textEdited.connect(self._on_status_edited)
        self.status_check.toggled.connect(self._refresh)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status_check)
        status_row.addWidget(self.status_edit)
        self.status_unit = QLabel()
        status_row.addWidget(self.status_unit)
        status_row.addStretch(1)
        form.addRow("Status", status_row)

        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.error_label = QLabel()
        self.error_label.setStyleSheet("color: #F87171;")
        self.error_label.setWordWrap(True)

        buttons = QDialogButtonBox()
        self.btn_ok = buttons.addButton("Simpan pengulangan",
                                        QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_cancel = buttons.addButton(
            "Batal" if ask_source else "Batal (simpan sebagai step biasa)",
            QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.source_label)
        layout.addLayout(form)
        layout.addWidget(self.preview)
        layout.addWidget(self.error_label)
        layout.addWidget(buttons)

        if cell is not None:
            self._fill_from(cell)
        self._set_default_status()
        self._refresh()

    # ----------------------------------------------------------- sumber
    def _fill_from(self, cell: ActiveCell) -> None:
        self.cell = cell
        self.path_edit.setText(cell.path)
        self.sheet_edit.setText(cell.sheet)
        self.start_edit.setText(cell.address)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Pilih file Excel", "",
                                              "File Excel (*.xlsx *.xlsm *.xls *.xlsb *.csv)")
        if path:
            self.path_edit.setText(str(Path(path)))

    def _from_excel(self) -> None:
        from app.core.excel import active_cell
        cell = active_cell()
        if cell is None:
            self.error_label.setText("Excel tidak terbuka atau sel aktif tidak terbaca.")
            return
        self._fill_from(cell)
        if not self._status_touched:
            self._set_default_status()
        self._refresh()

    # ------------------------------------------------------------ nilai
    @property
    def direction(self) -> str:
        return "bawah" if self.radio_down.isChecked() else "samping"

    def start(self) -> tuple[int, int] | None:
        text = self.start_edit.text().strip()
        if not CELL_RE.match(text):
            return None
        return parse_cell(text)

    def _set_default_status(self) -> None:
        if self.cell is not None:
            last_row, last_col = self.cell.last_row, self.cell.last_col
        else:
            start = self.start() or (2, 1)
            last_row, last_col = start
        self.status_edit.setText(default_status_at(self.direction, last_row, last_col))

    def _on_status_edited(self, _text: str) -> None:
        self._status_touched = True
        self._refresh()

    def _on_direction(self) -> None:
        if not self._status_touched:
            self._set_default_status()
        self._refresh()

    def validate(self) -> str:
        start = self.start()
        if start is None:
            return "Sel pertama tidak valid. Contoh: A2."
        down = self.direction == "bawah"
        mode = self.stop_combo.currentData()
        stop = self.stop_edit.text().strip()
        if mode == "sampai":
            if down and not stop.isdigit():
                return "Isi nomor baris terakhir, misalnya 50."
            if not down and not (stop.isdigit() or COL_RE.match(stop)):
                return "Isi huruf kolom terakhir, misalnya F."
            last = int(stop) if stop.isdigit() else col_index(stop)
            if last < (start[0] if down else start[1]):
                return "Batas ada sebelum sel pertama."
        elif mode == "jumlah" and (not stop.isdigit() or int(stop) < 1):
            return "Isi jumlah putaran, misalnya 10."
        if self.status_check.isChecked():
            status = self.status_edit.text().strip()
            if down and not COL_RE.match(status):
                return "Isi huruf kolom untuk status, misalnya C."
            if not down and not status.isdigit():
                return "Isi nomor baris untuk status, misalnya 3."
            line = col_index(status) if down else int(status)
            if line == (start[1] if down else start[0]):
                return "Status tidak boleh di kolom/baris data itu sendiri."
        return ""

    def _refresh(self) -> None:
        down = self.direction == "bawah"
        mode = self.stop_combo.currentData()
        self.stop_edit.setVisible(mode != "kosong")
        self.stop_edit.setPlaceholderText(
            "jumlah" if mode == "jumlah" else ("baris" if down else "kolom"))
        self.status_edit.setEnabled(self.status_check.isChecked())
        self.status_unit.setText("(huruf kolom)" if down else "(nomor baris)")
        start = self.start()
        if self.cell is not None and not self.ask_source:
            self.source_label.setText(
                f"Sel pertama: <b>{self.cell.address}</b> di {self.cell.book} › "
                f"{self.cell.sheet}")
        elif self.ask_source:
            self.source_label.setText("Pilih file Excel dan sel pertama yang mau diproses.")
        if start is not None:
            row, col = start
            cells = [f"{col_letter(col)}{row + i}" if down else f"{col_letter(col + i)}{row}"
                     for i in range(PREVIEW_COUNT)]
            stop = self.stop_edit.text().strip()
            until = {"kosong": "sampai ketemu sel kosong",
                     "sampai": f"sampai {'baris' if down else 'kolom'} {stop or '…'}",
                     "jumlah": f"sebanyak {stop or '…'} kali"}.get(mode, "")
            self.preview.setText(f"Akan diulang: {', '.join(cells)}, … {until}.")
        else:
            self.preview.setText("")
        error = self.validate()
        self.error_label.setText(error)
        self.btn_ok.setEnabled(not error)

    def options(self) -> dict[str, Any]:
        mode = self.stop_combo.currentData()
        stop = self.stop_edit.text().strip() if mode != "kosong" else ""
        if self.direction == "samping" and mode == "sampai":
            stop = stop.upper()
        result: dict[str, Any] = {
            "direction": self.direction,
            "stop_mode": mode,
            "stop_at": stop,
            "delay_ms": int(self.delay_spin.value()),
            "status_at": (self.status_edit.text().strip().upper()
                          if self.status_check.isChecked() else ""),
            "book": self.cell.book if self.cell is not None else "",
        }
        if self.ask_source:
            result["path"] = self.path_edit.text().strip()
            result["sheet"] = self.sheet_edit.text().strip()
            result["start_cell"] = self.start_edit.text().strip().upper()
        return result


__all__ = ["LoopOptionsDialog"]
