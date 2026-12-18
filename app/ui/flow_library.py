"""Halaman "Flow Tersimpan": melihat semua flow (macro) yang sudah disimpan.

Kiri: tabel semua flow (nama, kategori, jumlah langkah, run terakhir, status,
waktu diubah) dengan pencarian. Kanan: pratinjau isi flow yang dipilih, yaitu
urutan langkahnya lengkap dengan indentasi blok Jika/Ulangi, plus tombol
untuk membuka di Editor, menjalankan, menduplikat, mengganti nama, export,
membuka folder, dan menghapus.

Pratinjau dibaca dari file yang tersimpan, jadi perubahan yang belum disimpan
di Editor tidak ikut tampil.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from app.core.schema import CATEGORY_CHOICES, STEP_TYPES, analyze_structure, summarize, type_label
from app.storage.macro_repo import MacroEntry, MacroRepoError, MacroRepository
from app.ui.glass import GlassFrame
from app.ui.macro_list_delegate import (STATUS_COLOR, STATUS_TEXT, format_when, parse_when,
                                        relative_when)
from app.ui.theme import DISABLED_FG, MUTED, RECORD_RED, TEXT

ROLE_FOLDER = Qt.ItemDataRole.UserRole
CATEGORY_TEXT = dict(CATEGORY_CHOICES)
STEP_ICONS = {"Mouse": "🖱", "Keyboard": "⌨", "OCR": "🔤", "Tunggu": "⏳", "Aplikasi": "🪟",
              "Excel": "📊", "Logika": "🔀", "Struktur": "┃"}
COLUMNS = ("Nama flow", "Kategori", "Langkah", "Terakhir dijalankan", "Status", "Diubah")
COL_NAME, COL_CATEGORY, COL_STEPS, COL_LAST, COL_STATUS, COL_MODIFIED = range(len(COLUMNS))
MAX_PREVIEW_STEPS = 2000


class _SortItem(QTableWidgetItem):
    """Sel tabel yang diurutkan memakai nilai di UserRole+1 (angka/waktu)."""

    def __lt__(self, other) -> bool:  # noqa: D105
        a = self.data(Qt.ItemDataRole.UserRole + 1)
        b = other.data(Qt.ItemDataRole.UserRole + 1)
        if a is not None and b is not None:
            return a < b
        return super().__lt__(other)


def preview_lines(steps) -> list[tuple[str, int, bool]]:
    """(teks, kedalaman blok, aktif) untuk setiap langkah, siap ditampilkan."""
    info = analyze_structure(steps)
    lines = []
    for i, step in enumerate(steps[:MAX_PREVIEW_STEPS]):
        st = STEP_TYPES.get(step.type)
        icon = STEP_ICONS.get(st.category, "•") if st else "?"
        label = type_label(step.type)
        detail = summarize(step)
        text = f"{i + 1:>3}.  {icon}  {label}"
        if detail and detail != label:
            text += f"  —  {detail}"
        depth = info.depths[i] if i < len(info.depths) else 0
        lines.append((text, depth, bool(step.enabled)))
    return lines


class FlowLibraryPage(QWidget):
    openRequested = Signal(str)            # folder: buka di Editor
    playRequested = Signal(str)            # folder: jalankan
    actionRequested = Signal(str, str)     # (duplikat/ganti_nama/hapus/export/folder, folder)
    newRequested = Signal()
    importRequested = Signal()
    macrosFolderRequested = Signal()

    def __init__(self, repo: MacroRepository, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.repo = repo
        self._entries: list[MacroEntry] = []
        self._ready = True
        self._preview_folder: str | None = None

        # -------------------------------------------------------- daftar
        left = GlassFrame("panel")
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(18, 14, 18, 16)
        left_lay.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel("Flow tersimpan")
        title.setObjectName("panelTitle")
        self.count_label = QLabel("0")
        self.count_label.setObjectName("countBadge")
        head.addWidget(title)
        head.addWidget(self.count_label)
        head.addStretch(1)
        self.search = QLineEdit()
        self.search.setObjectName("searchBox")
        self.search.setPlaceholderText("🔍  Cari nama atau deskripsi flow…")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(320)
        head.addWidget(self.search)
        left_lay.addLayout(head)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("flowTable")
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        for col in range(1, len(COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        header.setHighlightSections(False)
        self.table.viewport().setAutoFillBackground(False)
        left_lay.addWidget(self.table, 1)
        self.empty_label = QLabel("Belum ada flow tersimpan. Klik ＋ Flow baru atau ● Rekam.")
        self.empty_label.setObjectName("hint")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        left_lay.addWidget(self.empty_label)

        bottom = QHBoxLayout()
        self.btn_new = QPushButton("＋  Flow baru")
        self.btn_import = QPushButton("⇩  Import ZIP")
        self.btn_macros_folder = QPushButton("📂  Folder semua flow")
        for btn in (self.btn_new, self.btn_import, self.btn_macros_folder):
            btn.setObjectName("btnSmall")
            bottom.addWidget(btn)
        bottom.addStretch(1)
        left_lay.addLayout(bottom)

        # ------------------------------------------------------ pratinjau
        right = GlassFrame("panel")
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(18, 14, 18, 16)
        right_lay.setSpacing(8)
        cap = QLabel("Pratinjau flow")
        cap.setObjectName("hint")
        self.preview_title = QLabel("Pilih flow di daftar")
        self.preview_title.setObjectName("bigState")
        self.preview_title.setWordWrap(True)
        self.preview_meta = QLabel("")
        self.preview_meta.setObjectName("hint")
        self.preview_meta.setWordWrap(True)
        self.preview_desc = QLabel("")
        self.preview_desc.setWordWrap(True)
        self.preview_list = QListWidget()
        self.preview_list.setObjectName("flowPreview")
        self.preview_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.preview_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.preview_list.viewport().setAutoFillBackground(False)
        self.preview_note = QLabel("Klik dua kali flow di tabel untuk membukanya di Editor.")
        self.preview_note.setObjectName("hint")
        self.preview_note.setWordWrap(True)

        self.btn_open = QPushButton("📝  Buka di Editor")
        self.btn_play = QPushButton("▶  Jalankan")
        self.btn_play.setObjectName("btnPrimary")
        self.btn_dup = QPushButton("Duplikat")
        self.btn_rename = QPushButton("Ganti nama")
        self.btn_export = QPushButton("⇪  Export ZIP")
        self.btn_folder = QPushButton("📂  Buka folder")
        self.btn_delete = QPushButton("🗑  Hapus")
        self.btn_delete.setObjectName("btnDanger")
        grid = QGridLayout()
        grid.setSpacing(8)
        grid.addWidget(self.btn_open, 0, 0)
        grid.addWidget(self.btn_play, 0, 1)
        grid.addWidget(self.btn_dup, 1, 0)
        grid.addWidget(self.btn_rename, 1, 1)
        grid.addWidget(self.btn_export, 2, 0)
        grid.addWidget(self.btn_folder, 2, 1)
        grid.addWidget(self.btn_delete, 3, 0, 1, 2)

        right_lay.addWidget(cap)
        right_lay.addWidget(self.preview_title)
        right_lay.addWidget(self.preview_meta)
        right_lay.addWidget(self.preview_desc)
        right_lay.addWidget(self.preview_list, 1)
        right_lay.addWidget(self.preview_note)
        right_lay.addLayout(grid)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setChildrenCollapsible(False)
        right.setMinimumWidth(320)
        self.splitter = split
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

        # ---------------------------------------------------------- sinyal
        self.search.textChanged.connect(lambda _t: self._apply_filter())
        self.table.itemSelectionChanged.connect(self._on_selection)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._emit_open())
        self.btn_open.clicked.connect(self._emit_open)
        self.btn_play.clicked.connect(self._emit_play)
        self.btn_new.clicked.connect(self.newRequested)
        self.btn_import.clicked.connect(self.importRequested)
        self.btn_macros_folder.clicked.connect(self.macrosFolderRequested)
        for btn, name in ((self.btn_dup, "duplikat"), (self.btn_rename, "ganti_nama"),
                          (self.btn_export, "export"), (self.btn_folder, "folder"),
                          (self.btn_delete, "hapus")):
            btn.clicked.connect(lambda _c=False, n=name: self._emit_action(n))
        self._update_buttons()

    # ------------------------------------------------------------ data
    def set_entries(self, entries: list[MacroEntry], current_folder: str | None = None) -> None:
        keep = self.selected_folder() or current_folder
        self._entries = list(entries)
        self.table.setSortingEnabled(False)
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(0)
            for entry in self._entries:
                self._add_row(entry)
        finally:
            self.table.blockSignals(False)
            self.table.setSortingEnabled(True)
        self.count_label.setText(str(len(self._entries)))
        self._apply_filter()
        if keep and not self.select_folder(keep):
            self._show_preview(None)
        elif keep:
            self._show_preview(keep, force=True)
        else:
            self._show_preview(None)

    def _add_row(self, entry: MacroEntry) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        name = _SortItem(("⚠ " if entry.error else "") + entry.name)
        name.setData(ROLE_FOLDER, entry.folder)
        name.setData(Qt.ItemDataRole.UserRole + 1, entry.name.casefold())
        name.setToolTip(entry.error or entry.description or entry.name)
        if entry.error:
            name.setForeground(QColor(RECORD_RED))
        category = QTableWidgetItem(CATEGORY_TEXT.get(entry.category, "-")
                                    if not entry.error else "-")
        steps = _SortItem(str(entry.step_count))
        steps.setData(Qt.ItemDataRole.UserRole + 1, entry.step_count)
        steps.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        last_dt = parse_when(entry.last_time)
        last = _SortItem(relative_when(last_dt) or "Belum pernah")
        last.setData(Qt.ItemDataRole.UserRole + 1, last_dt.timestamp() if last_dt else 0.0)
        last.setToolTip(format_when(entry.last_time))
        status = QTableWidgetItem(STATUS_TEXT.get(entry.last_status, entry.last_status)
                                  if not entry.error else "File rusak")
        status.setForeground(QColor(RECORD_RED if entry.error
                                    else STATUS_COLOR.get(entry.last_status, MUTED)))
        mod_dt = parse_when("", entry.modified)
        modified = _SortItem(relative_when(mod_dt))
        modified.setData(Qt.ItemDataRole.UserRole + 1, entry.modified)
        modified.setToolTip(mod_dt.strftime("%d/%m/%Y %H:%M") if mod_dt else "")
        for col, item in ((COL_NAME, name), (COL_CATEGORY, category), (COL_STEPS, steps),
                          (COL_LAST, last), (COL_STATUS, status), (COL_MODIFIED, modified)):
            self.table.setItem(row, col, item)

    def _apply_filter(self) -> None:
        text = self.search.text().strip().lower()
        by_folder = {e.folder: e for e in self._entries}
        visible = 0
        for row in range(self.table.rowCount()):
            folder = self.table.item(row, COL_NAME).data(ROLE_FOLDER)
            entry = by_folder.get(folder)
            hay = f"{entry.name} {entry.description}".lower() if entry else ""
            hide = bool(text) and text not in hay
            self.table.setRowHidden(row, hide)
            visible += not hide
        self.empty_label.setVisible(visible == 0)
        self.empty_label.setText("Belum ada flow tersimpan. Klik ＋ Flow baru atau ● Rekam."
                                 if not self._entries else "Tidak ada flow yang cocok.")

    def visible_names(self) -> list[str]:
        return [self.table.item(r, COL_NAME).text() for r in range(self.table.rowCount())
                if not self.table.isRowHidden(r)]

    # -------------------------------------------------------- pilihan
    def selected_folder(self) -> str | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        item = self.table.item(rows[0].row(), COL_NAME)
        return item.data(ROLE_FOLDER) if item else None

    def select_folder(self, folder: str | None) -> bool:
        for row in range(self.table.rowCount()):
            if self.table.item(row, COL_NAME).data(ROLE_FOLDER) == folder:
                self.table.selectRow(row)
                return True
        return False

    def _on_selection(self) -> None:
        self._show_preview(self.selected_folder())

    def set_ready(self, ready: bool) -> None:
        self._ready = ready
        self._update_buttons()

    def _update_buttons(self) -> None:
        folder = self.selected_folder()
        entry = next((e for e in self._entries if e.folder == folder), None)
        has = entry is not None
        ok = has and not entry.error
        for btn in (self.btn_open, self.btn_play, self.btn_dup, self.btn_rename,
                    self.btn_export):
            btn.setEnabled(self._ready and ok)
        self.btn_play.setEnabled(self._ready and ok and entry.step_count > 0)
        self.btn_delete.setEnabled(self._ready and has)
        self.btn_folder.setEnabled(has)
        self.btn_new.setEnabled(self._ready)
        self.btn_import.setEnabled(self._ready)

    def _emit_open(self) -> None:
        folder = self.selected_folder()
        if folder and self._ready:
            self.openRequested.emit(folder)

    def _emit_play(self) -> None:
        folder = self.selected_folder()
        if folder and self._ready:
            self.playRequested.emit(folder)

    def _emit_action(self, name: str) -> None:
        folder = self.selected_folder()
        if folder:
            self.actionRequested.emit(name, folder)

    # ------------------------------------------------------- pratinjau
    def _show_preview(self, folder: str | None, force: bool = False) -> None:
        self._update_buttons()
        if folder == self._preview_folder and not force:
            return
        self._preview_folder = folder
        self.preview_list.clear()
        entry = next((e for e in self._entries if e.folder == folder), None)
        if entry is None:
            self.preview_title.setText("Pilih flow di daftar")
            self.preview_meta.setText("")
            self.preview_desc.setText("")
            self.preview_desc.hide()
            return
        self.preview_title.setText(entry.name)
        if entry.error:
            self.preview_meta.setText("File flow ini rusak dan tidak bisa dibaca.")
            self.preview_desc.setText(entry.error)
            self.preview_desc.show()
            return
        try:
            macro = self.repo.load(folder)
        except MacroRepoError as exc:
            self.preview_meta.setText("Flow tidak bisa dibaca.")
            self.preview_desc.setText(str(exc))
            self.preview_desc.show()
            return
        active = sum(1 for s in macro.steps if s.enabled)
        parts = [CATEGORY_TEXT.get(macro.category, "-"), f"{len(macro.steps)} langkah"]
        if active != len(macro.steps):
            parts.append(f"{active} aktif")
        last = relative_when(parse_when(entry.last_time))
        parts.append(f"run terakhir: {last} ({STATUS_TEXT.get(entry.last_status, '')})"
                     if last else "belum pernah dijalankan")
        self.preview_meta.setText("  •  ".join(parts))
        self.preview_desc.setText(macro.description)
        self.preview_desc.setVisible(bool(macro.description))
        lines = preview_lines(macro.steps)
        for text, depth, enabled in lines:
            item = QListWidgetItem(("      " * depth) + text)
            item.setForeground(QColor(TEXT if enabled else DISABLED_FG))
            if not enabled:
                item.setToolTip("Langkah ini nonaktif (dilewati saat dijalankan).")
            self.preview_list.addItem(item)
        if len(macro.steps) > MAX_PREVIEW_STEPS:
            self.preview_list.addItem(f"… dan {len(macro.steps) - MAX_PREVIEW_STEPS} "
                                      "langkah lagi")
        if not lines:
            empty = QListWidgetItem("Flow ini belum punya langkah.")
            empty.setForeground(QColor(MUTED))
            self.preview_list.addItem(empty)
