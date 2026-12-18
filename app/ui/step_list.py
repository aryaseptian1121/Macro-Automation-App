"""Daftar step di panel tengah: urutkan dengan drag, centang aktif, duplikat,
hapus, dan undo/redo.

Semua perubahan daftar step lewat ``_commit`` yang menyimpan snapshot
sebelum/sesudah ke ``QUndoStack``. Dengan begitu undo/redo selalu konsisten
untuk perubahan apa pun, termasuk edit parameter dari editor.
"""
from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import (QAbstractTableModel, QByteArray, QItemSelection,
                            QItemSelectionModel, QMimeData, QModelIndex, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QAction, QBrush, QColor, QKeySequence, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMenu,
                               QTableView, QToolButton, QVBoxLayout, QWidget)

from app.core.schema import (CATEGORIES, STEP_TYPE_LIST, Step, StructureInfo, analyze_structure,
                             get_step_type, new_step, summarize, type_label)
from app.ui.theme import DISABLED_FG, FAILED_BG, PROBLEM_BG, RUNNING_BG, SUCCESS_BG

MIME_ROWS = "application/x-macroflow-step-rows"
RUN_STATE_BG = {"mulai": RUNNING_BG, "berhasil": SUCCESS_BG, "gagal": FAILED_BG}
RUN_STATE_MARK = {"mulai": "▶ ", "berhasil": "✓ ", "gagal": "✗ ", "dilewati": "– "}

Snapshot = list[dict[str, Any]]
SelectionState = tuple[tuple[str, ...], str]  # (id terpilih, id step aktif)


ROLE_BADGES = Qt.ItemDataRole.UserRole + 1     # list[(teks, jenis)]
ROLE_RUN_STATE = Qt.ItemDataRole.UserRole + 2  # mulai/berhasil/gagal/dilewati/""
ROLE_ICON = Qt.ItemDataRole.UserRole + 3       # glyph jenis step
ROLE_FLAGS = Qt.ItemDataRole.UserRole + 4      # dict: enabled, problem, error

CATEGORY_ICONS = {"Mouse": "⌖", "Keyboard": "⌨", "OCR": "Ａ", "Tunggu": "⏱",
                  "Aplikasi": "▣", "Excel": "▦", "Logika": "◇", "Struktur": "┃"}
TASKBAR_CLASSES = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")


def _short_target(p: dict[str, Any]) -> str:
    title = str(p.get("window_title") or "")
    if title:
        # "Untitled - Notepad" -> "Notepad"; judul pendek dipakai apa adanya.
        part = title.rsplit(" - ", 1)[-1].strip() or title
        return part if len(part) <= 22 else part[:21] + "…"
    if p.get("window_class") in TASKBAR_CLASSES:
        return "Taskbar"
    proc = str(p.get("window_process") or "")
    return proc.rsplit(".", 1)[0] if proc else ""


def step_badges(step: Step, problem: str = "", error: str = "") -> list[tuple[str, str]]:
    """Badge kecil di baris step: (teks, jenis) dengan jenis normal/warn/error/muted."""
    p = step.params
    badges: list[tuple[str, str]] = []
    if error:
        short = error.split(":")[0].strip()
        badges.append((f"Error: {short[:40]}", "error"))
    if problem:
        badges.append((f"⚠ {problem[:48]}", "warn"))
    if not step.enabled:
        badges.append(("Nonaktif", "muted"))
    if "locator_order" in p:
        if p.get("uia_name") or p.get("uia_automation_id"):
            badges.append(("UIA", "normal"))
        if p.get("image"):
            badges.append(("Gambar", "normal"))
        target = _short_target(p)
        if target:
            badges.append((f"Target: {target}", "normal"))
    if step.type == "type_text":
        badges.append(("Clipboard" if p.get("use_clipboard") else "Text", "normal"))
    elif step.type in ("press_key", "hotkey"):
        badges.append(("Keyboard", "normal"))
    if step.delay_after_ms > 0:
        badges.append((f"Delay: {step.delay_after_ms} ms", "normal"))
    if step.retry > 0:
        badges.append((f"Ulang {step.retry}×", "normal"))
    if step.on_error == "skip":
        badges.append(("Lewati jika gagal", "muted"))
    elif step.on_error == "jalankan_blok":
        badges.append(("Blok error", "muted"))
    return badges


