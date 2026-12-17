"""Editor parameter step di panel kanan.

Form dibangun otomatis dari ``ParamSpec`` jenis step. Setiap perubahan
langsung dikirim lewat signal ``stepEdited`` (step baru + kunci merge) ke
daftar step, yang mencatatnya di riwayat undo.
"""
from __future__ import annotations

import json
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRegularExpression, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QImage, QPainter, QPen, QPixmap,
                           QRegularExpressionValidator)
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QCheckBox, QColorDialog,
                               QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
                               QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox,
                               QToolButton, QVBoxLayout, QWidget)

from app.core.schema import (LOCATOR_CHOICES, ON_ERROR_CHOICES, ParamSpec, Step,
                             get_step_type)
from app.storage.logger import get_logger
from app.ui.overlay_picker import SETTLE_MS, PickResult, ScreenPicker, TargetMarker

log = get_logger("editor")
TEST_TIMEOUT_MAX_S = 5.0

COORD_MIN, COORD_MAX = -100_000, 100_000
INT_MIN, INT_MAX = -2_000_000_000, 2_000_000_000


class _NoWheelFilter(QObject):
    """Cegah nilai berubah tidak sengaja saat menggulir form dengan roda mouse."""

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Type.Wheel and isinstance(obj, QWidget) and not obj.hasFocus():
            event.ignore()
            return True
        return False


_NO_WHEEL = _NoWheelFilter()


def _guard_wheel(widget: QWidget) -> QWidget:
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    widget.installEventFilter(_NO_WHEEL)
    return widget


def _int_spin(minimum: float | None, maximum: float | None, value: int) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(int(minimum if minimum is not None else INT_MIN),
                  int(maximum if maximum is not None else INT_MAX))
    spin.setValue(int(value))
    spin.setKeyboardTracking(False)
    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
    _guard_wheel(spin)
    return spin


def _float_spin(minimum: float | None, maximum: float | None, value: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    lo = float(minimum if minimum is not None else -1e9)
    hi = float(maximum if maximum is not None else 1e9)
    spin.setRange(lo, hi)
    spin.setDecimals(2)
    spin.setSingleStep(0.01 if hi <= 1.0 else 0.1)
    spin.setValue(float(value))
    spin.setKeyboardTracking(False)
    _guard_wheel(spin)
    return spin


class PointEdit(QWidget):
    changed = Signal(dict)

    def __init__(self, value: dict | None, parent=None):
        super().__init__(parent)
        value = value if isinstance(value, dict) else {}
        self.x = _int_spin(COORD_MIN, COORD_MAX, int(value.get("x", 0)))
        self.y = _int_spin(COORD_MIN, COORD_MAX, int(value.get("y", 0)))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for label, spin in (("X", self.x), ("Y", self.y)):
            lay.addWidget(QLabel(label))
            lay.addWidget(spin, 1)
            spin.valueChanged.connect(self._emit)

    def value(self) -> dict:
        return {"x": self.x.value(), "y": self.y.value()}

    def _emit(self) -> None:
        self.changed.emit(self.value())


class RectEdit(QWidget):
    changed = Signal(dict)

    def __init__(self, value: dict | None, parent=None):
        super().__init__(parent)
        value = value if isinstance(value, dict) else {}
        self.spins = {
            "x": _int_spin(COORD_MIN, COORD_MAX, int(value.get("x", 0))),
            "y": _int_spin(COORD_MIN, COORD_MAX, int(value.get("y", 0))),
            "w": _int_spin(0, COORD_MAX, int(value.get("w", 0))),
            "h": _int_spin(0, COORD_MAX, int(value.get("h", 0))),
        }
        grid = QFormLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        for lay, keys in ((row1, ("x", "y")), (row2, ("w", "h"))):
            for key in keys:
                lay.addWidget(QLabel({"x": "X", "y": "Y", "w": "Lebar", "h": "Tinggi"}[key]))
                lay.addWidget(self.spins[key], 1)
                self.spins[key].valueChanged.connect(self._emit)
        grid.addRow(row1)
        grid.addRow(row2)

    def value(self) -> dict:
        return {k: s.value() for k, s in self.spins.items()}

    def _emit(self) -> None:
        self.changed.emit(self.value())


class LocatorOrderEdit(QWidget):
    changed = Signal(list)

    def __init__(self, value: list | None, parent=None):
        super().__init__(parent)
        labels = dict(LOCATOR_CHOICES)
        order = [v for v in (value or []) if v in labels]
        rest = [v for v, _ in LOCATOR_CHOICES if v not in order]
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setMaximumHeight(24 * len(LOCATOR_CHOICES) + 8)
        for key in order + rest:
            item = QListWidgetItem(labels[key])
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if key in order else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        up, down = QToolButton(), QToolButton()
        up.setText("▲")
        down.setText("▼")
        up.setToolTip("Naikkan prioritas")
        down.setToolTip("Turunkan prioritas")
        up.clicked.connect(lambda: self._move(-1))
        down.clicked.connect(lambda: self._move(1))
        side = QVBoxLayout()
        side.addWidget(up)
        side.addWidget(down)
        side.addStretch(1)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.list, 1)
        lay.addLayout(side)
        self.list.itemChanged.connect(lambda _i: self._emit())
        self.list.model().rowsMoved.connect(lambda *_: self._emit())

    def _move(self, delta: int) -> None:
        row = self.list.currentRow()
        target = row + delta
        if row < 0 or not 0 <= target < self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)
        self._emit()

    def value(self) -> list:
        result = []
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                result.append(item.data(Qt.ItemDataRole.UserRole))
        return result

    def _emit(self) -> None:
        self.changed.emit(self.value())


