"""Jendela utama MacroFlow."""
from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

import psutil
from PySide6.QtCore import QByteArray, QStringListModel, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QColor, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QCompleter, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QMenuBar,
                               QMessageBox, QPushButton, QSizePolicy, QSplitter, QTabBar,
                               QTabWidget, QToolBar, QVBoxLayout, QWidget)

from app.core.player import RunOptions, RunResult
from app.core.schema import CATEGORY_CHOICES, Macro, Step, new_step
from app.storage import run_history
from app.storage.logger import get_logger
from app.storage.macro_repo import MacroRepoError, MacroRepository
from app.storage.settings import APP_NAME, AppPaths, AppSettings
from app.ui.dashboard import DashboardPage
from app.ui.flow_library import FlowLibraryPage
from app.ui.glass import Backdrop, GlassFrame, paint_window_backdrop, style_title_bar
from app.ui.log_panel import LogPanel
from app.ui.macro_list_delegate import (ROLE_CATEGORY, ROLE_ERROR, ROLE_FOLDER, ROLE_STATUS,
                                        ROLE_SUBTITLE, STATUS_TEXT, MacroItemDelegate,
                                        flow_subtitle, format_when)
from app.ui.macro_props import MacroPropertiesWidget
from app.ui.overlay_status import StatusOverlay
from app.ui.run_controller import STATE_LABELS, RunController
from app.ui.step_editor import StepEditor
from app.ui.step_list import StepListWidget
from app.ui.theme import (ACCENT, BG, GOLD, WARN_YELLOW, app_icon_path,
                          default_background_path)
from app.ui.wait_capture import WaitCapture

log = get_logger("ui")

SPEED_CHOICES = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0)
# Perkiraan waktu kerja satu step (cari target, gerak mouse, ketik) di luar jeda.
STEP_WORK_S = 0.3


def estimate_duration_s(steps: list[Step], speed: float) -> float:
    """Perkiraan kasar durasi run dari jeda, step tunggu, dan jumlah step aktif."""
    speed = min(3.0, max(0.5, float(speed or 1.0)))
    total = 0.0
    for s in steps:
        if not s.enabled:
            continue
        total += STEP_WORK_S + max(0, s.delay_after_ms) / 1000.0 / speed
        if s.type == "wait_seconds":
            try:
                total += max(0.0, float(s.params.get("seconds", 0)))
            except (TypeError, ValueError):
                pass
    return total


def format_seconds(value: float) -> str:
    if value < 60:
        return f"{value:.1f} s" if value < 10 else f"{value:.0f} s"
    minutes, seconds = divmod(int(round(value)), 60)
    return f"{minutes}m {seconds:02d}s"