class StepTableModel(QAbstractTableModel):
    COL_ENABLED, COL_NO, COL_TYPE, COL_SUMMARY, COL_ACTIONS = range(5)
    HEADERS = ("Aktif", "No", "Jenis", "Keterangan", "Aksi")

    toggleRequested = Signal(int, bool)
    moveRequested = Signal(list, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.steps: list[Step] = []
        self.info: StructureInfo = analyze_structure([])
        self.run_states: dict[int, str] = {}  # baris -> mulai/berhasil/gagal/dilewati
        self.errors: dict[str, str] = {}      # id step -> pesan error run terakhir

    def set_errors(self, errors: dict[str, str]) -> None:
        self.errors = dict(errors)
        if self.steps:
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(self.steps) - 1, len(self.HEADERS) - 1))

    def set_run_state(self, row: int, state: str) -> None:
        if not 0 <= row < len(self.steps):
            return
        if state == "mulai":
            for r, s in list(self.run_states.items()):
                if s == "mulai":
                    self.run_states[r] = "berhasil"
                    self._row_changed(r)
        self.run_states[row] = state
        self._row_changed(row)

    def clear_run_states(self) -> None:
        rows = list(self.run_states)
        self.run_states.clear()
        for r in rows:
            self._row_changed(r)

    def _row_changed(self, row: int) -> None:
        if 0 <= row < len(self.steps):
            self.dataChanged.emit(self.index(row, 0), self.index(row, len(self.HEADERS) - 1))

    # ------------------------------------------------------------- isi model
    def set_steps(self, steps: list[Step], reset: bool) -> None:
        if reset:
            self.beginResetModel()
            self.run_states.clear()
            self.steps = steps
            self.info = analyze_structure(steps)
            self.endResetModel()
        else:
            self.steps = steps
            self.info = analyze_structure(steps)
            if steps:
                self.dataChanged.emit(self.index(0, 0),
                                      self.index(len(steps) - 1, len(self.HEADERS) - 1))

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802 (API Qt)
        return 0 if parent.isValid() else len(self.steps)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.steps):
            return None
        row, col = index.row(), index.column()
        step = self.steps[row]
        problem = self.info.problems.get(row)

        if role == Qt.ItemDataRole.DisplayRole:
            if col == self.COL_NO:
                mark = RUN_STATE_MARK.get(self.run_states.get(row, ""), "")
                return f"{mark}{row + 1}"
            if col == self.COL_TYPE:
                return ("⚠ " if problem else "") + type_label(step.type)
            if col == self.COL_SUMMARY:
                depth = self.info.depths[row] if row < len(self.info.depths) else 0
                return "│   " * depth + summarize(step)
            return None
        if role == Qt.ItemDataRole.CheckStateRole and col == self.COL_ENABLED:
            return Qt.CheckState.Checked if step.enabled else Qt.CheckState.Unchecked
        run_state = self.run_states.get(row, "")
        if role == Qt.ItemDataRole.ForegroundRole and not step.enabled:
            return QBrush(QColor(DISABLED_FG))
        if role == ROLE_RUN_STATE:
            return run_state
        if role == ROLE_BADGES:
            return step_badges(step, problem or "", self.errors.get(step.id, ""))
        if role == ROLE_ICON:
            st = get_step_type(step.type)
            return CATEGORY_ICONS.get(st.category if st else "", "?")
        if role == ROLE_FLAGS:
            return {"enabled": step.enabled, "problem": bool(problem),
                    "error": step.id in self.errors}
        if role == Qt.ItemDataRole.ToolTipRole:
            st = get_step_type(step.type)
            desc = st.description if st else "Jenis step tidak dikenal."
            return f"⚠ {problem}\n\n{desc}" if problem else desc
        if role == Qt.ItemDataRole.TextAlignmentRole and col == self.COL_NO:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled
        flags = (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                 | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled)
        if index.column() == self.COL_ENABLED:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:  # noqa: N802
        if (index.isValid() and index.column() == self.COL_ENABLED
                and role == Qt.ItemDataRole.CheckStateRole):
            checked = _check_state_value(value) == _check_state_value(Qt.CheckState.Checked)
            self.toggleRequested.emit(index.row(), checked)
            return True
        return False

    # ------------------------------------------------------------ drag & drop
    def supportedDropActions(self):  # noqa: N802
        return Qt.DropAction.MoveAction

    def supportedDragActions(self):  # noqa: N802
        return Qt.DropAction.MoveAction

    def mimeTypes(self):  # noqa: N802
        return [MIME_ROWS]

    def mimeData(self, indexes):  # noqa: N802
        rows = sorted({i.row() for i in indexes if i.isValid()})
        data = QMimeData()
        data.setData(MIME_ROWS, QByteArray(json.dumps(rows).encode("utf-8")))
        return data

    def dropMimeData(self, data, action, row, column, parent) -> bool:  # noqa: N802
        if action == Qt.DropAction.IgnoreAction:
            return True
        if not data.hasFormat(MIME_ROWS):
            return False
        try:
            rows = [int(r) for r in json.loads(bytes(data.data(MIME_ROWS).data()).decode("utf-8"))]
        except (ValueError, TypeError):
            return False
        if row < 0:
            row = parent.row() if parent.isValid() else len(self.steps)
        # Pindahkan setelah proses drop Qt selesai, supaya model tidak di-reset
        # di tengah event drop.
        QTimer.singleShot(0, lambda: self.moveRequested.emit(rows, row))
        return True


