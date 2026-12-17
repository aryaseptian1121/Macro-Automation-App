"""Panel properti macro: deskripsi, jendela target, pengaturan, dan variabel."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout,
                               QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from app.core import variables as secrets
from app.core.schema import CATEGORY_CHOICES, VARIABLE_NAME_RE, Macro
from app.storage.logger import get_logger
from app.ui.step_editor import _float_spin, _int_spin

log = get_logger("ui")

SECRET_MASK = "•••••• (tersimpan aman)"
SECRET_EMPTY = "(belum diisi)"


class MacroPropertiesWidget(QWidget):
    changed = Signal()

    COL_NAME, COL_VALUE, COL_SECRET = range(3)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.macro: Macro | None = None
        self._loading = False

        self.name_label = QLabel("-")
        self.name_label.setObjectName("panelTitle")
        self.description = QPlainTextEdit()
        self.description.setMaximumHeight(80)
        self.description.setPlaceholderText("Untuk apa macro ini dipakai")
        self.description.textChanged.connect(self._on_description)

        self.target_title = QLineEdit()
        self.target_title.setPlaceholderText("Contoh: Notepad")
        self.target_title.textChanged.connect(lambda v: self._set_target("title", v))
        self.target_process = QLineEdit()
        self.target_process.setPlaceholderText("Contoh: notepad.exe")
        self.target_process.textChanged.connect(lambda v: self._set_target("process", v))

        self.speed = _float_spin(0.5, 3.0, 1.0)
        self.speed.setSingleStep(0.1)
        self.speed.setSuffix(" x")
        self.speed.valueChanged.connect(lambda v: self._set_setting("speed", round(float(v), 2)))
        self.countdown = _int_spin(0, 10, 3)
        self.countdown.setSuffix(" detik")
        self.countdown.valueChanged.connect(lambda v: self._set_setting("countdown_s", int(v)))
        self.default_timeout = _float_spin(0.0, 3600.0, 10.0)
        self.default_timeout.setSingleStep(1.0)
        self.default_timeout.setSuffix(" detik")
        self.default_timeout.valueChanged.connect(
            lambda v: self._set_setting("default_timeout_s", float(v)))
        self.minimize = QCheckBox("Kecilkan jendela MacroFlow saat rekam dan play")
        self.minimize.toggled.connect(lambda v: self._set_setting("minimize_on_run", bool(v)))
        self.record_move = QCheckBox("Rekam gerakan mouse penuh")
        self.record_move.toggled.connect(lambda v: self._set_setting("record_mouse_move", bool(v)))

        self.category = QComboBox()
        for value, text in CATEGORY_CHOICES:
            self.category.addItem(text, value)
        self.category.currentIndexChanged.connect(self._on_category)

        info_box = QGroupBox("Macro")
        info_form = QFormLayout(info_box)
        info_form.addRow("Nama", self.name_label)
        rename_hint = QLabel("Ganti nama lewat tombol di daftar macro.")
        rename_hint.setObjectName("hint")
        info_form.addRow("", rename_hint)
        info_form.addRow("Kategori", self.category)
        info_form.addRow("Deskripsi", self.description)

        target_box = QGroupBox("Jendela target utama")
        target_form = QFormLayout(target_box)
        target_form.addRow("Judul mengandung", self.target_title)
        target_form.addRow("Proses", self.target_process)

        settings_box = QGroupBox("Pengaturan")
        settings_form = QFormLayout(settings_box)
        settings_form.addRow("Kecepatan", self.speed)
        speed_hint = QLabel("Hanya memengaruhi jeda antar step, bukan batas waktu.")
        speed_hint.setObjectName("hint")
        speed_hint.setWordWrap(True)
        settings_form.addRow("", speed_hint)
        settings_form.addRow("Hitung mundur", self.countdown)
        settings_form.addRow("Batas waktu bawaan", self.default_timeout)
        settings_form.addRow("", self.minimize)
        settings_form.addRow("", self.record_move)

        self.var_table = QTableWidget(0, 3)
        self.var_table.setHorizontalHeaderLabels(["Nama", "Nilai", "Rahasia"])
        self.var_table.verticalHeader().setVisible(False)
        hh = self.var_table.horizontalHeader()
        hh.setSectionResizeMode(self.COL_NAME, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(self.COL_VALUE, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(self.COL_SECRET, QHeaderView.ResizeMode.ResizeToContents)
        self.var_table.setColumnWidth(self.COL_NAME, 130)
        self.var_table.setMinimumHeight(140)
        self.var_table.itemChanged.connect(self._on_var_item_changed)
        self.var_table.itemSelectionChanged.connect(self._update_var_buttons)

        self.add_var_btn = QPushButton("Tambah")
        self.add_var_btn.clicked.connect(self._add_variable)
        self.del_var_btn = QPushButton("Hapus")
        self.del_var_btn.clicked.connect(self._delete_variable)
        self.secret_btn = QPushButton("Isi nilai rahasia…")
        self.secret_btn.clicked.connect(self._edit_secret)
        var_buttons = QHBoxLayout()
        var_buttons.addWidget(self.add_var_btn)
        var_buttons.addWidget(self.del_var_btn)
        var_buttons.addStretch(1)
        var_buttons.addWidget(self.secret_btn)

        # Variabel tampil di tab tersendiri ("Variabel") di panel kanan.
        self.var_panel = QWidget()
        var_lay = QVBoxLayout(self.var_panel)
        var_lay.setContentsMargins(4, 4, 4, 4)
        var_title = QLabel("Variabel")
        var_title.setObjectName("stepTypeTitle")
        var_hint = QLabel("Pakai di parameter step dengan {{nama}}. Nilai variabel rahasia "
                          "disimpan di Windows Credential Manager, tidak di file macro.")
        var_hint.setObjectName("hint")
        var_hint.setWordWrap(True)
        var_lay.addWidget(var_title)
        var_lay.addWidget(var_hint)
        var_lay.addWidget(self.var_table, 1)
        var_lay.addLayout(var_buttons)

        content = QWidget()
        content_lay = QVBoxLayout(content)
        content_lay.setContentsMargins(0, 0, 4, 0)
        for box in (info_box, target_box, settings_box):
            content_lay.addWidget(box)
        content_lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.addWidget(scroll)

        self.set_macro(None)

    # ------------------------------------------------------------- publik
    def set_macro(self, macro: Macro | None) -> None:
        """Tampilkan macro. Widget ini mengubah objek ``macro`` secara langsung."""
        self.macro = macro
        self._loading = True
        try:
            self.setEnabled(macro is not None)
            self.var_panel.setEnabled(macro is not None)
            if macro is None:
                self.name_label.setText("-")
                self.description.setPlainText("")
                self.target_title.setText("")
                self.target_process.setText("")
                self.var_table.setRowCount(0)
                return
            self.name_label.setText(macro.name)
            self.category.setCurrentIndex(max(0, self.category.findData(macro.category)))
            self.description.setPlainText(macro.description)
            self.target_title.setText(macro.target_window.get("title", ""))
            self.target_process.setText(macro.target_window.get("process", ""))
            s = macro.settings
            self.speed.setValue(float(s.get("speed", 1.0)))
            self.countdown.setValue(int(s.get("countdown_s", 3)))
            self.default_timeout.setValue(float(s.get("default_timeout_s", 10.0)))
            self.minimize.setChecked(bool(s.get("minimize_on_run", True)))
            self.record_move.setChecked(bool(s.get("record_mouse_move", False)))
            self._fill_variables()
        finally:
            self._loading = False
            self._update_var_buttons()

    def refresh_name(self) -> None:
        if self.macro is not None:
            self.name_label.setText(self.macro.name)

    # -------------------------------------------------------- field biasa
    def _mark(self) -> None:
        if not self._loading:
            self.changed.emit()

    def _on_description(self) -> None:
        if self.macro is None or self._loading:
            return
        self.macro.description = self.description.toPlainText()
        self._mark()

    def _on_category(self, _index: int) -> None:
        if self.macro is None or self._loading:
            return
        value = self.category.currentData()
        if value and value != self.macro.category:
            self.macro.category = value
            self._mark()

    def _set_target(self, key: str, value: str) -> None:
        if self.macro is None or self._loading:
            return
        self.macro.target_window[key] = value.strip()
        self._mark()

    def _set_setting(self, key: str, value) -> None:
        if self.macro is None or self._loading or self.macro.settings.get(key) == value:
            return
        self.macro.settings[key] = value
        self._mark()

    # ------------------------------------------------------------ variabel
    def _fill_variables(self) -> None:
        assert self.macro is not None
        table = self.var_table
        table.blockSignals(True)
        try:
            table.setRowCount(0)
            for name, var in self.macro.variables.items():
                self._append_row(name, var)
        finally:
            table.blockSignals(False)

    def _append_row(self, name: str, var: dict) -> None:
        table = self.var_table
        row = table.rowCount()
        table.insertRow(row)
        name_item = QTableWidgetItem(name)
        name_item.setData(Qt.ItemDataRole.UserRole, name)
        table.setItem(row, self.COL_NAME, name_item)
        secret = bool(var.get("secret"))
        value_item = QTableWidgetItem()
        self._render_value(value_item, var, secret, name)
        table.setItem(row, self.COL_VALUE, value_item)
        secret_item = QTableWidgetItem()
        secret_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                             | Qt.ItemFlag.ItemIsUserCheckable)
        secret_item.setCheckState(Qt.CheckState.Checked if secret else Qt.CheckState.Unchecked)
        table.setItem(row, self.COL_SECRET, secret_item)

    def _render_value(self, item: QTableWidgetItem, var: dict, secret: bool, name: str) -> None:
        if secret:
            has_value = False
            if self.macro is not None:
                try:
                    has_value = secrets.get_secret(self.macro.id, name) is not None
                except secrets.SecretStoreError as exc:
                    log.warning("%s", exc)
            item.setText(SECRET_MASK if has_value else SECRET_EMPTY)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        else:
            item.setText(str(var.get("value", "")))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                          | Qt.ItemFlag.ItemIsEditable)

    def _row_name(self, row: int) -> str:
        item = self.var_table.item(row, self.COL_NAME)
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else ""

    def _update_var_buttons(self) -> None:
        row = self.var_table.currentRow()
        has = self.macro is not None and row >= 0
        self.del_var_btn.setEnabled(has)
        secret = False
        if has:
            item = self.var_table.item(row, self.COL_SECRET)
            secret = item is not None and item.checkState() == Qt.CheckState.Checked
        self.secret_btn.setEnabled(has and secret)

    def _add_variable(self) -> None:
        if self.macro is None:
            return
        base, n = "variabel", 1
        name = base
        while name in self.macro.variables:
            n += 1
            name = f"{base}{n}"
        self.macro.variables[name] = {"value": "", "secret": False}
        self.var_table.blockSignals(True)
        self._append_row(name, self.macro.variables[name])
        self.var_table.blockSignals(False)
        row = self.var_table.rowCount() - 1
        self.var_table.setCurrentCell(row, self.COL_NAME)
        self.var_table.editItem(self.var_table.item(row, self.COL_NAME))
        self._mark()

    def _delete_variable(self) -> None:
        if self.macro is None:
            return
        row = self.var_table.currentRow()
        if row < 0:
            return
        name = self._row_name(row)
        var = self.macro.variables.get(name, {})
        if var.get("secret"):
            answer = QMessageBox.question(
                self, "Hapus variabel rahasia",
                f"Hapus variabel '{name}'? Nilai rahasianya juga dihapus dari "
                "Windows Credential Manager.")
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                secrets.delete_secret(self.macro.id, name)
            except secrets.SecretStoreError as exc:
                QMessageBox.warning(self, "Gagal", str(exc))
                return
        self.macro.variables.pop(name, None)
        self.var_table.removeRow(row)
        self._update_var_buttons()
        self._mark()

    def _on_var_item_changed(self, item: QTableWidgetItem) -> None:
        if self.macro is None or self._loading:
            return
        row, col = item.row(), item.column()
        name = self._row_name(row)
        if col == self.COL_NAME:
            self._rename_variable(item, name)
        elif col == self.COL_VALUE:
            var = self.macro.variables.get(name)
            if var is not None and not var.get("secret"):
                var["value"] = item.text()
                self._mark()
        elif col == self.COL_SECRET:
            self._toggle_secret(row, name, item.checkState() == Qt.CheckState.Checked)

    def _rename_variable(self, item: QTableWidgetItem, old: str) -> None:
        assert self.macro is not None
        new = item.text().strip()
        if new == old:
            return
        problem = ""
        if not VARIABLE_NAME_RE.match(new):
            problem = ("Nama variabel hanya boleh huruf, angka, dan garis bawah (_), "
                       "dan tidak boleh diawali angka.")
        elif new in self.macro.variables:
            problem = f"Variabel '{new}' sudah ada."
        if problem:
            QMessageBox.warning(self, "Nama variabel tidak valid", problem)
            self.var_table.blockSignals(True)
            item.setText(old)
            self.var_table.blockSignals(False)
            return
        var = self.macro.variables.pop(old)
        if var.get("secret"):
            try:
                # Disalin, bukan dipindah, supaya tetap aman jika perubahan tidak disimpan.
                value = secrets.get_secret(self.macro.id, old)
                if value is not None:
                    secrets.set_secret(self.macro.id, new, value)
            except secrets.SecretStoreError as exc:
                QMessageBox.warning(self, "Gagal", str(exc))
        # Pertahankan urutan variabel.
        items = list(self.macro.variables.items())
        keys = [self._row_name(r) for r in range(self.var_table.rowCount())]
        ordered = {}
        for key in keys:
            if key == old:
                ordered[new] = var
            elif key in self.macro.variables:
                ordered[key] = self.macro.variables[key]
        for key, value in items:
            ordered.setdefault(key, value)
        self.macro.variables = ordered
        item.setData(Qt.ItemDataRole.UserRole, new)
        self._mark()

    def _toggle_secret(self, row: int, name: str, secret: bool) -> None:
        assert self.macro is not None
        var = self.macro.variables.get(name)
        if var is None or bool(var.get("secret")) == secret:
            return
        value_item = self.var_table.item(row, self.COL_VALUE)
        try:
            if secret:
                plain = str(var.get("value", ""))
                if plain:
                    secrets.set_secret(self.macro.id, name, plain)
                var["value"] = ""
                var["secret"] = True
            else:
                answer = QMessageBox.question(
                    self, "Jadikan variabel biasa",
                    f"Nilai '{name}' akan disimpan sebagai teks biasa di file macro "
                    "dan bisa dibaca siapa saja. Lanjutkan?")
                if answer != QMessageBox.StandardButton.Yes:
                    raise _Cancelled()
                value = secrets.get_secret(self.macro.id, name) or ""
                var["value"] = value
                var["secret"] = False
                secrets.delete_secret(self.macro.id, name)
        except _Cancelled:
            self._set_check(row, not secret)
            return
        except secrets.SecretStoreError as exc:
            QMessageBox.warning(self, "Gagal", str(exc))
            self._set_check(row, not secret)
            return
        self.var_table.blockSignals(True)
        self._render_value(value_item, var, secret, name)
        self.var_table.blockSignals(False)
        self._update_var_buttons()
        self._mark()

    def _set_check(self, row: int, checked: bool) -> None:
        self.var_table.blockSignals(True)
        self.var_table.item(row, self.COL_SECRET).setCheckState(
            Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.var_table.blockSignals(False)

    def _edit_secret(self) -> None:
        if self.macro is None:
            return
        row = self.var_table.currentRow()
        if row < 0:
            return
        name = self._row_name(row)
        value, ok = QInputDialog.getText(self, "Nilai rahasia",
                                         f"Isi nilai untuk variabel rahasia '{name}':",
                                         QLineEdit.EchoMode.Password)
        if not ok:
            return
        try:
            secrets.set_secret(self.macro.id, name, value)
        except secrets.SecretStoreError as exc:
            QMessageBox.warning(self, "Gagal", str(exc))
            return
        self.var_table.blockSignals(True)
        self._render_value(self.var_table.item(row, self.COL_VALUE),
                           self.macro.variables.get(name, {}), True, name)
        self.var_table.blockSignals(False)
        log.info("Nilai variabel rahasia '%s' disimpan di Credential Manager.", name)


class _Cancelled(Exception):
    pass