class MainWindow(QMainWindow):
    def __init__(self, paths: AppPaths, settings: AppSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.paths = paths
        self.settings = settings
        self.repo = MacroRepository(paths.macros, paths.backups)
        self.current_folder: str | None = None
        self.macro: Macro | None = None
        self._props_dirty = False
        self.stats = run_history.RunStats()
        self._process = psutil.Process()
        self._run_started: float | None = None
        self._last_runtime_s: float | None = None
        self._run_meta: dict | None = None
        self._syncing_speed = False
        self._commands: dict[str, object] = {}
        self._title_styled = False
        self._entries: list = []

        self.setObjectName("mainWindow")
        self.setMinimumSize(1100, 680)
        self.resize(1440, 880)
        self.backdrop = Backdrop()
        self._load_backdrop()

        self.step_list = StepListWidget()
        self.editor = StepEditor()
        self.props = MacroPropertiesWidget()
        self.log_panel = LogPanel(paths.logs)
        self.dashboard = DashboardPage(paths.base)
        self.library = FlowLibraryPage(self.repo)
        self.overlay = StatusOverlay()
        self.controller = RunController(paths.logs, {
            "record": settings.get("hotkey_record"), "pause": settings.get("hotkey_pause"),
            "stop": settings.get("hotkey_stop"), "wait": settings.get("hotkey_wait"),
            "loop": settings.get("hotkey_loop") or "f7"},
            parent=self)
        self.wait_capture = WaitCapture(self._recording_macro_dir, parent_widget=None,
                                        parent=self)
        self._minimized_for_run = False
        self._run_folder: str | None = None
        self._loop_cell = None          # sel awal pengulangan (F7 pertama)
        self._loop_dialog_open = False

        self._build_actions()
        self._build_layout()
        self._build_header()
        self._build_toolbar()
        self._build_menu()
        self._connect()
        self._restore_window_state()

        self.refresh_macro_list()
        last = self.settings.get("last_macro")
        if last and self.repo.exists(last):
            self._select_folder_in_list(last)
        self._update_title()

        self.perf_timer = QTimer(self)
        self.perf_timer.setInterval(1000)
        self.perf_timer.timeout.connect(self._update_perf)
        self.perf_timer.start()
        self._update_perf()
        log.info("MacroFlow siap. Folder data: %s", paths.base)

    # ------------------------------------------------------------------ UI
    def _build_actions(self) -> None:
        def make(text: str, tip: str, slot=None, shortcut=None) -> QAction:
            act = QAction(text, self)
            act.setToolTip(tip)
            act.setStatusTip(tip)
            if slot is not None:
                act.triggered.connect(slot)
            if shortcut is not None:
                act.setShortcut(QKeySequence(shortcut))
            return act

        self.act_new = make("Flow baru", "Buat flow (macro) baru", self.new_macro,
                            QKeySequence.StandardKey.New)
        self.act_save = make("💾 Simpan", "Simpan macro (Ctrl+S)", self.save_current,
                             QKeySequence.StandardKey.Save)
        self.act_import = make("Import ZIP…", "Import macro dari file ZIP", self.import_macro)
        self.act_export = make("Export ZIP…", "Export macro terpilih ke file ZIP",
                               self.export_macro)
        self.act_quit = make("Keluar", "Tutup MacroFlow", self.close)

        # F9/F10/F12 sengaja TIDAK dipasang sebagai shortcut QAction: hotkey
        # global sudah menanganinya, dan shortcut ganda akan terpicu dua kali.
        self.act_record = make("● Rekam (F9)", "Mulai/stop merekam ke macro ini (F9)",
                               self.toggle_recording)
        self.act_stop = make("■ Stop", "Hentikan rekam/playback (F12 = stop darurat)",
                             lambda: self.controller.stop())
        self.act_play = make("▶ Play", "Jalankan macro dari awal (F5)", lambda: self.play(),
                             "F5")
        self.act_pause = make("❚❚ Jeda", "Jeda/lanjutkan rekam atau playback (F10)",
                              lambda: self.controller.toggle_pause())
        self.act_play_from = make("⤓ Dari step terpilih",
                                  "Jalankan mulai dari step yang dipilih", self.play_from_selected)
        self.act_play_step = make("⏵ Satu step", "Jalankan hanya step yang dipilih",
                                  self.play_selected_step)
        self.act_dry_run = make("🎭 Dry run", "Jalankan tanpa klik/ketik sungguhan: hanya "
                                "mencari target dan mencatat ke log")
        self.act_dry_run.setCheckable(True)
        self.act_dry_run.toggled.connect(self._on_dry_run_toggled)
        self.act_home = make("Beranda", "Buka halaman Beranda",
                             lambda: self.show_page(self.dashboard), "Ctrl+1")
        self.act_editor = make("Editor", "Buka Editor flow",
                               lambda: self.show_page(self.top_split), "Ctrl+2")
        self.act_library = make("Lihat semua flow tersimpan",
                                "Daftar semua flow yang sudah disimpan beserta isinya",
                                lambda: self.show_page(self.library), "Ctrl+3")
        self.act_demo = make("Buat macro demo Notepad…",
                             "Buat contoh macro yang membuka Notepad dan mengetik teks",
                             self.create_demo_macro)

        stack = self.step_list.undo_stack
        self.act_undo = stack.createUndoAction(self, "↩ Undo")
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_redo = stack.createRedoAction(self, "↪ Redo")
        self.act_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])

    def _build_header(self) -> None:
        """Baris atas: logo, menu, kotak cari di tengah, kecepatan, dan status."""
        header = QWidget()
        header.setObjectName("header")
        grid = QGridLayout(header)
        grid.setContentsMargins(14, 8, 14, 4)
        grid.setHorizontalSpacing(12)

        left = QHBoxLayout()
        left.setSpacing(8)
        logo = QLabel()
        icon = app_icon_path()
        if icon is not None:
            pix = QPixmap(str(icon))
            if not pix.isNull():
                dpr = self.devicePixelRatioF() or 1.0
                pix = pix.scaled(int(24 * dpr), int(24 * dpr),
                                 Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
                pix.setDevicePixelRatio(dpr)
                logo.setPixmap(pix)
        name = QLabel(APP_NAME)
        name.setObjectName("appName")
        self.menu_bar = QMenuBar()
        self.menu_bar.setObjectName("headerMenu")
        self.menu_bar.setNativeMenuBar(False)
        left.addWidget(logo)
        left.addWidget(name)
        left.addWidget(self.menu_bar)
        left.addStretch(1)

        self.command_box = QLineEdit()
        self.command_box.setObjectName("commandBox")
        self.command_box.setPlaceholderText("🔍  Cari macro atau perintah…  (Ctrl+K)")
        self.command_box.setClearButtonEnabled(True)
        self.command_box.setMinimumWidth(280)
        self.command_box.setMaximumWidth(460)
        self.command_model = QStringListModel(self)
        self.completer = QCompleter(self.command_model, self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer.setMaxVisibleItems(12)
        self.command_box.setCompleter(self.completer)
        self.completer.activated[str].connect(self.run_command)
        self.command_box.returnPressed.connect(
            lambda: self.run_command(self.command_box.text()))
        self.shortcut_command = QShortcut(QKeySequence("Ctrl+K"), self)
        self.shortcut_command.activated.connect(self._focus_command_box)

        right = QHBoxLayout()
        right.setSpacing(8)
        right.addStretch(1)
        speed_label = QLabel("Kecepatan")
        speed_label.setObjectName("speedLabel")
        self.speed_combo = QComboBox()
        self.speed_combo.setToolTip("Kecepatan playback: hanya memengaruhi jeda antar step")
        for value in SPEED_CHOICES:
            self.speed_combo.addItem(f"{value:g}x", value)
        self.speed_combo.setCurrentIndex(SPEED_CHOICES.index(1.0))
        self.speed_combo.currentIndexChanged.connect(self._on_speed_combo)
        self.status_pill = QLabel()
        self.status_pill.setObjectName("statusPill")
        right.addWidget(speed_label)
        right.addWidget(self.speed_combo)
        right.addSpacing(4)
        right.addWidget(self.status_pill)

        left_w, right_w = QWidget(), QWidget()
        left_w.setLayout(left)
        right_w.setLayout(right)
        for w in (left_w, right_w):
            w.setObjectName("header")
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        left.setContentsMargins(0, 0, 0, 0)
        right.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(left_w, 0, 0)
        grid.addWidget(self.command_box, 0, 1)
        grid.addWidget(right_w, 0, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 0)
        grid.setColumnStretch(2, 1)
        self.setMenuWidget(header)
        self.header = header

    def _build_toolbar(self) -> None:
        tb = QToolBar("Utama")
        tb.setObjectName("mainToolbar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        tb.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        tb.setContentsMargins(10, 0, 10, 0)
        tb.addAction(self.act_record)
        tb.addAction(self.act_play)
        tb.widgetForAction(self.act_record).setObjectName("tbRecord")
        tb.widgetForAction(self.act_play).setObjectName("tbPlay")
        tb.addSeparator()
        for act in (self.act_play_from, self.act_play_step, self.act_dry_run):
            tb.addAction(act)
        tb.addSeparator()
        tb.addAction(self.act_save)
        tb.addAction(self.act_undo)
        tb.addAction(self.act_redo)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
        self.toolbar = tb
        self._rebuild_commands()

    def _build_menu(self) -> None:
        mb = self.menu_bar
        m_file = mb.addMenu("&File")
        m_file.addAction(self.act_new)
        m_file.addAction(self.act_save)
        m_file.addSeparator()
        m_file.addAction(self.act_import)
        m_file.addAction(self.act_export)
        m_file.addSeparator()
        m_file.addAction(self.act_quit)

        m_edit = mb.addMenu("&Edit")
        m_edit.addAction(self.act_undo)
        m_edit.addAction(self.act_redo)
        m_edit.addSeparator()
        m_edit.addMenu(self.step_list.build_add_menu(m_edit))
        m_edit.addAction(self.step_list.act_duplicate)
        m_edit.addAction(self.step_list.act_delete)
        m_edit.addAction(self.step_list.act_toggle)

        m_flow = mb.addMenu("F&low")
        m_flow.addAction(self.act_library)
        m_flow.addSeparator()
        self.menu_open_flow = m_flow.addMenu("Buka flow")
        self.menu_run_flow = m_flow.addMenu("Jalankan flow")
        self.menu_open_flow.aboutToShow.connect(
            lambda: self._fill_flow_menu(self.menu_open_flow, self.open_flow))
        self.menu_run_flow.aboutToShow.connect(
            lambda: self._fill_flow_menu(self.menu_run_flow, self.play_flow))
        m_flow.addSeparator()
        m_flow.addAction(self.act_new)
        m_flow.addAction(self.act_import)
        act_macros = m_flow.addAction("Buka folder semua flow")
        act_macros.triggered.connect(lambda: self._open_path(self.paths.macros))

        m_run = mb.addMenu("&Jalankan")
        for act in (self.act_record, self.act_play, self.act_play_from, self.act_play_step,
                    self.act_pause, self.act_stop):
            m_run.addAction(act)
        m_run.addSeparator()
        m_run.addAction(self.act_dry_run)
        m_run.addSeparator()
        self.act_report = m_run.addAction("Buka laporan terakhir")
        self.act_report.setToolTip("Buka laporan HTML run terakhir (folder logs/laporan)")
        self.act_report.triggered.connect(self.open_latest_report)
        act_report_dir = m_run.addAction("Buka folder laporan")
        act_report_dir.triggered.connect(self.open_report_folder)
        m_run.addSeparator()
        m_run.addAction(self.act_demo)

        m_view = mb.addMenu("&Tampilan")
        m_view.addAction(self.act_home)
        m_view.addAction(self.act_editor)
        m_view.addAction(self.act_library)
        m_view.addSeparator()
        act_bg = m_view.addAction("Ganti gambar latar…")
        act_bg.triggered.connect(self.choose_background)
        act_bg_default = m_view.addAction("Pakai gambar latar bawaan")
        act_bg_default.triggered.connect(lambda: self.set_background(""))

        m_help = mb.addMenu("&Bantuan")
        guide = m_help.addAction("Panduan pengguna")
        guide.triggered.connect(self._open_guide)
        about = m_help.addAction("Tentang MacroFlow")
        about.triggered.connect(self._show_about)

    def _fill_flow_menu(self, menu: QMenu, handler) -> None:
        menu.clear()
        entries = [e for e in self._entries if not e.error]
        if not entries:
            act = menu.addAction("(belum ada flow tersimpan)")
            act.setEnabled(False)
            return
        ready = not self.controller.busy
        for entry in entries:
            act = menu.addAction(f"{entry.name}   ·   {entry.step_count} langkah")
            act.setEnabled(ready)
            act.triggered.connect(lambda _c=False, f=entry.folder: handler(f))

    def _build_sidebar(self) -> QFrame:
        side = GlassFrame("panel")
        side.setMinimumWidth(260)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(10)

        title = QLabel("Daftar Flow")
        title.setObjectName("panelTitle")
        self.flow_count = QLabel("0")
        self.flow_count.setObjectName("countBadge")
        self.btn_add_macro = QPushButton("＋  Flow Baru")
        self.btn_add_macro.setObjectName("btnSmall")
        self.btn_add_macro.setToolTip("Buat flow (macro) baru")
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(title)
        head.addWidget(self.flow_count)
        head.addStretch(1)
        head.addWidget(self.btn_add_macro)

        self.macro_search = QLineEdit()
        self.macro_search.setObjectName("searchBox")
        self.macro_search.setPlaceholderText("🔍  Cari flow…")
        self.macro_search.setClearButtonEnabled(True)

        self.category_tabs = QTabBar()
        self.category_tabs.setObjectName("segTabs")
        self.category_tabs.setExpanding(False)
        self.category_tabs.setUsesScrollButtons(False)
        self.category_tabs.setDrawBase(False)
        self.category_tabs.addTab("Semua")
        self.category_tabs.setTabData(0, "")
        for value, text in CATEGORY_CHOICES:
            i = self.category_tabs.addTab(text)
            self.category_tabs.setTabData(i, value)

        self.macro_list = QListWidget()
        self.macro_list.setObjectName("macroList")
        self.macro_delegate = MacroItemDelegate(self.macro_list)
        self.macro_list.setItemDelegate(self.macro_delegate)
        self.macro_list.setMouseTracking(True)
        self.macro_list.setSpacing(1)
        self.macro_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.macro_list.viewport().setAutoFillBackground(False)
        self.macro_list.setToolTip("Klik: pilih flow · Klik dua kali: buka di Editor · "
                                   "▶: jalankan · Klik kanan: menu")
        self.macro_empty = QLabel("Tidak ada flow yang cocok.")
        self.macro_empty.setObjectName("hint")
        self.macro_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.macro_empty.setWordWrap(True)
        self.macro_empty.hide()

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: rgba(255, 255, 255, 30);")

        self.nav_home = QPushButton("🏠   Beranda")
        self.nav_editor = QPushButton("📝   Buka Editor")
        self.nav_library = QPushButton("📚   Flow tersimpan")
        self.nav_reports = QPushButton("📂   Buka folder laporan")
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for btn in (self.nav_home, self.nav_editor, self.nav_library, self.nav_reports):
            btn.setObjectName("navButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        for btn in (self.nav_home, self.nav_editor, self.nav_library):
            btn.setCheckable(True)
            self.nav_group.addButton(btn)
        self.nav_home.setToolTip("Halaman Beranda (Ctrl+1)")
        self.nav_editor.setToolTip("Editor langkah flow (Ctrl+2)")
        self.nav_library.setToolTip("Lihat semua flow tersimpan beserta isinya (Ctrl+3)")

        lay.addLayout(head)
        lay.addWidget(self.macro_search)
        lay.addWidget(self.category_tabs)
        lay.addWidget(self.macro_list, 1)
        lay.addWidget(self.macro_empty)
        lay.addWidget(line)
        for btn in (self.nav_home, self.nav_editor, self.nav_library, self.nav_reports):
            lay.addWidget(btn)
        return side

    def _build_center_panel(self) -> QFrame:
        center = GlassFrame("panel")
        lay = QVBoxLayout(center)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        self.chip_steps = self._make_chip("Step aktif dari total step")
        self.chip_estimate = self._make_chip("Perkiraan durasi satu run penuh")
        self.chip_rate = self._make_chip("Persentase run penuh yang berhasil "
                                         "(dry run, satu step, dan mulai dari tengah "
                                         "tidak dihitung)")
        self.chip_last = self._make_chip("Run terakhir macro ini")
        chips = QHBoxLayout()
        chips.setSpacing(6)
        for chip in (self.chip_steps, self.chip_estimate, self.chip_rate, self.chip_last):
            chips.addWidget(chip)
        chips.addStretch(1)
        lay.addLayout(chips)
        lay.addWidget(self.step_list, 1)
        return center

    @staticmethod
    def _make_chip(tip: str) -> QLabel:
        chip = QLabel()
        chip.setObjectName("chip")
        chip.setToolTip(tip)
        return chip

    @staticmethod
    def _set_tone(widget: QWidget, prop: str, value: str) -> None:
        if widget.property(prop) == value:
            return
        widget.setProperty(prop, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _build_layout(self) -> None:
        self.sidebar = self._build_sidebar()
        center = self._build_center_panel()

        right = GlassFrame("panel")
        right.setMinimumWidth(330)
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(12, 12, 12, 12)
        self.right_tabs = QTabWidget()
        self.right_tabs.setObjectName("sideTabs")
        self.right_tabs.addTab(self.editor, "Step")
        self.right_tabs.addTab(self.props, "Macro")
        self.right_tabs.addTab(self.props.var_panel, "Variabel")
        right_lay.addWidget(self.right_tabs)

        self.top_split = QSplitter(Qt.Orientation.Horizontal)
        self.top_split.addWidget(center)
        self.top_split.addWidget(right)
        self.top_split.setStretchFactor(0, 1)
        self.top_split.setStretchFactor(1, 0)
        self.top_split.setSizes([720, 470])
        self.top_split.setChildrenCollapsible(False)

        # Halaman: Beranda, Editor, Flow tersimpan. Tab bar disembunyikan;
        # pindah halaman lewat navigasi sidebar atau menu Tampilan.
        self.tabs = QTabWidget()
        self.tabs.setObjectName("mainTabs")
        self.tabs.addTab(self.dashboard, "Beranda")
        self.tabs.addTab(self.top_split, "Editor")
        self.tabs.addTab(self.library, "Flow Tersimpan")
        self.tabs.tabBar().hide()
        self.tabs.setDocumentMode(True)

        self.main_split = QSplitter(Qt.Orientation.Vertical)
        self.main_split.addWidget(self.tabs)
        self.main_split.addWidget(self.log_panel)
        self.main_split.setStretchFactor(0, 1)
        self.main_split.setSizes([660, 190])

        self.body_split = QSplitter(Qt.Orientation.Horizontal)
        self.body_split.addWidget(self.sidebar)
        self.body_split.addWidget(self.main_split)
        self.body_split.setStretchFactor(0, 0)
        self.body_split.setStretchFactor(1, 1)
        self.body_split.setSizes([290, 1130])
        self.body_split.setChildrenCollapsible(False)

        central = QWidget()
        central.setObjectName("central")
        central_lay = QVBoxLayout(central)
        central_lay.setContentsMargins(14, 2, 14, 8)
        central_lay.addWidget(self.body_split)
        self.setCentralWidget(central)

        self.ready_label = QLabel("")
        self.status_label = QLabel("")
        self.perf_label = QLabel("")
        self.statusBar().addWidget(self.ready_label, 1)
        self.statusBar().addPermanentWidget(self.status_label)
        self.statusBar().addPermanentWidget(self.perf_label)
        self.statusBar().setSizeGripEnabled(False)

    def _connect(self) -> None:
        self.macro_list.currentItemChanged.connect(self._on_macro_item_changed)
        self.macro_list.customContextMenuRequested.connect(self._show_macro_menu)
        self.macro_list.itemDoubleClicked.connect(
            lambda item: self.open_flow(item.data(ROLE_FOLDER)))
        self.macro_delegate.playClicked.connect(self.play_flow)
        self.category_tabs.currentChanged.connect(lambda _i: self._apply_macro_filter())
        self.macro_search.textChanged.connect(lambda _t: self._apply_macro_filter())
        self.btn_add_macro.clicked.connect(self.new_macro)

        self.nav_home.clicked.connect(lambda: self.show_page(self.dashboard))
        self.nav_editor.clicked.connect(lambda: self.show_page(self.top_split))
        self.nav_library.clicked.connect(lambda: self.show_page(self.library))
        self.nav_reports.clicked.connect(self.open_report_folder)
        self.tabs.currentChanged.connect(self._on_page_changed)
        self._on_page_changed(self.tabs.currentIndex())

        lib = self.library
        lib.openRequested.connect(self.open_flow)
        lib.playRequested.connect(self.play_flow)
        lib.actionRequested.connect(self._on_library_action)
        lib.newRequested.connect(self.new_macro)
        lib.importRequested.connect(self.import_macro)
        lib.macrosFolderRequested.connect(lambda: self._open_path(self.paths.macros))
        # Nama lama tombol kelola macro (dipakai di tempat lain & tes).
        self.btn_new = lib.btn_new
        self.btn_import = lib.btn_import
        self.btn_dup = lib.btn_dup
        self.btn_rename = lib.btn_rename
        self.btn_delete = lib.btn_delete
        self.btn_export = lib.btn_export
        self.btn_folder = lib.btn_folder

        self.step_list.currentStepChanged.connect(self._on_current_step_changed)
        self.step_list.stepsChanged.connect(self._on_steps_changed)
        self.step_list.editRequested.connect(lambda: self.right_tabs.setCurrentWidget(self.editor))
        self.step_list.runStepRequested.connect(self.play_step_at)
        self.step_list.undo_stack.cleanChanged.connect(lambda _c: self._update_title())
        self.editor.stepEdited.connect(self.step_list.update_step)
        self.editor.set_default_window_provider(
            lambda: self.macro.target_window if self.macro is not None else {})
        self.props.changed.connect(self._on_props_changed)
        self.props.speed.valueChanged.connect(self._sync_speed_combo)

        c = self.controller
        c.stateChanged.connect(self._on_state_changed)
        c.countdown.connect(self._on_countdown)
        c.stepState.connect(self._on_step_state)
        c.runFinished.connect(self._on_run_finished)
        c.recordFinished.connect(self._on_record_finished)
        c.recordCount.connect(self._on_record_count)
        c.hotkeyPressed.connect(self.dashboard.flash_hotkey)
        c.recordHotkey.connect(self.start_recording)
        c.waitHotkey.connect(self.capture_wait_step)
        c.loopHotkey.connect(self.mark_loop)
        self.step_list.wrapLoopRequested.connect(self.wrap_selected_in_loop)
        self.wait_capture.stepReady.connect(self._on_wait_step_ready)
        self.wait_capture.finished.connect(self._on_wait_capture_finished)

        d = self.dashboard
        d.recordRequested.connect(self.toggle_recording)
        d.playRequested.connect(lambda: self.play())
        d.pauseRequested.connect(c.toggle_pause)
        d.stopRequested.connect(lambda: c.stop())
        d.openEditorRequested.connect(lambda: self.show_page(self.top_split))
        d.newMacroRequested.connect(self.new_macro)
        d.demoRequested.connect(self.create_demo_macro)
        d.dryRunToggled.connect(self.act_dry_run.setChecked)
        d.reportRequested.connect(self.open_latest_report)
        self._on_state_changed("siap")

    # ------------------------------------------------------------ halaman
    def show_page(self, page: QWidget) -> None:
        self.tabs.setCurrentWidget(page)

    def _on_page_changed(self, _index: int) -> None:
        page = self.tabs.currentWidget()
        for btn, target in ((self.nav_home, self.dashboard), (self.nav_editor, self.top_split),
                            (self.nav_library, self.library)):
            if target is page:
                btn.setChecked(True)
        if page is self.library:
            self.library.select_folder(self.current_folder)

    def open_flow(self, folder: str | None) -> bool:
        """Pilih flow lalu tampilkan di Editor. False jika batal/tidak ada."""
        if not folder or self.controller.busy:
            return False
        self._reveal_folder(folder)
        if self.current_folder != folder:
            return False
        self.show_page(self.top_split)
        return True

    def play_flow(self, folder: str | None) -> None:
        """Tombol ▶ di kartu flow / menu Flow: pilih flow itu lalu jalankan."""
        if not folder or self.controller.busy:
            return
        self._reveal_folder(folder)
        if self.current_folder == folder:
            self.play()

    def _on_library_action(self, name: str, folder: str) -> None:
        if self.controller.busy and name != "folder":
            return
        if name == "folder":
            self._open_path(self.repo.folder_path(folder))
            return
        self._reveal_folder(folder)
        if self._selected_folder() != folder:
            return   # pindah flow dibatalkan (perubahan belum disimpan)
        {"duplikat": self.duplicate_macro, "ganti_nama": self.rename_macro,
         "hapus": self.delete_macro, "export": self.export_macro}[name]()

    # --------------------------------------------------------- gambar latar
    def _load_backdrop(self) -> None:
        custom = str(self.settings.get("background_image") or "")
        path = Path(custom) if custom and Path(custom).is_file() else default_background_path()
        if not self.backdrop.load(path) and path is not None:
            log.warning("Gambar latar tidak bisa dibuka: %s", path)
        self.backdrop.resize(self.size())
        self.update()

    def choose_background(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Pilih gambar latar", str(Path.home() / "Pictures"),
            "Gambar (*.jpg *.jpeg *.png *.bmp *.webp)")
        if path:
            self.set_background(path)

    def set_background(self, path: str) -> None:
        self.settings.set("background_image", path)
        self._load_backdrop()
        if path and self.backdrop.path is not None and str(self.backdrop.path) != path:
            QMessageBox.warning(self, "Gambar tidak bisa dipakai",
                                "File itu tidak bisa dibuka sebagai gambar. "
                                "Latar bawaan dipakai.")
            self.settings.set("background_image", "")
        try:
            self.settings.save()
        except OSError as exc:
            log.warning("Pengaturan tidak tersimpan: %s", exc)

    def paintEvent(self, event) -> None:  # noqa: N802 (API Qt)
        paint_window_backdrop(self, self.backdrop, QColor(BG))

    def resizeEvent(self, event) -> None:  # noqa: N802
        self.backdrop.resize(self.size())
        super().resizeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._title_styled:
            self._title_styled = True
            style_title_bar(self)

    def _open_guide(self) -> None:
        for path in (self.paths.base / "docs" / "PANDUAN.md",
                     self.paths.base / "PANDUAN.md"):
            if path.is_file():
                self._open_path(path)
                return
        QMessageBox.information(self, "Panduan", "File panduan (docs/PANDUAN.md) tidak ditemukan.")

    # ---------------------------------------------------------- state jendela
    def _restore_window_state(self) -> None:
        for key, fn in (("window_geometry", self.restoreGeometry),
                        ("window_state", self.restoreState),
                        ("splitter_main", self.main_split.restoreState),
                        ("splitter_body", self.body_split.restoreState),
                        ("splitter_editor", self.top_split.restoreState)):
            value = self.settings.get(key)
            if value:
                fn(QByteArray.fromBase64(value.encode("ascii")))

    def _save_window_state(self) -> None:
        def enc(data: QByteArray) -> str:
            return bytes(data.toBase64().data()).decode("ascii")

        self.settings.set("window_geometry", enc(self.saveGeometry()))
        self.settings.set("window_state", enc(self.saveState()))
        self.settings.set("splitter_main", enc(self.main_split.saveState()))
        self.settings.set("splitter_body", enc(self.body_split.saveState()))
        self.settings.set("splitter_editor", enc(self.top_split.saveState()))
        self.settings.set("last_macro", self.current_folder or "")
        try:
            self.settings.save()
        except OSError as exc:
            log.warning("Pengaturan tidak tersimpan: %s", exc)

    # ---------------------------------------------------- pencarian perintah
    def _focus_command_box(self) -> None:
        self.command_box.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.command_box.selectAll()

    def _rebuild_commands(self) -> None:
        commands: dict[str, object] = {}
        for act in (self.act_record, self.act_play, self.act_play_from, self.act_play_step,
                    self.act_stop, self.act_pause, self.act_save, self.act_new,
                    self.act_import, self.act_export, self.act_demo, self.act_dry_run):
            label = act.text().replace("&", "")
            label = label.lstrip("●■▶❚⤓⏵🎭💾 ").strip()
            commands[f"Perintah: {label}"] = act
        commands["Perintah: Buka Beranda"] = self.act_home
        commands["Perintah: Buka Editor"] = self.act_editor
        commands["Perintah: Lihat semua flow tersimpan"] = self.act_library
        commands["Perintah: Ganti gambar latar"] = self.choose_background
        commands["Perintah: Export log"] = self.log_panel.export_log
        for i in range(self.macro_list.count()):
            item = self.macro_list.item(i)
            commands[f"Macro: {item.text()}"] = item.data(ROLE_FOLDER)
        self._commands = commands
        self.command_model.setStringList(list(commands))

    def run_command(self, text: str) -> bool:
        """Jalankan perintah atau buka macro dari kotak pencarian. True jika ada yang cocok."""
        text = text.strip()
        if not text:
            return False
        target = self._commands.get(text)
        if target is None:
            low = text.lower()
            matches = [k for k in self._commands if low in k.lower()]
            if len(matches) != 1:
                if matches:
                    self.completer.complete()
                else:
                    self.statusBar().showMessage(f"Tidak ada macro/perintah '{text}'.", 4000)
                return False
            target = self._commands[matches[0]]
        QTimer.singleShot(0, self.command_box.clear)
        if isinstance(target, QAction):
            if not target.isEnabled():
                self.statusBar().showMessage("Perintah itu tidak bisa dipakai sekarang.", 4000)
                return False
            target.trigger()
        elif isinstance(target, str):
            self.category_tabs.setCurrentIndex(0)
            self.macro_search.clear()
            self.open_flow(target)
        else:
            target()  # type: ignore[operator]
        return True

    # ---------------------------------------------------------- daftar macro
    def refresh_macro_list(self) -> None:
        self.macro_list.blockSignals(True)
        try:
            self.macro_list.clear()
            self._entries = self.repo.list()
            for entry in self._entries:
                item = QListWidgetItem(entry.name)
                item.setData(ROLE_FOLDER, entry.folder)
                category = entry.category
                if entry.folder == self.current_folder and self.macro is not None:
                    category = self.macro.category
                item.setData(ROLE_CATEGORY, category)
                if entry.error:
                    item.setData(ROLE_ERROR, "File macro rusak")
                    item.setToolTip(entry.error)
                else:
                    item.setData(ROLE_STATUS, entry.last_status)
                    item.setData(ROLE_SUBTITLE, flow_subtitle(
                        entry.step_count, entry.last_time, entry.modified))
                    tip = entry.description or "(tanpa deskripsi)"
                    status = STATUS_TEXT.get(entry.last_status, entry.last_status)
                    when = format_when(entry.last_time)
                    item.setToolTip(f"{tip}\n{entry.step_count} langkah · {status}"
                                    + (f" ({when})" if when else ""))
                self.macro_list.addItem(item)
                if entry.folder == self.current_folder:
                    self.macro_list.setCurrentItem(item)
        finally:
            self.macro_list.blockSignals(False)
        self.flow_count.setText(str(len(self._entries)))
        self.library.set_entries(self._entries, self.current_folder)
        self._apply_macro_filter()
        self._update_macro_buttons()
        if hasattr(self, "command_model"):
            self._rebuild_commands()

    def _apply_macro_filter(self) -> None:
        category = self.category_tabs.tabData(self.category_tabs.currentIndex()) or ""
        text = self.macro_search.text().strip().lower()
        visible = 0
        for i in range(self.macro_list.count()):
            item = self.macro_list.item(i)
            hide = bool(category and item.data(ROLE_CATEGORY) != category) \
                or bool(text and text not in item.text().lower())
            item.setHidden(hide)
            visible += not hide
        self.macro_empty.setVisible(visible == 0)
        self.macro_empty.setText("Belum ada flow. Klik ＋ Flow Baru atau ● Rekam."
                                 if self.macro_list.count() == 0
                                 else "Tidak ada flow yang cocok.")

    def visible_macro_names(self) -> list[str]:
        return [self.macro_list.item(i).text() for i in range(self.macro_list.count())
                if not self.macro_list.item(i).isHidden()]

    def _select_folder_in_list(self, folder: str) -> None:
        for i in range(self.macro_list.count()):
            item = self.macro_list.item(i)
            if item.data(ROLE_FOLDER) == folder:
                self.macro_list.setCurrentItem(item)
                return

    def _item_for_folder(self, folder: str | None) -> QListWidgetItem | None:
        for i in range(self.macro_list.count()):
            item = self.macro_list.item(i)
            if item.data(ROLE_FOLDER) == folder:
                return item
        return None

    def _selected_folder(self) -> str | None:
        item = self.macro_list.currentItem()
        return item.data(ROLE_FOLDER) if item else None

    def _update_macro_buttons(self) -> None:
        has = self._selected_folder() is not None
        self.act_export.setEnabled(has and not self.controller.busy)
        self.act_save.setEnabled(self.macro is not None)

    def _show_macro_menu(self, pos) -> None:
        item = self.macro_list.itemAt(pos)
        if item is None or self.controller.busy:
            return
        self.macro_list.setCurrentItem(item)
        if self._selected_folder() != item.data(ROLE_FOLDER):
            return  # pindah macro dibatalkan
        folder = item.data(ROLE_FOLDER)
        menu = QMenu(self)
        m_cat = menu.addMenu("Kategori")
        current = item.data(ROLE_CATEGORY)
        for value, text in CATEGORY_CHOICES:
            act = m_cat.addAction(text)
            act.setCheckable(True)
            act.setChecked(value == current)
            act.triggered.connect(lambda _c=False, v=value: self.set_macro_category(folder, v))
        menu.addSeparator()
        menu.addAction("Ganti nama…", self.rename_macro)
        menu.addAction("Duplikat", self.duplicate_macro)
        menu.addAction("Export ZIP…", self.export_macro)
        menu.addAction("Buka folder", self.open_macro_folder)
        menu.addSeparator()
        menu.addAction("Hapus…", self.delete_macro)
        menu.exec(self.macro_list.viewport().mapToGlobal(pos))

    def set_macro_category(self, folder: str, category: str) -> bool:
        if category not in dict(CATEGORY_CHOICES):
            return False
        if folder == self.current_folder and self.macro is not None:
            # Lewat panel properti supaya tercatat sebagai perubahan yang perlu disimpan.
            idx = self.props.category.findData(category)
            self.props.category.setCurrentIndex(idx)
            return True
        try:
            macro = self.repo.load(folder)
            macro.category = category
            self.repo.save(macro, folder)
        except MacroRepoError as exc:
            QMessageBox.warning(self, "Gagal mengubah kategori", str(exc))
            return False
        self.refresh_macro_list()
        return True

    def _on_macro_item_changed(self, current: QListWidgetItem | None,
                               _previous: QListWidgetItem | None) -> None:
        folder = current.data(ROLE_FOLDER) if current else None
        if folder == self.current_folder:
            self._update_macro_buttons()
            return
        if not self._confirm_discard():
            self.macro_list.blockSignals(True)
            if self.current_folder:
                self._select_folder_in_list(self.current_folder)
            else:
                self.macro_list.setCurrentItem(None)
            self.macro_list.blockSignals(False)
            return
        if folder is None:
            self._show_macro(None, None)
        else:
            self.load_macro(folder)
        self._update_macro_buttons()

    def load_macro(self, folder: str) -> bool:
        try:
            macro = self.repo.load(folder)
        except MacroRepoError as exc:
            log.error("Gagal memuat macro '%s': %s", folder, exc)
            QMessageBox.warning(self, "Macro tidak bisa dibuka", str(exc))
            self._show_macro(None, None)
            return False
        self._show_macro(folder, macro)
        log.info("Macro '%s' dibuka (%d step).", macro.name, len(macro.steps))
        return True

    def _show_macro(self, folder: str | None, macro: Macro | None) -> None:
        self.current_folder = folder
        self.macro = macro
        self._props_dirty = False
        self.editor.set_macro_dir(self.repo.folder_path(folder) if folder else None)
        self.props.set_macro(macro)
        self._sync_speed_combo(float(macro.settings.get("speed", 1.0)) if macro else 1.0)
        self.step_list.set_active(macro is not None)
        self.step_list.load_steps(macro.steps if macro else [])
        if macro is None:
            self.editor.set_step(None)
        self._load_stats()
        self.settings.set("last_macro", folder or "")
        self._update_macro_buttons()
        self._update_title()

    # --------------------------------------------------------- statistik run
    def _load_stats(self) -> None:
        if self.current_folder is None:
            self.stats = run_history.RunStats()
            self.step_list.model.set_errors({})
        else:
            self.stats = run_history.load_stats(self.repo.folder_path(self.current_folder))
            errors = {}
            if self.stats.last_failed_step_id:
                errors[self.stats.last_failed_step_id] = self.stats.last_failed_message
            self.step_list.model.set_errors(errors)
        self._refresh_chips()

    def _refresh_chips(self) -> None:
        steps = self.step_list.model.steps if self.macro is not None else []
        active = sum(1 for s in steps if s.enabled)
        self.chip_steps.setText(f"●  {active} Step Aktif"
                                + (f" / {len(steps)}" if active != len(steps) else ""))
        speed = float(self._macro_setting("speed", 1.0))
        if self.stats.avg_success_duration_s > 0:
            est = self.stats.avg_success_duration_s
            self.chip_estimate.setToolTip("Rata-rata 5 run penuh terakhir yang berhasil")
        else:
            est = estimate_duration_s(steps, speed)
            self.chip_estimate.setToolTip("Perkiraan dari jeda dan step tunggu "
                                          "(belum ada run penuh yang berhasil)")
        self.chip_estimate.setText(f"⏱  Estimasi ~{format_seconds(est)}" if steps
                                   else "⏱  Estimasi -")
        rate = self.stats.success_rate
        if rate is None:
            self.chip_rate.setText("✓  Success Rate -")
            self._set_tone(self.chip_rate, "tone", "")
        else:
            self.chip_rate.setText(f"✓  Success Rate {rate * 100:.0f}%  ({self.stats.success}"
                                   f"/{self.stats.total})")
            self._set_tone(self.chip_rate, "tone",
                           "good" if rate >= 0.8 else "bad" if rate < 0.5 else "")
        if self.stats.last_status:
            when = format_when(self.stats.last_time)
            status = STATUS_TEXT.get(self.stats.last_status, self.stats.last_status)
            self.chip_last.setText(f"🕑  Terakhir: {when} · {status}")
            self._set_tone(self.chip_last, "tone",
                           {"berhasil": "good", "gagal": "bad"}.get(self.stats.last_status, ""))
        else:
            self.chip_last.setText("🕑  Belum pernah dijalankan")
            self._set_tone(self.chip_last, "tone", "")

    def _record_run(self, result: RunResult) -> None:
        meta = self._run_meta
        self._run_meta = None
        if meta is None or self._run_folder is None or not self.repo.exists(self._run_folder):
            return
        ids: list[str] = meta["ids"]
        failed_id = ids[result.failed_index] if 0 <= result.failed_index < len(ids) else ""
        record = run_history.make_record(result, failed_id, meta["dry_run"],
                                         meta["single_step"], meta["partial"])
        run_history.append(self.repo.folder_path(self._run_folder), record)
        if self._run_folder == self.current_folder:
            if result.status == "gagal" and failed_id:
                self.step_list.model.set_errors({failed_id: result.message})
            elif result.status == "berhasil":
                self.step_list.model.set_errors({})
            self.stats = run_history.load_stats(self.repo.folder_path(self._run_folder))
            self._refresh_chips()
        self.refresh_macro_list()

    # ----------------------------------------------------------------- dirty
    def is_dirty(self) -> bool:
        return self.macro is not None and (
            not self.step_list.undo_stack.isClean() or self._props_dirty)

    def _confirm_discard(self) -> bool:
        """True jika boleh lanjut (sudah disimpan / dibuang). False jika batal."""
        if not self.is_dirty():
            return True
        assert self.macro is not None
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Perubahan belum disimpan")
        box.setText(f"Macro '{self.macro.name}' punya perubahan yang belum disimpan.")
        box.setInformativeText("Simpan perubahan sekarang?")
        save = box.addButton("Simpan", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("Jangan simpan", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Batal", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save:
            return self.save_current()
        return clicked is discard

    def _mark_clean(self) -> None:
        """Anggap perubahan yang ada sudah ditangani (disimpan atau sengaja dibuang)."""
        self._props_dirty = False
        self.step_list.undo_stack.setClean()

    def _on_props_changed(self) -> None:
        self._props_dirty = True
        item = self._item_for_folder(self.current_folder)
        if item is not None and self.macro is not None \
                and item.data(ROLE_CATEGORY) != self.macro.category:
            item.setData(ROLE_CATEGORY, self.macro.category)
            self._apply_macro_filter()
        self._refresh_chips()
        self._update_title()

    def _update_title(self) -> None:
        if self.macro is None:
            self.setWindowTitle(APP_NAME)
        else:
            mark = " *" if self.is_dirty() else ""
            self.setWindowTitle(f"{self.macro.name}{mark} — {APP_NAME}")
        self._update_status()

    def _update_status(self) -> None:
        state = getattr(self.controller, "state", "siap")
        head = "Ready" if state == "siap" else STATE_LABELS.get(state, state).lstrip("●▶❚ ")
        active = f"{self.macro.name} aktif" if self.macro is not None else "Belum ada flow dipilih"
        self.ready_label.setText(f"{head}  •  {active}")
        if self.macro is None:
            self.status_label.setText("Belum ada macro terbuka")
            self.dashboard.set_macro_summary(None, 0, 0)
            return
        info = self.step_list.structure()
        count = len(self.step_list.model.steps)
        text = f"{count} step"
        if info.problems:
            text += f"  ·  ⚠ {len(info.problems)} masalah struktur"
        if self.is_dirty():
            text += "  ·  belum disimpan"
        self.status_label.setText(text)
        self.dashboard.set_macro_summary(self.macro.name, count, len(info.problems))

    def _update_perf(self) -> None:
        if self._run_started is not None:
            runtime = format_seconds(time.monotonic() - self._run_started)
        elif self._last_runtime_s is not None:
            runtime = format_seconds(self._last_runtime_s)
        else:
            runtime = "-"
        try:
            mem_mb = self._process.memory_info().rss / (1024 * 1024)
            memory = f"{mem_mb:.0f} MB"
        except psutil.Error:
            memory = "-"
        self.perf_label.setText(f"Runtime: {runtime}  •  Memory: {memory}")

    def _on_steps_changed(self) -> None:
        self.editor.set_block_names(list(self.step_list.structure().block_names))
        self._refresh_chips()
        self._update_title()

    def _on_current_step_changed(self, step) -> None:
        self.editor.set_step(step)
        if step is not None and self.right_tabs.currentWidget() is not self.props.var_panel:
            self.right_tabs.setCurrentWidget(self.editor)

    # -------------------------------------------------------------- kecepatan
    def _on_speed_combo(self, _index: int) -> None:
        if self._syncing_speed:
            return
        value = float(self.speed_combo.currentData())
        if self.macro is None:
            return
        self.props.speed.setValue(value)   # menandai perubahan lewat panel properti
        self._refresh_chips()

    def _sync_speed_combo(self, value: float) -> None:
        value = round(float(value), 2)
        idx = -1
        for i in range(self.speed_combo.count()):
            if abs(float(self.speed_combo.itemData(i)) - value) < 1e-6:
                idx = i
                break
        self._syncing_speed = True
        try:
            if idx < 0:
                pos = sum(1 for i in range(self.speed_combo.count())
                          if float(self.speed_combo.itemData(i)) < value)
                self.speed_combo.insertItem(pos, f"{value:g}x", value)
                idx = pos
            self.speed_combo.setCurrentIndex(idx)
        finally:
            self._syncing_speed = False

    # ------------------------------------------------------------- aksi
    def save_current(self) -> bool:
        if self.macro is None or self.current_folder is None:
            return True
        self.macro.steps = self.step_list.steps()
        try:
            self.repo.save(self.macro, self.current_folder)
        except MacroRepoError as exc:
            log.error("%s", exc)
            QMessageBox.critical(self, "Gagal menyimpan", str(exc))
            return False
        self.step_list.undo_stack.setClean()
        self._props_dirty = False
        problems = self.step_list.structure().problems
        for row, msg in sorted(problems.items()):
            log.warning("Step %d: %s", row + 1, msg)
        self.refresh_macro_list()
        self._update_title()
        self.statusBar().showMessage("Macro disimpan.", 3000)
        return True

    def new_macro(self) -> None:
        if not self._confirm_discard():
            return
        name, ok = QInputDialog.getText(self, "Macro baru", "Nama macro:",
                                        text=self.repo.unique_name("Macro baru"))
        if not ok:
            return
        try:
            folder, _macro = self.repo.create(name)
        except MacroRepoError as exc:
            QMessageBox.warning(self, "Tidak bisa membuat macro", str(exc))
            return
        log.info("Macro baru '%s' dibuat.", name.strip())
        self._mark_clean()
        self.refresh_macro_list()
        self._reveal_folder(folder)

    def _reveal_folder(self, folder: str) -> None:
        """Pilih macro di daftar; reset filter jika macro itu sedang tersembunyi."""
        item = self._item_for_folder(folder)
        if item is not None and item.isHidden():
            self.category_tabs.setCurrentIndex(0)
            self.macro_search.clear()
        self._select_folder_in_list(folder)

    def duplicate_macro(self) -> None:
        folder = self._selected_folder()
        if folder is None:
            return
        if folder == self.current_folder and not self._confirm_discard():
            return
        try:
            new_folder = self.repo.duplicate(folder)
        except MacroRepoError as exc:
            QMessageBox.warning(self, "Gagal menduplikat", str(exc))
            return
        log.info("Macro diduplikat ke '%s'.", new_folder)
        self.refresh_macro_list()

    def rename_macro(self) -> None:
        folder = self._selected_folder()
        if folder is None:
            return
        current_name = self.macro.name if (self.macro and folder == self.current_folder) \
            else self.macro_list.currentItem().text()
        name, ok = QInputDialog.getText(self, "Ganti nama macro", "Nama baru:",
                                        text=current_name)
        if not ok or name.strip() == current_name:
            return
        try:
            new_folder = self.repo.rename(folder, name)
        except MacroRepoError as exc:
            QMessageBox.warning(self, "Gagal mengganti nama", str(exc))
            return
        log.info("Macro '%s' diganti nama menjadi '%s'.", current_name, name.strip())
        if folder == self.current_folder and self.macro is not None:
            self.current_folder = new_folder
            self.macro.name = name.strip()
            self.editor.set_macro_dir(self.repo.folder_path(new_folder))
            self.props.refresh_name()
        self.refresh_macro_list()
        self._update_title()

    def delete_macro(self) -> None:
        folder = self._selected_folder()
        if folder is None:
            return
        name = self.macro_list.currentItem().text()
        answer = QMessageBox.question(
            self, "Hapus macro",
            f"Hapus macro '{name}'?\n\nFolder macro dipindah ke folder 'backups', "
            "jadi masih bisa dipulihkan.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        if folder == self.current_folder:
            self._show_macro(None, None)
        try:
            self.repo.delete(folder)
        except MacroRepoError as exc:
            QMessageBox.warning(self, "Gagal menghapus", str(exc))
        self.refresh_macro_list()

    def import_macro(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import macro", str(Path.home()),
                                              "Macro MacroFlow (*.zip)")
        if not path:
            return
        if not self._confirm_discard():
            return
        try:
            folder = self.repo.import_zip(Path(path))
        except MacroRepoError as exc:
            log.error("Import gagal: %s", exc)
            QMessageBox.warning(self, "Import gagal", str(exc))
            return
        self._mark_clean()
        self.refresh_macro_list()
        self._reveal_folder(folder)
        if self.macro and any(v.get("secret") for v in self.macro.variables.values()):
            QMessageBox.information(
                self, "Isi ulang variabel rahasia",
                "Macro ini punya variabel rahasia. Nilainya tidak ikut di file ZIP, "
                "jadi isi ulang lewat tab Variabel.")

    def export_macro(self) -> None:
        folder = self._selected_folder()
        if folder is None:
            return
        if folder == self.current_folder and self.is_dirty():
            answer = QMessageBox.question(
                self, "Simpan dulu", "Simpan perubahan sebelum export?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Cancel:
                return
            if answer == QMessageBox.StandardButton.Yes and not self.save_current():
                return
        default = str(Path.home() / f"{folder}.zip")
        path, _ = QFileDialog.getSaveFileName(self, "Export macro", default,
                                              "Macro MacroFlow (*.zip)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            self.repo.export_zip(folder, Path(path))
        except MacroRepoError as exc:
            QMessageBox.warning(self, "Export gagal", str(exc))
            return
        self.statusBar().showMessage(f"Macro diekspor ke {path}", 5000)

    def open_macro_folder(self) -> None:
        folder = self._selected_folder()
        target = self.repo.folder_path(folder) if folder else self.paths.macros
        os.startfile(str(target))  # type: ignore[attr-defined]

    # ------------------------------------------------------------ laporan
    def _open_path(self, path: Path) -> None:
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError as exc:
            QMessageBox.warning(self, "Tidak bisa dibuka", f"{path}\n\n{exc}")

    def open_latest_report(self) -> None:
        from app.core.report import latest_report
        path = latest_report(self.paths.logs)
        if path is None:
            QMessageBox.information(self, "Belum ada laporan",
                                    "Laporan dibuat setelah macro dijalankan.")
            return
        self._open_path(path)

    def open_report_folder(self) -> None:
        from app.core.report import report_dir
        folder = report_dir(self.paths.logs)
        folder.mkdir(parents=True, exist_ok=True)
        self._open_path(folder)

    def _show_about(self) -> None:
        QMessageBox.about(
            self, "Tentang MacroFlow",
            "<b>MacroFlow</b><br>Perekam dan pemutar macro untuk pekerjaan operasional "
            "dan olah data.<br><br>"
            f"Folder data: {self.paths.base}")

    # ------------------------------------------------------- rekam & putar
    def _macro_setting(self, key: str, default):
        if self.macro is None:
            return default
        return self.macro.settings.get(key, default)

    def _minimize_for_run(self, allowed: bool = True) -> None:
        if allowed and self._macro_setting("minimize_on_run", True):
            self._minimized_for_run = True
            self.showMinimized()

    def _restore_after_run(self) -> None:
        if self._minimized_for_run:
            self._minimized_for_run = False
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def toggle_recording(self) -> None:
        if self.controller.state in ("merekam", "jeda_rekam"):
            self.controller.stop_recording(trim_taskbar_clicks=True)
        else:
            self.start_recording()

    def start_recording(self) -> None:
        if self.controller.busy:
            return
        if self.macro is None or self.current_folder is None:
            name = self.repo.unique_name(f"Rekaman {datetime.now():%d-%m %H.%M}")
            try:
                folder, _macro = self.repo.create(name)
            except MacroRepoError as exc:
                QMessageBox.warning(self, "Tidak bisa merekam", str(exc))
                return
            log.info("Macro baru '%s' dibuat untuk rekaman.", name)
            self.refresh_macro_list()
            self._reveal_folder(folder)
            if self.current_folder != folder:
                return
        assert self.current_folder is not None
        try:
            self.controller.start_recording(
                self.repo.assets_dir(self.current_folder),
                record_moves=bool(self._macro_setting("record_mouse_move", False)),
                default_timeout_s=float(self._macro_setting("default_timeout_s", 10.0)))
        except RuntimeError as exc:
            QMessageBox.critical(self, "Perekaman gagal", str(exc))
            return
        self._run_folder = self.current_folder
        self.dashboard.set_record_count(0)
        self._loop_cell = None
        log.info("Merekam ke macro '%s'. F9 = berhenti, F10 = jeda, %s = tunggu loading, "
                 "%s = tanda pengulangan Excel.", self.macro.name, self._wait_key(),
                 self._loop_key())
        self._minimize_for_run()

    # ------------------------------------------------- F8: tunggu loading
    def _wait_key(self) -> str:
        return str(self.settings.get("hotkey_wait") or "f8").upper()

    def _recording_macro_dir(self) -> Path | None:
        if self._run_folder is None:
            return None
        self.repo.assets_dir(self._run_folder)     # pastikan folder assets ada
        return self.repo.folder_path(self._run_folder)

    def capture_wait_step(self) -> None:
        """F8 saat merekam: jeda rekaman lalu pilih tombol/teks yang ditunggu."""
        if self.controller.state != "merekam" or self.wait_capture.active:
            return
        self.controller.toggle_pause()
        try:
            from app.core import winapi
            self._wait_prev_hwnd = winapi.foreground_window()
        except Exception:
            self._wait_prev_hwnd = 0
        self.overlay.show_banner("⏳ Tunggu loading — tarik kotak di tombol/teks yang ditunggu",
                                 WARN_YELLOW)
        log.info("%s: pilih tombol/teks yang ditunggu (Esc = batal).", self._wait_key())
        if not self.wait_capture.start():
            self._on_wait_capture_finished()

    def _on_wait_step_ready(self, step: Step) -> None:
        if self.controller.state in ("merekam", "jeda_rekam"):
            self.controller.insert_recorded_step(step)
            self.statusBar().showMessage(f"Step '{step.label}' ditambahkan ke rekaman.", 6000)

    def _on_wait_capture_finished(self) -> None:
        hwnd = getattr(self, "_wait_prev_hwnd", 0)
        self._wait_prev_hwnd = 0
        if hwnd:
            # Kembalikan fokus ke aplikasi yang sedang direkam.
            try:
                from app.core import winapi
                winapi.focus_window(hwnd)
            except Exception as exc:
                log.debug("Fokus jendela setelah F8 gagal: %s", exc)
        if self.controller.state == "jeda_rekam":
            self.controller.toggle_pause()

    def _on_record_count(self, count: int) -> None:
        self.dashboard.set_record_count(count)
        if self.controller.state != "merekam" or self._loop_dialog_open:
            return
        if self._loop_cell is not None:
            self.overlay.show_banner(
                f"🔁 Merekam putaran (mulai {self._loop_cell.address}) · {count} step — "
                f"selesai 1 putaran? tekan {self._loop_key()}", GOLD)
        else:
            self.overlay.show_banner(f"● Merekam · {count} step — F9 stop · F10 jeda · "
                                     f"{self._wait_key()} tunggu loading · "
                                     f"{self._loop_key()} tanda ulang")

    # ------------------------------------------- F7: tanda pengulangan
    def _loop_key(self) -> str:
        return str(self.settings.get("hotkey_loop") or "f7").upper()

    def mark_loop(self) -> None:
        """F7 saat merekam: tandai awal (sel pertama Excel) atau akhir satu putaran."""
        if self.controller.state != "merekam" or self._loop_dialog_open \
                or self.wait_capture.active:
            return
        if self._loop_cell is None:
            self._begin_loop_mark()
        else:
            self._end_loop_mark()

    def _begin_loop_mark(self) -> None:
        from app.core.excel import active_cell
        from app.core.loop_record import default_status_at
        cell = active_cell()
        if cell is None:
            msg = (f"{self._loop_key()}: Excel belum terbuka atau sel aktif tidak terbaca. Buka "
                   f"Excel, klik sel pertama, lalu tekan {self._loop_key()} lagi.")
            log.warning(msg)
            self.overlay.show_banner("⚠ " + msg, WARN_YELLOW)
            return
        if not cell.path:
            msg = (f"{self._loop_key()}: file Excel '{cell.book}' belum pernah disimpan. Simpan "
                   f"dulu (Ctrl+S di Excel), lalu tekan {self._loop_key()} lagi.")
            log.warning(msg)
            self.overlay.show_banner("⚠ " + msg, WARN_YELLOW)
            return
        step = new_step("excel_for_each_cell")
        step.params.update({"path": cell.path, "sheet": cell.sheet,
                            "start_cell": cell.address, "variable": "sel",
                            "status_at": default_status_at("bawah", cell.last_row,
                                                           cell.last_col)})
        self._loop_cell = cell
        self.controller.begin_recorded_loop(step)
        log.info("%s: pengulangan mulai di sel %s (%s › %s). Kerjakan satu putaran, lalu "
                 "tekan %s lagi.", self._loop_key(), cell.address, cell.book, cell.sheet,
                 self._loop_key())
        self.overlay.show_banner(f"🔁 Putaran mulai di {cell.address} — kerjakan 1 putaran, "
                                 f"lalu tekan {self._loop_key()}", GOLD)

    def _end_loop_mark(self) -> None:
        from app.core import winapi
        from app.core.loop_record import WinRef
        from app.ui.loop_dialog import LoopOptionsDialog

        cell = self._loop_cell
        try:
            prev = winapi.foreground_window()
            info = None if winapi.is_own_window(prev) else winapi.window_info(prev)
        except Exception:
            prev, info = 0, None
        end_window = WinRef(info.title, info.process) if info is not None else WinRef()
        self.controller.toggle_pause()
        self._loop_dialog_open = True
        self.overlay.show_banner("🔁 Atur pengulangan…", GOLD)
        try:
            dialog = LoopOptionsDialog(cell, parent=None)
            dialog.raise_()
            dialog.activateWindow()
            accepted = dialog.exec() == LoopOptionsDialog.DialogCode.Accepted
            options = dialog.options() if accepted else None
        finally:
            self._loop_dialog_open = False
        self._loop_cell = None
        self.controller.end_recorded_loop(options, end_window)
        if options is None:
            self.statusBar().showMessage("Tanda pengulangan dibatalkan; langkah disimpan "
                                         "sebagai step biasa.", 6000)
        else:
            self.statusBar().showMessage("Pengulangan disimpan. Lanjut merekam, atau F9 "
                                         "untuk berhenti.", 6000)
        if prev:
            try:
                winapi.focus_window(prev)
            except Exception as exc:
                log.debug("Fokus jendela setelah %s gagal: %s", self._loop_key(), exc)
        if self.controller.state == "jeda_rekam":
            self.controller.toggle_pause()

    def wrap_selected_in_loop(self) -> None:
        """Editor: bungkus step terpilih menjadi 'Ulangi tiap sel'."""
        from app.core.excel import active_cell
        from app.core.loop_record import copy_step_for, CellRef, is_copy
        from app.ui.loop_dialog import LoopOptionsDialog

        problem = self.step_list.wrap_check()
        if problem:
            QMessageBox.information(self, "Jadikan pengulangan", problem)
            return
        dialog = LoopOptionsDialog(active_cell(), ask_source=True, parent=self)
        if dialog.exec() != LoopOptionsDialog.DialogCode.Accepted:
            return
        opt = dialog.options()
        opener = new_step("excel_for_each_cell")
        opener.params.update({k: opt[k] for k in ("path", "sheet", "start_cell", "direction",
                                                   "stop_mode", "stop_at", "delay_ms",
                                                   "status_at")})
        # Ctrl+C pertama di pilihan → salin sel pertama (ikut bergeser tiap putaran).
        replacements = {}
        for row in self.step_list.selected_rows():
            step = self.step_list.model.steps[row]
            if is_copy(step):
                cell = CellRef("", opener.params["sheet"], opener.params["start_cell"])
                new = copy_step_for(cell, opener.params["sheet"], "sel", step.delay_after_ms)
                replacements[step.id] = new
                break
        self.step_list.wrap_selected(opener, replacements)
        self.statusBar().showMessage("Step terpilih dijadikan pengulangan tiap sel.", 6000)

    def _on_record_finished(self, steps: list) -> None:
        if self._loop_cell is not None:
            self._loop_cell = None
            QMessageBox.information(
                self, "Pengulangan belum ditutup",
                f"Rekaman berhenti sebelum {self._loop_key()} kedua, jadi tanda pengulangan "
                "dibatalkan. Langkahnya tetap tersimpan sebagai step biasa; kamu bisa memilih "
                "step-step itu lalu klik '🔁 Jadikan pengulangan'.")
        self._restore_after_run()
        self.dashboard.set_record_count(None)
        if self._run_folder != self.current_folder:
            log.warning("Macro berganti selama merekam; hasil rekaman dibuang.")
            return
        if not steps:
            self.statusBar().showMessage("Tidak ada aksi yang terekam.", 5000)
            return
        rows = self.step_list.selected_rows()
        insert_at = rows[-1] + 1 if rows else None
        self.step_list.insert_steps(steps, insert_at, text=f"Rekam {len(steps)} step")
        self.tabs.setCurrentWidget(self.top_split)
        self.statusBar().showMessage(
            f"{len(steps)} step terekam. Periksa lalu klik Simpan (Ctrl+S).", 8000)

    def _on_dry_run_toggled(self, checked: bool) -> None:
        if self.dashboard.dry_run_check.isChecked() != checked:
            self.dashboard.dry_run_check.setChecked(checked)

    def play(self, start_index: int = 0, single_step: bool = False) -> None:
        if self.controller.busy:
            return
        if self.macro is None or self.current_folder is None:
            QMessageBox.information(self, "Belum ada macro",
                                    "Pilih atau buat macro dulu di tab Editor.")
            return
        steps = self.step_list.steps()
        if not steps:
            QMessageBox.information(self, "Macro kosong",
                                    "Macro ini belum punya step. Rekam atau tambah step dulu.")
            return
        problems = self.step_list.structure().problems
        if problems:
            row, msg = sorted(problems.items())[0]
            QMessageBox.warning(self, "Struktur blok bermasalah",
                                f"Step {row + 1}: {msg}\n\nPerbaiki dulu sebelum dijalankan.")
            return
        macro = Macro.from_dict(self.macro.to_dict())
        macro.steps = steps
        dry_run = self.act_dry_run.isChecked()
        options = RunOptions(start_index=start_index, single_step=single_step, dry_run=dry_run,
                             countdown_s=int(self._macro_setting("countdown_s", 3)),
                             speed=float(self._macro_setting("speed", 1.0)))
        self.step_list.model.clear_run_states()
        self._run_folder = self.current_folder
        self._run_meta = {"ids": [s.id for s in steps], "dry_run": dry_run,
                          "single_step": single_step,
                          "partial": start_index > 0 and not single_step}
        if not self.controller.start_playback(macro, self.repo.folder_path(self.current_folder),
                                              options):
            self._run_meta = None
            return
        self._minimize_for_run(allowed=not dry_run)

    def play_from_selected(self) -> None:
        row = self.step_list.current_row()
        self.play(max(0, row))

    def play_selected_step(self) -> None:
        row = self.step_list.current_row()
        if row < 0:
            QMessageBox.information(self, "Pilih step", "Pilih satu step di daftar dulu.")
            return
        self.play(row, single_step=True)

    def play_step_at(self, row: int) -> None:
        """Tombol ▶ di baris step: jalankan step itu saja."""
        if self.controller.busy or row < 0:
            return
        self.step_list.select_row(row)
        self.play(row, single_step=True)

    def _on_countdown(self, n: int) -> None:
        self.dashboard.set_countdown(n)
        self.overlay.show_countdown(n)
        if n > 0:
            self.statusBar().showMessage(f"Mulai dalam {n}… (F12 untuk batal)", 1500)

    def _on_step_state(self, row: int, state: str) -> None:
        if self._run_folder != self.current_folder:
            return
        self.step_list.model.set_run_state(row, state)
        if state == "mulai":
            idx = self.step_list.model.index(row, 0)
            self.step_list.view.scrollTo(idx)
            if self.controller.state == "memutar":
                self.overlay.show_banner(f"▶ Step {row + 1} — F12 stop · F10 jeda", ACCENT)

    def _on_run_finished(self, result: RunResult) -> None:
        self.overlay.hide_all()
        self._restore_after_run()
        self._run_started = None
        self._last_runtime_s = float(result.duration_s)
        self._update_perf()
        self.dashboard.set_last_result(result)
        self._record_run(result)
        report = " Laporan: Jalankan → Buka laporan terakhir." if result.report else ""
        if result.status == "berhasil":
            self.statusBar().showMessage(
                f"{result.message} ({result.duration_s:.1f} detik).{report}", 10000)
        elif result.status == "dihentikan":
            self.statusBar().showMessage(f"Macro dihentikan: {result.message}.{report}", 10000)
        else:
            where = f"Step {result.failed_index + 1}: " if result.failed_index >= 0 else ""
            extra = f"\n\nScreenshot: {result.screenshot}" if result.screenshot else ""
            text = f"{where}{result.message}{extra}"
            if not result.report:
                QMessageBox.warning(self, "Macro gagal", text)
                return
            # Tidak memblokir: jendela tetap responsif selama pesan terbuka.
            box = QMessageBox(QMessageBox.Icon.Warning, "Macro gagal", text,
                              parent=self)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            box.addButton("Tutup", QMessageBox.ButtonRole.AcceptRole)
            btn_report = box.addButton("Buka laporan", QMessageBox.ButtonRole.ActionRole)
            report_path = Path(result.report)
            box.buttonClicked.connect(
                lambda b: self._open_path(report_path) if b is btn_report else None)
            self._failure_box = box
            box.open()

    def _on_state_changed(self, state: str) -> None:
        ready = state == "siap"
        recording = state in ("merekam", "jeda_rekam")
        self.dashboard.set_state(state)
        self.status_pill.setText(f"●  {STATE_LABELS.get(state, state)}")
        self._set_tone(self.status_pill, "state", state)
        if state == "memutar" and self._run_started is None:
            self._run_started = time.monotonic()
        self.act_record.setText("■ Stop rekam" if recording else "● Rekam (F9)")
        self.act_record.setEnabled(ready or recording)
        for act in (self.act_play, self.act_play_from, self.act_play_step, self.act_dry_run,
                    self.act_demo, self.act_new, self.act_import):
            act.setEnabled(ready)
        self.act_pause.setEnabled(not ready)
        self.act_pause.setText("▶ Lanjut" if state in ("jeda_rekam", "jeda_putar") else "❚❚ Jeda")
        self.act_stop.setEnabled(not ready)
        self.act_undo.setEnabled(ready and self.step_list.undo_stack.canUndo())
        self.act_redo.setEnabled(ready and self.step_list.undo_stack.canRedo())
        self.step_list.set_locked(not ready)
        self.editor.setEnabled(ready)
        self.props.setEnabled(ready and self.macro is not None)
        self.props.var_panel.setEnabled(ready and self.macro is not None)
        self.speed_combo.setEnabled(ready)
        self.macro_list.setEnabled(ready)
        self.category_tabs.setEnabled(ready)
        self.macro_search.setEnabled(ready)
        self.btn_add_macro.setEnabled(ready)
        self.library.set_ready(ready)
        self._update_macro_buttons()
        self._update_status()
        if state == "merekam":
            self.overlay.show_banner(
                f"● Merekam — F9 stop · F10 jeda · {self._wait_key()} tunggu loading")
        elif state == "jeda_rekam":
            self.overlay.show_banner("❚❚ Rekaman dijeda — F10 lanjut · F9 stop", WARN_YELLOW)
        elif state == "jeda_putar":
            self.overlay.show_banner("❚❚ Playback dijeda — F10 lanjut · F12 stop", WARN_YELLOW)
        elif state == "memutar":
            self.overlay.show_banner("▶ Memutar macro — F12 stop · F10 jeda", ACCENT)
        elif ready:
            self.overlay.hide_all()

    def create_demo_macro(self) -> None:
        if self.controller.busy or not self._confirm_discard():
            return
        name = self.repo.unique_name("Demo Notepad")
        try:
            folder, macro = self.repo.create(
                name, "Contoh Fase 2: buka Notepad lewat Win+R lalu mengetik teks.")
        except MacroRepoError as exc:
            QMessageBox.warning(self, "Gagal membuat demo", str(exc))
            return

        def step(type_name: str, label: str = "", delay_ms: int = 0, **params) -> Step:
            s = new_step(type_name)
            s.params.update(params)
            s.label = label
            s.delay_after_ms = delay_ms
            return s

        macro.category = "otomasi"
        macro.steps = [
            step("hotkey", "Buka kotak Run (Win+R)", 0, keys="win+r"),
            step("wait_seconds", "", 0, seconds=1.0),
            step("type_text", "", 0, text="notepad"),
            step("press_key", "", 0, key="enter"),
            step("wait_seconds", "Tunggu Notepad terbuka", 0, seconds=2.5),
            step("type_text", "", 300,
                 text="Halo dari MacroFlow!\nTeks ini diketik otomatis oleh macro demo.\n"),
            step("hotkey", "Pilih semua teks (bukti hotkey jalan)", 0, keys="ctrl+a"),
        ]
        try:
            self.repo.save(macro, folder)
        except MacroRepoError as exc:
            QMessageBox.warning(self, "Gagal membuat demo", str(exc))
            return
        log.info("Macro demo '%s' dibuat (%d step).", name, len(macro.steps))
        self._mark_clean()
        self.refresh_macro_list()
        self._reveal_folder(folder)
        self.tabs.setCurrentWidget(self.top_split)
        QMessageBox.information(
            self, "Macro demo siap",
            f"Macro '{name}' sudah dibuat.\n\nKlik ▶ Play untuk menjalankannya. Macro akan "
            "membuka Notepad dan mengetik teks. Tekan F12 kapan saja untuk berhenti.")

    # ------------------------------------------------------------- tutup
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.controller.busy:
            answer = QMessageBox.question(
                self, "Masih berjalan", "Rekam/playback masih berjalan. Hentikan dan tutup?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.controller.stop()
        if not self._confirm_discard():
            event.ignore()
            return
        self._save_window_state()
        self.perf_timer.stop()
        self.controller.shutdown()
        self.overlay.hide_all()
        self.log_panel.detach()
        # Undo stack memancarkan cleanChanged saat dihancurkan; tanpa ini slot
        # judul jendela memanggil objek yang sudah terhapus (error saat keluar).
        try:
            self.step_list.undo_stack.cleanChanged.disconnect()
        except (RuntimeError, TypeError):
            pass
        event.accept()