GROUP_TITLES = {"Target": "Target & Koordinat", "Pencarian": "Pencarian target"}


class CollapsibleSection(QWidget):
    """Seksi form yang bisa dilipat. Status lipat diingat per judul."""

    _collapsed: dict[str, bool] = {}

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = title
        # QPushButton (bukan QToolButton) karena hanya QPushButton yang patuh
        # "text-align: left" di stylesheet.
        self.header = QPushButton()
        self.header.setObjectName("sectionHeader")
        self.header.setCheckable(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(2, 6, 2, 8)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.header)
        lay.addWidget(self.body)
        self._title = title
        self.header.toggled.connect(self._apply)
        self.header.setChecked(not self._collapsed.get(title, False))
        self._apply(self.header.isChecked())

    def _apply(self, expanded: bool) -> None:
        self.header.setText(("▾  " if expanded else "▸  ") + self._title)
        self.body.setVisible(expanded)
        CollapsibleSection._collapsed[self.key] = not expanded


class TargetPreview(QFrame):
    """Pratinjau potongan gambar di sekitar titik klik, dengan tanda bidik."""

    def __init__(self, image_path: Path, offset: dict | None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("previewBox")
        self.ok = False
        pix = QPixmap(str(image_path))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 6)
        picture = QLabel()
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption = QLabel("Pratinjau target")
        caption.setObjectName("hint")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if pix.isNull():
            picture.setText("Gambar target tidak ditemukan.")
        else:
            self.ok = True
            scale = max(1.0, min(3.0, 180 / max(pix.width(), pix.height())))
            shown = pix.scaled(int(pix.width() * scale), int(pix.height() * scale),
                               Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            off = offset if isinstance(offset, dict) else {}
            cx, cy = int(off.get("x", 0) * scale), int(off.get("y", 0) * scale)
            painter = QPainter(shown)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(217, 71, 90, 230), 1.5))
            painter.drawLine(0, cy, shown.width(), cy)
            painter.drawLine(cx, 0, cx, shown.height())
            painter.drawEllipse(QPoint(cx, cy), 9, 9)
            painter.end()
            picture.setPixmap(shown)
        lay.addWidget(picture)
        lay.addWidget(caption)