def _check_state_value(value: Any) -> int:
    if isinstance(value, Qt.CheckState):
        return value.value
    return int(value)


class SnapshotCommand(QUndoCommand):
    MERGE_ID = 4242

    def __init__(self, owner: "StepListWidget", text: str, before: Snapshot, after: Snapshot,
                 sel_before: SelectionState, sel_after: SelectionState, merge_key: str,
                 reload_editor: bool):
        super().__init__(text)
        self.owner = owner
        self.before, self.after = before, after
        self.sel_before, self.sel_after = sel_before, sel_after
        self.merge_key = merge_key
        self.reload_editor = reload_editor
        self._first = True

    def redo(self) -> None:
        notify = self.reload_editor or not self._first
        self._first = False
        self.owner._apply_snapshot(self.after, self.sel_after, notify)

    def undo(self) -> None:
        self.owner._apply_snapshot(self.before, self.sel_before, True)

    def id(self) -> int:
        return self.MERGE_ID if self.merge_key else -1

    def mergeWith(self, other: QUndoCommand) -> bool:  # noqa: N802
        if not isinstance(other, SnapshotCommand) or other.merge_key != self.merge_key:
            return False
        self.after = other.after
        self.sel_after = other.sel_after
        if self.after == self.before:
            self.setObsolete(True)
        return True


class StepListWidget(QWidget):
    currentStepChanged = Signal(object)   # Step | None (salinan)
    stepsChanged = Signal()               # isi daftar berubah (untuk status/dirty)
    editRequested = Signal()              # dobel klik baris / tombol ✎
    runStepRequested = Signal(int)        # tombol ▶ di baris
    wrapLoopRequested = Signal()          # "Jadikan pengulangan" untuk step terpilih

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(200)
        self._restoring = False
        self._locked = False
        self._last_current_id = ""

        self.model = StepTableModel(self)
        self.model.toggleRequested.connect(self.set_enabled)
        self.model.moveRequested.connect(self.move_rows_to)

        from app.ui.step_delegate import ROW_HEIGHT, StepRowDelegate

        self.view = QTableView()
        self.view.setObjectName("stepTable")
        self.view.setModel(self.model)
        self.delegate = StepRowDelegate(self.view)
        self.view.setItemDelegate(self.delegate)
        self.view.setShowGrid(False)
        self.view.setMouseTracking(True)
        self.delegate.runClicked.connect(self.runStepRequested)
        self.delegate.editClicked.connect(self._on_edit_clicked)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setDragEnabled(True)
        self.view.setAcceptDrops(True)
        self.view.setDropIndicatorShown(True)
        self.view.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.view.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.view.setDragDropOverwriteMode(False)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setAlternatingRowColors(False)
        self.view.setWordWrap(False)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        hh = self.view.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hh.setSectionResizeMode(StepTableModel.COL_ENABLED, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(StepTableModel.COL_NO, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(StepTableModel.COL_TYPE, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(StepTableModel.COL_SUMMARY, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(StepTableModel.COL_ACTIONS, QHeaderView.ResizeMode.Fixed)
        self.view.setColumnWidth(StepTableModel.COL_ENABLED, 62)
        self.view.setColumnWidth(StepTableModel.COL_NO, 42)
        self.view.setColumnWidth(StepTableModel.COL_TYPE, 150)
        self.view.setColumnWidth(StepTableModel.COL_ACTIONS, 78)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._show_context_menu)
        self.view.doubleClicked.connect(lambda _i: self.editRequested.emit())
        self.view.selectionModel().currentRowChanged.connect(self._on_current_row_changed)
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._update_buttons())

        self._build_actions()

        title = QLabel("Daftar step")
        title.setObjectName("panelTitle")
        self.add_btn = QToolButton()
        self.add_btn.setText("＋  Tambah step")
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_btn.setMenu(self.build_add_menu(self))
        bar = QHBoxLayout()
        bar.addWidget(title)
        bar.addStretch(1)
        bar.addWidget(self.add_btn)
        for act in (self.act_duplicate, self.act_delete, self.act_up, self.act_down,
                    self.act_toggle, self.act_wrap_loop):
            btn = QToolButton()
            btn.setDefaultAction(act)
            bar.addWidget(btn)

        self.empty_hint = QLabel("Pilih atau buat macro di panel kiri.")
        self.empty_hint.setObjectName("hint")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(bar)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.empty_hint)
        self.set_active(False)

    # ---------------------------------------------------------------- aksi
    def _build_actions(self) -> None:
        def make(text: str, tip: str, slot, shortcut=None) -> QAction:
            act = QAction(text, self)
            act.setToolTip(tip)
            act.triggered.connect(slot)
            if shortcut is not None:
                act.setShortcut(QKeySequence(shortcut))
                act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                self.view.addAction(act)
            return act

        self.act_duplicate = make("⧉  Duplikat", "Duplikat step terpilih (Ctrl+D)",
                                  self.duplicate_selected, "Ctrl+D")
        self.act_delete = make("🗑  Hapus", "Hapus step terpilih (Delete)",
                               self.delete_selected, QKeySequence.StandardKey.Delete)
        self.act_up = make("▲", "Naikkan step (Ctrl+↑)", lambda: self.move_selected(-1),
                           "Ctrl+Up")
        self.act_down = make("▼", "Turunkan step (Ctrl+↓)", lambda: self.move_selected(1),
                             "Ctrl+Down")
        self.act_toggle = make("⚙  Aktif/Nonaktif", "Aktifkan atau nonaktifkan step terpilih",
                               self.toggle_selected_enabled)
        self.act_wrap_loop = make("🔁  Jadikan pengulangan",
                                  "Ulangi step terpilih untuk tiap sel Excel (ke bawah/ke "
                                  "samping sampai sel kosong)", self.wrapLoopRequested.emit)

    def build_add_menu(self, parent: QWidget) -> QMenu:
        menu = QMenu("Tambah step", parent)
        for category in CATEGORIES:
            sub = menu.addMenu(category)
            for st in STEP_TYPE_LIST:
                if st.category != category:
                    continue
                act = sub.addAction(st.label)
                act.setToolTip(st.description)
                act.setStatusTip(st.description)
                act.triggered.connect(lambda _=False, t=st.type: self.add_step(t))
            sub.setToolTipsVisible(True)
        return menu

    def _on_edit_clicked(self, row: int) -> None:
        self.select_row(row)
        self.editRequested.emit()

    def _show_context_menu(self, pos) -> None:
        if not self.view.isEnabled():
            return
        menu = QMenu(self)
        menu.addMenu(self.build_add_menu(menu))
        menu.addSeparator()
        for act in (self.act_duplicate, self.act_delete, self.act_toggle):
            menu.addAction(act)
        menu.addAction(self.act_wrap_loop)
        menu.addSeparator()
        menu.addAction(self.act_up)
        menu.addAction(self.act_down)
        menu.exec(self.view.viewport().mapToGlobal(pos))

    def _update_buttons(self) -> None:
        editable = self.view.isEnabled() and not self._locked
        has_sel = bool(self.selected_rows()) and editable
        for act in (self.act_duplicate, self.act_delete, self.act_up, self.act_down,
                    self.act_toggle, self.act_wrap_loop):
            act.setEnabled(has_sel)
        self.add_btn.setEnabled(editable)

    def set_locked(self, locked: bool) -> None:
        """Kunci daftar step (tidak bisa diubah) selama rekam/playback."""
        self._locked = locked
        self.view.setDragEnabled(not locked)
        self.view.setAcceptDrops(not locked)
        self._update_buttons()

    @property
    def locked(self) -> bool:
        return self._locked

    # --------------------------------------------------------------- publik
    def set_active(self, active: bool) -> None:
        self.view.setEnabled(active)
        self.view.setVisible(active)
        self.empty_hint.setVisible(not active)
        self._update_buttons()

    def load_steps(self, steps: list[Step]) -> None:
        """Muat daftar step baru (misalnya saat ganti macro). Riwayat undo dikosongkan."""
        self._restoring = True
        try:
            self.model.set_steps([s.copy() for s in steps], reset=True)
        finally:
            self._restoring = False
        self.undo_stack.clear()
        self.undo_stack.setClean()
        self._last_current_id = ""
        if steps:
            self._select_ids((steps[0].id,), steps[0].id)
        self._emit_current(force=True)
        self._update_buttons()
        self.stepsChanged.emit()

    def steps(self) -> list[Step]:
        return [s.copy() for s in self.model.steps]

    def structure(self) -> StructureInfo:
        return self.model.info

    def selected_rows(self) -> list[int]:
        sm = self.view.selectionModel()
        return sorted(i.row() for i in sm.selectedRows())

    def current_row(self) -> int:
        idx = self.view.selectionModel().currentIndex()
        return idx.row() if idx.isValid() else -1

    def current_step(self) -> Step | None:
        row = self.current_row()
        if 0 <= row < len(self.model.steps):
            return self.model.steps[row].copy()
        return None

    def select_row(self, row: int) -> None:
        if 0 <= row < len(self.model.steps):
            sid = self.model.steps[row].id
            self._select_ids((sid,), sid)

    # ------------------------------------------------------------ mutasi
    def add_step(self, type_name: str) -> None:
        steps = self._working_copy()
        rows = self.selected_rows()
        insert_at = rows[-1] + 1 if rows else len(steps)
        step = new_step(type_name)
        new_items = [step]
        st = step.step_type
        if st is not None and st.opens_block:
            new_items.append(new_step("end"))
        steps[insert_at:insert_at] = new_items
        self._commit(f"Tambah step {type_label(type_name)}", steps, ((step.id,), step.id))

    def insert_steps(self, new_items: list[Step], row: int | None = None,
                     text: str = "Tambah step") -> None:
        steps = self._working_copy()
        insert_at = len(steps) if row is None else max(0, min(row, len(steps)))
        items = [s.copy() for s in new_items]
        steps[insert_at:insert_at] = items
        ids = tuple(s.id for s in items)
        self._commit(text, steps, (ids, ids[-1] if ids else ""))

    def wrap_check(self) -> str:
        """Pesan kenapa step terpilih tidak bisa dibungkus; "" jika bisa."""
        rows = self.selected_rows()
        if not rows:
            return "Pilih dulu step yang mau diulang."
        if rows != list(range(rows[0], rows[-1] + 1)):
            return "Pilih step yang berurutan (tanpa loncat)."
        steps = self.model.steps
        trial = steps[:rows[0]] + [new_step("excel_for_each_cell")] + steps[rows[0]:rows[-1] + 1] \
            + [new_step("end")] + steps[rows[-1] + 1:]
        before = analyze_structure(steps).problems
        after = analyze_structure(trial).problems
        inner = analyze_structure(steps[rows[0]:rows[-1] + 1]).problems
        if len(after) > len(before) or inner:
            return ("Pilihan memotong blok lain (Jika/Ulangi). Pilih seluruh blok beserta "
                    "'Akhir blok'-nya, atau hanya step di dalam satu blok.")
        return ""

    def wrap_selected(self, opener: Step, replacements: dict[str, Step] | None = None) -> bool:
        """Bungkus step terpilih (berurutan) dengan ``opener`` ... ``end``."""
        if self.wrap_check():
            return False
        rows = self.selected_rows()
        steps = self._working_copy()
        inner = steps[rows[0]:rows[-1] + 1]
        reps = replacements or {}
        inner = [reps[s.id].copy() if s.id in reps else s for s in inner]
        opener = opener.copy()
        end = new_step("end")
        steps[rows[0]:rows[-1] + 1] = [opener, *inner, end]
        self._commit("Jadikan pengulangan", steps, ((opener.id,), opener.id))
        return True

    def duplicate_selected(self) -> None:
        rows = self.selected_rows()
        if not rows:
            return
        steps = self._working_copy()
        copies = [steps[r].copy(new_identity=True) for r in rows]
        steps[rows[-1] + 1:rows[-1] + 1] = copies
        ids = tuple(s.id for s in copies)
        self._commit(f"Duplikat {len(copies)} step", steps, (ids, ids[0]))

    def delete_selected(self) -> None:
        rows = self.selected_rows()
        if not rows:
            return
        steps = self._working_copy()
        drop = set(rows)
        remaining = [s for i, s in enumerate(steps) if i not in drop]
        sel: SelectionState = ((), "")
        if remaining:
            nxt = remaining[min(rows[0], len(remaining) - 1)]
            sel = ((nxt.id,), nxt.id)
        self._commit(f"Hapus {len(rows)} step", remaining, sel)

    def move_selected(self, delta: int) -> None:
        rows = self.selected_rows()
        if not rows:
            return
        steps = self._working_copy()
        chosen = set(rows)
        if delta < 0:
            if rows[0] == 0:
                return
            for r in rows:
                steps[r - 1], steps[r] = steps[r], steps[r - 1]
        else:
            if rows[-1] == len(steps) - 1:
                return
            for r in reversed(rows):
                steps[r + 1], steps[r] = steps[r], steps[r + 1]
        ids = tuple(self.model.steps[r].id for r in sorted(chosen))
        cur = self.current_step()
        self._commit("Pindah step", steps, (ids, cur.id if cur else ids[0]))

    def move_rows_to(self, rows: list[int], target: int) -> None:
        steps = self._working_copy()
        rows = sorted({r for r in rows if 0 <= r < len(steps)})
        if not rows:
            return
        target = max(0, min(target, len(steps)))
        moving = [steps[r] for r in rows]
        chosen = set(rows)
        remaining = [s for i, s in enumerate(steps) if i not in chosen]
        insert_at = target - sum(1 for r in rows if r < target)
        result = remaining[:insert_at] + moving + remaining[insert_at:]
        ids = tuple(s.id for s in moving)
        self._commit("Pindah step", result, (ids, ids[0]))

    def set_enabled(self, row: int, enabled: bool) -> None:
        steps = self._working_copy()
        if not 0 <= row < len(steps) or steps[row].enabled == enabled:
            return
        steps[row].enabled = enabled
        word = "Aktifkan" if enabled else "Nonaktifkan"
        self._commit(f"{word} step {row + 1}", steps, self._selection_state())

    def toggle_selected_enabled(self) -> None:
        rows = self.selected_rows()
        if not rows:
            return
        steps = self._working_copy()
        target = not all(steps[r].enabled for r in rows)
        for r in rows:
            steps[r].enabled = target
        word = "Aktifkan" if target else "Nonaktifkan"
        self._commit(f"{word} {len(rows)} step", steps, self._selection_state())

    def update_step(self, step: Step, merge_key: str = "") -> None:
        """Ganti step dengan id yang sama (dipanggil dari editor)."""
        steps = self._working_copy()
        for i, s in enumerate(steps):
            if s.id == step.id:
                steps[i] = step.copy()
                break
        else:
            return
        self._commit("Ubah step", steps, self._selection_state(), merge_key=merge_key,
                     reload_editor=False)

    # ------------------------------------------------------------ internal
    def _working_copy(self) -> list[Step]:
        return [s.copy() for s in self.model.steps]

    def _snapshot(self) -> Snapshot:
        return [s.to_dict() for s in self.model.steps]

    def _selection_state(self) -> SelectionState:
        ids = tuple(self.model.steps[r].id for r in self.selected_rows())
        cur = self.current_row()
        cur_id = self.model.steps[cur].id if 0 <= cur < len(self.model.steps) else ""
        return ids, cur_id

    def _commit(self, text: str, new_steps: list[Step], sel_after: SelectionState,
                merge_key: str = "", reload_editor: bool = True) -> None:
        if self._locked:
            return
        before = self._snapshot()
        after = [s.to_dict() for s in new_steps]
        if before == after:
            return
        self.undo_stack.push(SnapshotCommand(self, text, before, after, self._selection_state(),
                                             sel_after, merge_key, reload_editor))

    def _apply_snapshot(self, snapshot: Snapshot, selection: SelectionState,
                        notify_editor: bool) -> None:
        steps = [Step.from_dict(d) for d in snapshot]
        same_ids = [s.id for s in steps] == [s.id for s in self.model.steps]
        self._restoring = True
        try:
            self.model.set_steps(steps, reset=not same_ids)
            if not same_ids or selection != self._selection_state():
                self._select_ids(*selection)
        finally:
            self._restoring = False
        self._emit_current(force=notify_editor)
        self._update_buttons()
        self.stepsChanged.emit()

    def _select_ids(self, ids: tuple[str, ...], current_id: str) -> None:
        sm = self.view.selectionModel()
        selection = QItemSelection()
        last_col = self.model.columnCount() - 1
        current_row = -1
        for row, step in enumerate(self.model.steps):
            if step.id in ids:
                selection.select(self.model.index(row, 0), self.model.index(row, last_col))
            if step.id == current_id:
                current_row = row
        sm.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if current_row >= 0:
            idx = self.model.index(current_row, StepTableModel.COL_SUMMARY)
            sm.setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.view.scrollTo(idx)
        else:
            sm.setCurrentIndex(QModelIndex(), QItemSelectionModel.SelectionFlag.NoUpdate)

    def _on_current_row_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if self._restoring:
            return
        self._emit_current(force=False)

    def _emit_current(self, force: bool) -> None:
        step = self.current_step()
        sid = step.id if step else ""
        if force or sid != self._last_current_id:
            self._last_current_id = sid
            self.currentStepChanged.emit(step)