class StepEditor(QWidget):
    stepEdited = Signal(object, str)  # Step baru, merge_key
    _testDone = Signal(object, str)   # Target atau None, pesan error
    _areaTestDone = Signal(bool, str, object)  # berhasil?, pesan, titik (x, y) atau None

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._step: Step | None = None
        self._macro_dir: Path | None = None
        self._block_names: list[str] = []
        self._block_combo: QComboBox | None = None
        self._default_window: Callable[[], dict] = lambda: {}
        self._busy = False
        self._pick_purpose: tuple[str, str] | None = None
        self._marker: TargetMarker | None = None
        self._picker = ScreenPicker(self)
        self._picker.finished.connect(self._on_pick_finished)
        self._testDone.connect(self._on_test_done)
        self._areaTestDone.connect(self._on_area_test_done)

        self.title = QLabel("Tidak ada step terpilih")
        self.title.setObjectName("stepTypeTitle")
        self.desc = QLabel("")
        self.desc.setObjectName("hint")
        self.desc.setWordWrap(True)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.title)
        layout.addWidget(self.desc)
        self.tool_status = QLabel("")
        self.tool_status.setObjectName("hint")
        self.tool_status.setWordWrap(True)
        self.tool_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.tool_status.hide()
        layout.addWidget(self.tool_status)
        layout.addWidget(self.scroll, 1)
        self._rebuild()

    # ------------------------------------------------------------- publik
    def set_macro_dir(self, path: Path | None) -> None:
        self._macro_dir = Path(path) if path else None

    def set_block_names(self, names: list[str]) -> None:
        names = sorted(names)
        if names == self._block_names:
            return
        self._block_names = names
        if self._block_combo is not None:
            current = self._block_combo.currentText()
            self._block_combo.blockSignals(True)
            self._block_combo.clear()
            self._block_combo.addItems(names)
            self._block_combo.setCurrentText(current)
            self._block_combo.blockSignals(False)

    def set_default_window_provider(self, provider: Callable[[], dict]) -> None:
        """Sumber jendela target bawaan macro (dipakai Tes Cari Target)."""
        self._default_window = provider

    def set_step(self, step: Step | None) -> None:
        changed = (step is None) != (self._step is None) or (
            step is not None and self._step is not None and step.id != self._step.id)
        self._step = step.copy() if step else None
        if changed:
            self._show_status("")
        self._rebuild()

    def current_step(self) -> Step | None:
        return self._step.copy() if self._step else None

    # ------------------------------------------------------------ bangun form
    def _rebuild(self) -> None:
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 4, 0)
        self._block_combo = None
        step = self._step

        if step is None:
            self.title.setText("Tidak ada step terpilih")
            self.desc.setText("Pilih step di daftar tengah untuk mengubah parameternya.")
        else:
            st = get_step_type(step.type)
            self.title.setText(st.label if st else f"Jenis tidak dikenal: {step.type}")
            self.desc.setText(st.description if st else
                              "Jenis step ini tidak dikenal oleh versi MacroFlow ini. "
                              "Parameternya tetap disimpan apa adanya.")
            image = str(step.params.get("image") or "")
            if image and self._macro_dir is not None and "locator_order" in step.params:
                preview = TargetPreview(self._macro_dir / image, step.params.get("image_offset"))
                if preview.ok:
                    lay.addWidget(preview)
                else:
                    preview.deleteLater()
            if st is not None and st.param("locator_order") is not None:
                lay.addWidget(self._build_target_tools())
            elif st is not None and st.param("area") is not None and (
                    st.param("image") or st.param("text") or st.param("variable")):
                lay.addWidget(self._build_area_tools(st.param("image") is not None))
            lay.addWidget(self._build_common(step, structural=bool(st and st.structural)))
            if st is None:
                raw = QPlainTextEdit(json.dumps(step.params, ensure_ascii=False, indent=2))
                raw.setReadOnly(True)
                box = QGroupBox("Parameter (hanya baca)")
                QVBoxLayout(box).addWidget(raw)
                lay.addWidget(box)
            else:
                groups: dict[str, QFormLayout] = {}
                for spec in st.params:
                    form = groups.get(spec.group)
                    if form is None:
                        section = CollapsibleSection(GROUP_TITLES.get(spec.group, spec.group))
                        form = section.form
                        groups[spec.group] = form
                        lay.addWidget(section)
                    self._add_param_row(form, spec, step.params.get(spec.key, spec.default))
        lay.addStretch(1)

        old = self.scroll.takeWidget()
        self.scroll.setWidget(content)
        if old is not None:
            old.deleteLater()

    def _build_common(self, step: Step, structural: bool) -> QWidget:
        box = CollapsibleSection("Umum")
        form = box.form

        label = QLineEdit(step.label)
        label.setPlaceholderText("Opsional, tampil di daftar step")
        label.textChanged.connect(lambda v: self._set_field("label", v))
        form.addRow("Label", label)
        if structural:
            return box

        enabled = QCheckBox("Step dijalankan")
        enabled.setChecked(step.enabled)
        enabled.toggled.connect(lambda v: self._set_field("enabled", bool(v)))
        form.addRow("Aktif", enabled)

        timeout = _float_spin(0.0, 86400.0, step.timeout_s)
        timeout.setSingleStep(1.0)
        timeout.setSuffix(" detik")
        timeout.setSpecialValueText("Tanpa batas")
        timeout.valueChanged.connect(lambda v: self._set_field("timeout_s", float(v)))
        form.addRow("Batas waktu", timeout)

        retry = _int_spin(0, 100, step.retry)
        retry.setSuffix(" kali")
        retry.valueChanged.connect(lambda v: self._set_field("retry", int(v)))
        form.addRow("Coba ulang", retry)

        delay = _int_spin(0, 3_600_000, step.delay_after_ms)
        delay.setSuffix(" ms")
        delay.setSingleStep(100)
        delay.valueChanged.connect(lambda v: self._set_field("delay_after_ms", int(v)))
        form.addRow("Jeda sesudah", delay)

        on_error = QComboBox()
        _guard_wheel(on_error)
        for value, text in ON_ERROR_CHOICES:
            on_error.addItem(text, value)
        on_error.setCurrentIndex(max(0, on_error.findData(step.on_error)))
        form.addRow("Jika gagal", on_error)

        block = QComboBox()
        block.setEditable(True)
        _guard_wheel(block)
        block.addItems(self._block_names)
        block.setCurrentText(step.on_error_block)
        block.setEnabled(step.on_error == "jalankan_blok")
        block.setToolTip("Nama 'Blok penanganan error' yang dijalankan jika step ini gagal.")
        block.currentTextChanged.connect(lambda v: self._set_field("on_error_block", v.strip()))
        form.addRow("Blok error", block)
        self._block_combo = block

        def on_error_changed(_index: int) -> None:
            value = on_error.currentData()
            block.setEnabled(value == "jalankan_blok")
            self._set_field("on_error", value)

        on_error.currentIndexChanged.connect(on_error_changed)
        return box

    def _add_param_row(self, form: QFormLayout, spec: ParamSpec, value: Any) -> None:
        widget = self._make_param_widget(spec, value)
        if spec.help:
            widget.setToolTip(spec.help)
        if spec.kind == "bool":
            form.addRow("", widget)
        else:
            form.addRow(spec.label, widget)
        if spec.help:
            hint = QLabel(spec.help)
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            form.addRow("", hint)

    def _make_param_widget(self, spec: ParamSpec, value: Any) -> QWidget:
        setp: Callable[[Any], None] = lambda v, k=spec.key: self._set_param(k, v)
        kind = spec.kind

        if kind == "str":
            w = QLineEdit("" if value is None else str(value))
            w.textChanged.connect(setp)
            return w
        if kind == "text":
            w = QPlainTextEdit("" if value is None else str(value))
            w.setTabChangesFocus(True)
            w.setMinimumHeight(70)
            w.setMaximumHeight(140)
            w.textChanged.connect(lambda: setp(w.toPlainText()))
            return w
        if kind == "int":
            w = _int_spin(spec.minimum, spec.maximum, _to_int(value, spec.default))
            w.valueChanged.connect(lambda v: setp(int(v)))
            return w
        if kind == "float":
            w = _float_spin(spec.minimum, spec.maximum, _to_float(value, spec.default))
            w.valueChanged.connect(lambda v: setp(float(v)))
            return w
        if kind == "bool":
            w = QCheckBox(spec.label)
            w.setChecked(bool(value))
            w.toggled.connect(lambda v: setp(bool(v)))
            return w
        if kind == "choice":
            w = QComboBox()
            _guard_wheel(w)
            for v, text in spec.choices:
                w.addItem(text, v)
            idx = w.findData(value)
            w.setCurrentIndex(idx if idx >= 0 else max(0, w.findData(spec.default)))
            w.currentIndexChanged.connect(lambda _i: setp(w.currentData()))
            return w
        if kind == "point":
            w = PointEdit(value)
            w.changed.connect(setp)
            if spec.key == "end_pos":
                return self._with_pick_button(
                    w, "🎯", "Pilih posisi akhir drag di layar",
                    lambda: self._start_pick("point", "end", spec.key))
            return w
        if kind == "rect":
            w = RectEdit(value)
            w.changed.connect(setp)
            return self._with_pick_button(
                w, "Pilih area di layar…", "Tarik kotak di layar untuk mengisi area ini",
                lambda: self._start_pick("rect", "area", spec.key), below=True)
        if kind == "locators":
            w = LocatorOrderEdit(value if isinstance(value, list) else spec.default_value())
            w.changed.connect(setp)
            return w
        if kind == "file":
            return self._file_widget(spec, value, setp)
        if kind == "image":
            return self._image_widget(value, setp)
        if kind == "color":
            return self._color_widget(value, setp)
        w = QLineEdit(json.dumps(value, ensure_ascii=False))
        w.setReadOnly(True)
        return w

    def _file_widget(self, spec: ParamSpec, value: Any, setp) -> QWidget:
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        edit = QLineEdit("" if value is None else str(value))
        edit.textChanged.connect(setp)
        btn = QPushButton("…")
        btn.setFixedWidth(32)
        btn.setToolTip("Pilih file")
        is_save = spec.key == "save_as" or (self._step is not None
                                            and self._step.type == "screenshot")

        def browse() -> None:
            start = edit.text() or str(Path.home())
            if is_save:
                path, _ = QFileDialog.getSaveFileName(self, "Simpan sebagai", start)
            else:
                path, _ = QFileDialog.getOpenFileName(self, "Pilih file", start)
            if path:
                edit.setText(str(Path(path)))

        btn.clicked.connect(browse)
        lay.addWidget(edit, 1)
        lay.addWidget(btn)
        return holder

    def _image_widget(self, value: Any, setp) -> QWidget:
        holder = QWidget()
        outer = QVBoxLayout(holder)
        outer.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        edit = QLineEdit("" if value is None else str(value))
        edit.setPlaceholderText("assets/nama_gambar.png")
        btn = QPushButton("File…")
        btn.setToolTip("Pilih file gambar dari komputer")
        grab = QPushButton("✂ Ambil dari layar")
        grab.setObjectName("captureImageButton")
        grab.setToolTip("Tarik kotak di layar; isinya disimpan sebagai gambar template")
        grab.clicked.connect(lambda: self._start_pick("rect", "image", "image"))
        row.addWidget(edit, 1)
        row.addWidget(btn)
        row.addWidget(grab)
        preview = QLabel()
        preview.setObjectName("hint")
        preview.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(row)
        outer.addWidget(preview)

        def refresh_preview(rel: str) -> None:
            if not rel:
                preview.setText("(belum ada gambar)")
                return
            if self._macro_dir is None:
                preview.setText("")
                return
            path = self._macro_dir / rel
            pix = QPixmap(str(path))
            if pix.isNull():
                preview.setText(f"Gambar tidak ditemukan: {rel}")
            else:
                if pix.width() > 220 or pix.height() > 120:
                    pix = pix.scaled(220, 120, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
                preview.setPixmap(pix)

        def on_text(text: str) -> None:
            setp(text.strip())
            refresh_preview(text.strip())

        def browse() -> None:
            if self._macro_dir is None:
                return
            path, _ = QFileDialog.getOpenFileName(
                self, "Pilih gambar template", str(self._macro_dir),
                "Gambar (*.png *.jpg *.jpeg *.bmp)")
            if not path:
                return
            try:
                rel = import_image_to_macro(Path(path), self._macro_dir)
            except OSError as exc:
                QMessageBox.warning(self, "Gagal memakai gambar", str(exc))
                return
            edit.setText(rel)

        edit.textChanged.connect(on_text)
        btn.clicked.connect(browse)
        refresh_preview(edit.text().strip())
        return holder

    def _color_widget(self, value: Any, setp) -> QWidget:
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        edit = QLineEdit("" if value is None else str(value))
        edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"#[0-9A-Fa-f]{0,6}")))
        swatch = QLabel()
        swatch.setFixedSize(24, 20)
        btn = QPushButton("Pilih…")

        def paint(text: str) -> None:
            color = QColor(text)
            swatch.setStyleSheet(
                f"background:{color.name() if color.isValid() else 'transparent'};"
                "border:1px solid #666;")

        def on_text(text: str) -> None:
            paint(text)
            if QColor(text).isValid() and len(text) == 7:
                setp(text.upper())

        def browse() -> None:
            color = QColorDialog.getColor(QColor(edit.text()), self, "Pilih warna")
            if color.isValid():
                edit.setText(color.name().upper())

        edit.textChanged.connect(on_text)
        btn.clicked.connect(browse)
        paint(edit.text())
        lay.addWidget(swatch)
        lay.addWidget(edit, 1)
        lay.addWidget(btn)
        return holder

    # ------------------------------------------------------- alat target
    def _build_target_tools(self) -> QWidget:
        box = QFrame()
        box.setObjectName("targetTools")
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 2, 0, 6)
        pick = QPushButton("🎯 Pilih target di layar")
        pick.setObjectName("pickTargetButton")
        pick.setToolTip("Klik titik di layar. Posisi, jendela, elemen UIA, dan gambar "
                        "target diambil ulang dari titik itu.")
        pick.clicked.connect(lambda: self._start_pick("point", "target", "pos"))
        test = QPushButton("🔍 Tes cari target")
        test.setObjectName("testTargetButton")
        test.setToolTip("Cari target dengan urutan pencarian step ini lalu sorot posisinya, "
                        "TANPA mengklik. Jendela target dibawa ke depan.")
        test.clicked.connect(self.test_target)
        lay.addWidget(pick, 1)
        lay.addWidget(test, 1)
        return box

    def _build_area_tools(self, is_image: bool) -> QWidget:
        box = QFrame()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 2, 0, 6)
        btn = QPushButton("🔍 Tes cari gambar di area" if is_image else "🔍 Tes baca teks di area")
        btn.setObjectName("testAreaButton")
        btn.setToolTip("Periksa area sekarang juga (sekali) dan tampilkan hasilnya. "
                       "Tidak ada klik.")
        btn.clicked.connect(self.test_area)
        lay.addWidget(btn, 1)
        return box

    def test_area(self) -> None:
        if self._busy or self._step is None:
            return
        self._busy = True
        self._show_status("Memeriksa area…")
        step = self._step.copy()
        host = self._host()
        self._test_host = (host, host.windowState()) if host is not None else None
        if host is not None:
            host.showMinimized()
        macro_dir = self._macro_dir
        QTimer.singleShot(SETTLE_MS if host is not None else 0,
                          lambda: threading.Thread(target=self._run_area_test, name="tes-area",
                                                   daemon=True,
                                                   args=(step, macro_dir)).start())

    def _run_area_test(self, step: Step, macro_dir: Path | None) -> None:
        """Jalan di thread terpisah: periksa area sekali, tanpa klik."""
        try:
            ok, text, point = area_test(step, macro_dir)
        except Exception as exc:
            log.exception("Tes area gagal")
            ok, text, point = False, f"Error: {exc}", None
        self._areaTestDone.emit(ok, text, point)

    def _on_area_test_done(self, ok: bool, text: str, point: Any) -> None:
        (log.info if ok else log.warning)("Tes area: %s", text)
        self._show_status(("✔ " if ok else "✖ ") + text, error=not ok)
        delay = 200
        if point is not None:
            self._marker = TargetMarker(ok=ok)
            self._marker.show_at(int(point[0]), int(point[1]))
            delay = 1900
        QTimer.singleShot(delay, self._finish_test)

    @staticmethod
    def _with_pick_button(widget: QWidget, text: str, tip: str, slot,
                          below: bool = False) -> QWidget:
        holder = QWidget()
        lay = QVBoxLayout(holder) if below else QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        btn = QPushButton(text)
        btn.setToolTip(tip)
        btn.clicked.connect(slot)
        lay.addWidget(widget, 1)
        lay.addWidget(btn)
        return holder

    def _show_status(self, text: str, error: bool = False) -> None:
        self.tool_status.setText(text)
        self.tool_status.setStyleSheet("color: #E06C75;" if error else "")
        self.tool_status.setVisible(bool(text))

    def _host(self) -> QWidget | None:
        host = self.window()
        return host if host is not self and host.isVisible() else None

    def _start_pick(self, mode: str, purpose: str, key: str) -> None:
        if self._busy or self._step is None:
            return
        if purpose == "image" and self._macro_dir is None:
            QMessageBox.information(self, "Simpan macro dulu",
                                    "Gambar disimpan di folder macro. Buka atau buat macro dulu.")
            return
        self._busy = True
        self._pick_purpose = (purpose, key)
        self._picker.start(mode, self._host())

    def _on_pick_finished(self, result: PickResult | None) -> None:
        purpose, key = self._pick_purpose or ("", "")
        self._pick_purpose = None
        try:
            if result is not None and self._step is not None:
                self.apply_pick(purpose, key, result)
            elif result is None:
                self._show_status("Pemilihan dibatalkan.")
        except Exception as exc:
            log.exception("Hasil pilihan layar gagal dipakai")
            self._show_status(f"✖ Gagal memakai pilihan: {exc}", error=True)
        finally:
            self._picker.restore_host()
            self._busy = False

    def apply_pick(self, purpose: str, key: str, result: PickResult) -> None:
        """Terapkan hasil overlay picker ke step yang sedang diedit."""
        from app.core import target_capture as tc
        assert self._step is not None
        params = self._step.params
        if purpose == "target":
            info = tc.read_point_info(result.x, result.y)
            updates = tc.point_target_params(result.x, result.y, info, result.shot,
                                             result.origin, self._macro_dir, params)
            parts = [f"({result.x}, {result.y})"]
            if info.has_window:
                parts.append(f"di '{info.window_title or info.window_class}'")
            if updates.get("uia_name") or updates.get("uia_automation_id"):
                parts.append(f"· elemen UIA “{updates.get('uia_name') or updates.get('uia_automation_id')}”"
                             f" ({updates.get('uia_control_type') or '?'})")
            if updates.get("image"):
                parts.append("· gambar 64×64")
            self._set_params(updates)
            self._show_status("✔ Target diambil: " + " ".join(parts))
        elif purpose == "image":
            assert self._macro_dir is not None
            rel = tc.save_crop(result.shot, result.origin, result.x, result.y, result.w,
                               result.h, self._macro_dir)
            if "image_offset" in params:
                from app.core import winapi
                scale = winapi.scale_at(result.x + result.w // 2, result.y + result.h // 2)
                updates = tc.image_target_params(result.x, result.y, result.w, result.h, rel,
                                                 scale, params)
            else:
                updates = {key: rel}
            self._set_params(updates)
            self._show_status(f"✔ Gambar {result.w}×{result.h} disimpan sebagai {rel}.")
        elif purpose == "area":
            self._set_params({key: {"x": result.x, "y": result.y, "w": result.w,
                                    "h": result.h}})
            self._show_status(f"✔ Area {result.w}×{result.h} di ({result.x}, {result.y}).")
        elif purpose == "end":
            updates: dict[str, Any] = {"end_pos": {"x": result.x, "y": result.y}}
            pos, rel = params.get("pos") or {}, params.get("rel_pos") or {}
            if "end_rel_pos" in params:
                wx = int(pos.get("x", 0)) - int(rel.get("x", 0))
                wy = int(pos.get("y", 0)) - int(rel.get("y", 0))
                updates["end_rel_pos"] = {"x": result.x - wx, "y": result.y - wy}
            self._set_params(updates)
            self._show_status(f"✔ Posisi akhir drag: ({result.x}, {result.y}).")

    # ------------------------------------------------------ tes cari target
    def test_target(self) -> None:
        if self._busy or self._step is None:
            return
        self._busy = True
        self._show_status("Mencari target…")
        params = json.loads(json.dumps(self._step.params))
        timeout = min(max(self._step.timeout_s, 0.5), TEST_TIMEOUT_MAX_S)
        host = self._host()
        self._test_host = (host, host.windowState()) if host is not None else None
        if host is not None:
            host.showMinimized()
        default_window = dict(self._default_window() or {})
        macro_dir = self._macro_dir
        QTimer.singleShot(SETTLE_MS if host is not None else 0,
                          lambda: threading.Thread(
                              target=self._run_test, name="tes-target", daemon=True,
                              args=(params, default_window, macro_dir, timeout)).start())

    def _run_test(self, params: dict, default_window: dict, macro_dir: Path | None,
                  timeout: float) -> None:
        """Jalan di thread terpisah. Tidak pernah mengklik."""
        from app.core.locator import Locator, TargetNotFound
        from app.core.safety import RunToken
        try:
            loc = Locator(RunToken(), default_window, macro_dir=macro_dir)
            if loc.needs_visible_window(params):
                win = loc.current_window(params)
                if win is not None:
                    from app.core.winapi import focus_window
                    focus_window(win.hwnd)
            self._testDone.emit(loc.locate(params, timeout), "")
        except TargetNotFound as exc:
            self._testDone.emit(None, str(exc))
        except Exception as exc:
            log.exception("Tes cari target gagal")
            self._testDone.emit(None, f"Error tak terduga: {exc}")

    def _on_test_done(self, target: Any, error: str) -> None:
        from app.core.locator import METHOD_LABEL
        if target is not None:
            how = METHOD_LABEL.get(target.method, target.method)
            if target.detail:
                how += f", {target.detail}"
            where = f" di '{target.window_title}'" if target.window_title else ""
            text = f"✔ Target ditemukan lewat {how}: ({target.x}, {target.y}){where}."
            log.info("Tes cari target: %s", text[2:])
            self._show_status(text)
            self._marker = TargetMarker(ok=True)
            self._marker.show_at(target.x, target.y)
            delay = 1900
        else:
            log.warning("Tes cari target: %s", error)
            self._show_status(f"✖ {error}", error=True)
            delay = 200
        QTimer.singleShot(delay, self._finish_test)

    def _finish_test(self) -> None:
        saved = getattr(self, "_test_host", None)
        self._test_host = None
        if saved is not None:
            host, state = saved
            host.setWindowState((state & ~Qt.WindowState.WindowMinimized)
                                | Qt.WindowState.WindowActive)
            host.show()
            host.raise_()
            host.activateWindow()
        self._busy = False

    # ------------------------------------------------------------ perubahan
    def _set_param(self, key: str, value: Any) -> None:
        if self._step is None or self._step.params.get(key) == value:
            return
        self._step.params[key] = value
        self.stepEdited.emit(self._step.copy(), f"{self._step.id}:{key}")

    def _set_params(self, updates: dict[str, Any]) -> None:
        """Ubah beberapa parameter sekaligus (satu langkah undo), lalu segarkan form."""
        if self._step is None:
            return
        changed = {k: v for k, v in updates.items() if self._step.params.get(k) != v}
        if not changed:
            return
        self._step.params.update(changed)
        self.stepEdited.emit(self._step.copy(), f"{self._step.id}:@pilih:{uuid.uuid4().hex}")
        self._rebuild()

    def _set_field(self, name: str, value: Any) -> None:
        if self._step is None or getattr(self._step, name) == value:
            return
        setattr(self._step, name, value)
        self.stepEdited.emit(self._step.copy(), f"{self._step.id}:@{name}")


def area_test(step: Step, macro_dir: Path | None) -> tuple[bool, str, Any]:
    """Periksa area step sekali: OCR atau gambar. Mengembalikan (berhasil, pesan, titik)."""
    from app.core import image_match as im
    from app.core import screen
    from app.core.ocr import find_text, get_engine, joined_text

    p = step.params
    left, top, w, h = screen.area_rect(p.get("area"))
    img = screen.grab(left, top, w, h)
    where = f"area ({left}, {top}) {w}×{h}"
    if "image" in p:
        rel = str(p.get("image") or "")
        if not rel or macro_dir is None:
            return False, "Belum ada gambar template.", None
        tpl = im.to_gray(im.read_image(macro_dir / rel))
        thr = float(p.get("threshold", 0.85))
        best = im.find_matches(im.to_gray(img), tpl, -1.0, max_results=1)
        if not best:
            return False, f"Gambar lebih besar dari {where}.", None
        m = best[0]
        th, tw = tpl.shape[:2]
        point = (left + m.x + tw // 2, top + m.y + th // 2)
        if m.score >= thr:
            return True, f"Gambar terlihat di {point}, skor {m.score:.2f} (ambang {thr:.2f}).", point
        return False, (f"Gambar tidak terlihat di {where}: kecocokan terbaik {m.score:.2f}, "
                       f"di bawah ambang {thr:.2f}."), None
    lines = get_engine().read(img, (left, top))
    seen = joined_text(lines, float(p.get("min_confidence", 0.0))).strip()
    seen_text = f"Terbaca: “{' '.join(seen.split())[:160]}”" if seen else "Tidak ada teks terbaca."
    text = str(p.get("text", "") or "")
    if "text" in p and text.strip():
        found = find_text(lines, text, str(p.get("match_mode", "mengandung")),
                          bool(p.get("ignore_case", True)),
                          float(p.get("min_confidence", 0.5)), float(p.get("similarity", 0.8)))
        if found:
            return True, (f"Teks “{text}” terlihat {len(found)} kali, pertama di "
                          f"{found[0].center}. {seen_text}"), found[0].center
        return False, f"Teks “{text}” tidak terlihat di {where}. {seen_text}", None
    return bool(seen), f"{where}. {seen_text}", None


def import_image_to_macro(src: Path, macro_dir: Path) -> str:
    """Salin gambar ke folder assets macro (dikonversi ke PNG). Kembalikan path relatif."""
    assets = macro_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    src = Path(src).resolve()
    try:
        rel = src.relative_to(macro_dir.resolve())
        return rel.as_posix()
    except ValueError:
        pass
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in src.stem) or "gambar"
    target = assets / f"{stem}.png"
    n = 2
    while target.exists():
        target = assets / f"{stem}_{n}.png"
        n += 1
    if src.suffix.lower() == ".png":
        shutil.copy2(src, target)
    else:
        image = QImage(str(src))
        if image.isNull() or not image.save(str(target), "PNG"):
            raise OSError(f"Gambar {src.name} tidak bisa dibaca atau dikonversi ke PNG.")
    return target.relative_to(macro_dir).as_posix()


def _to_int(value: Any, default: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default or 0)


def _to_float(value: Any, default: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default or 0.0)
