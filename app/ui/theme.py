"""Tema gelap MacroFlow dengan aksen merah marun (selaras dengan logo)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

# Warna dasar
BG = "#141011"           # latar jendela
PANEL = "#1c1617"        # panel/kartu besar
PANEL_2 = "#231b1d"      # baris kartu, input
PANEL_3 = "#2c2224"      # hover
BORDER = "#3a2b2e"
BORDER_SOFT = "#2d2224"
TEXT = "#ece6e7"
MUTED = "#9d9092"

ACCENT = "#d9475a"       # merah utama
ACCENT_DARK = "#8e2635"
ACCENT_BG = "#3b1a20"    # latar terpilih

RECORD_RED = "#e5484d"
OK_GREEN = "#46a758"
WARN_YELLOW = "#e5b45a"
INFO_BLUE = "#6aa7e8"

# Status baris step
RUNNING_BG = "#2c3d2a"
SUCCESS_BG = "#1f2a1f"
FAILED_BG = "#4a1c22"
PROBLEM_BG = "#4a2a1c"
DISABLED_FG = "#6f6466"

BADGE_BG = "#33282a"
BADGE_FG = "#cfc4c6"
ERROR_BADGE_BG = "#4a1c22"
ERROR_BADGE_FG = "#ff7a88"

STYLESHEET = f"""
* {{ outline: none; }}
QMainWindow, QWidget#central {{ background: {BG}; }}
QToolTip {{ color: {TEXT}; background-color: {PANEL_2}; border: 1px solid {BORDER};
            padding: 4px 6px; border-radius: 4px; }}

/* ---------- toolbar ---------- */
QToolBar#mainToolbar {{ background: {PANEL}; border: 1px solid {BORDER_SOFT}; border-radius: 10px;
                        spacing: 6px; padding: 6px 8px; margin: 6px 8px 2px 8px; }}
QToolBar#mainToolbar QToolButton {{ background: {PANEL_2}; border: 1px solid {BORDER};
    border-radius: 7px; padding: 5px 11px; color: {TEXT}; }}
QToolBar#mainToolbar QToolButton:hover {{ background: {PANEL_3}; border-color: #5a3d42; }}
QToolBar#mainToolbar QToolButton:checked {{ background: {ACCENT_BG}; border-color: {ACCENT}; }}
QToolBar#mainToolbar QToolButton:disabled {{ color: #5d5254; background: #1a1415;
    border-color: {BORDER_SOFT}; }}
QToolBar#mainToolbar QToolButton#tbRecord {{ background: {ACCENT_DARK}; border-color: {ACCENT};
    color: white; font-weight: bold; }}
QToolBar#mainToolbar QToolButton#tbRecord:hover {{ background: #a72f40; }}
QToolBar::separator {{ background: {BORDER}; width: 1px; margin: 4px 4px; }}

QLabel#statusPill {{ background: #16261a; color: #8fd49b; border: 1px solid #2f5a37;
    border-radius: 7px; padding: 5px 10px; font-weight: bold; }}
QLabel#statusPill[state="merekam"], QLabel#statusPill[state="jeda_rekam"] {{
    background: #2e1418; color: #ff8a96; border-color: {ACCENT}; }}
QLabel#statusPill[state="memutar"], QLabel#statusPill[state="hitung_mundur"],
QLabel#statusPill[state="jeda_putar"] {{ background: #142230; color: #9cc8f0;
    border-color: #2f5577; }}

/* ---------- tab utama Beranda/Editor ---------- */
QTabWidget#mainTabs::pane {{ border: none; top: -1px; }}
QTabWidget#mainTabs > QTabBar::tab {{ background: {PANEL}; color: {MUTED};
    border: 1px solid {BORDER_SOFT}; padding: 6px 18px; margin: 4px 0 6px 8px;
    border-radius: 7px; }}
QTabWidget#mainTabs > QTabBar::tab:selected {{ background: {ACCENT_BG}; color: {TEXT};
    border-color: {ACCENT}; }}
QTabWidget#mainTabs > QTabBar::tab:hover:!selected {{ color: {TEXT}; }}

/* ---------- panel & kartu ---------- */
QFrame#panel {{ background: {PANEL}; border: 1px solid {BORDER_SOFT}; border-radius: 10px; }}
QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER_SOFT}; border-radius: 10px; }}
QLabel#panelTitle {{ font-weight: bold; font-size: 10.5pt; color: {TEXT}; padding: 2px 0; }}
QLabel#cardTitle {{ font-weight: bold; font-size: 10.5pt; color: {TEXT}; padding-bottom: 4px; }}
QLabel#bigState {{ font-size: 16pt; font-weight: bold; }}
QLabel#hint {{ color: {MUTED}; }}
QLabel#mono {{ font-family: Consolas, 'Courier New', monospace; font-size: 10pt; }}
QLabel#chip {{ background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 7px;
    padding: 4px 10px; color: {BADGE_FG}; }}
QLabel#chip[tone="bad"] {{ background: #2e1418; border-color: #6b2a33; color: #ff8a96; }}
QLabel#chip[tone="good"] {{ background: #16261a; border-color: #2f5a37; color: #8fd49b; }}
QLabel#stepTypeTitle {{ font-size: 12pt; font-weight: bold; color: {TEXT}; }}

/* ---------- input ---------- */
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px 6px;
    color: {TEXT}; selection-background-color: {ACCENT_DARK}; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit#searchBox {{ padding-left: 8px; }}
QComboBox QAbstractItemView {{ background: {PANEL_2}; border: 1px solid {BORDER};
    selection-background-color: {ACCENT_BG}; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #6a5357; background: {PANEL_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

/* ---------- tombol ---------- */
QPushButton, QToolButton {{ background: {PANEL_2}; border: 1px solid {BORDER};
    border-radius: 7px; padding: 5px 12px; color: {TEXT}; }}
QPushButton:hover, QToolButton:hover {{ background: {PANEL_3}; border-color: #5a3d42; }}
QPushButton:pressed, QToolButton:pressed {{ background: {ACCENT_BG}; }}
QPushButton:disabled, QToolButton:disabled {{ color: #5d5254; border-color: {BORDER_SOFT}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QAbstractSpinBox {{ qproperty-buttonSymbols: NoButtons; }}
QPushButton#btnRecord {{ background: {ACCENT_DARK}; border-color: {ACCENT}; color: white;
    font-weight: bold; }}
QPushButton#btnPlay {{ color: #8fd49b; font-weight: bold; }}
QPushButton#btnStop {{ font-weight: bold; }}
QToolButton#iconButton {{ padding: 3px 7px; }}

/* ---------- tab kecil (kategori, panel kanan, filter log) ---------- */
QTabBar#segTabs {{ qproperty-drawBase: 0; }}
QTabBar#segTabs::tab {{ background: transparent; color: {MUTED}; padding: 4px 10px;
    border: 1px solid transparent; border-radius: 6px; margin-right: 2px; }}
QTabBar#segTabs::tab:selected {{ background: {PANEL_3}; color: {TEXT}; border-color: {BORDER}; }}
QTabBar#segTabs::tab:hover:!selected {{ color: {TEXT}; }}
QTabWidget#sideTabs::pane {{ border: none; }}
QTabWidget#sideTabs > QTabBar::tab {{ background: {PANEL_2}; color: {MUTED}; padding: 6px 14px;
    border: 1px solid {BORDER_SOFT}; margin-right: 2px; border-radius: 7px; min-width: 52px; }}
QTabWidget#sideTabs > QTabBar::tab:selected {{ background: {ACCENT_BG}; color: {TEXT};
    border-color: {ACCENT}; }}

/* ---------- daftar & tabel ---------- */
QListWidget#macroList {{ background: transparent; border: none; }}
QListWidget#macroList::item {{ border: none; }}
QTableView#stepTable {{ background: transparent; border: none; gridline-color: transparent;
    selection-background-color: transparent; }}
QHeaderView::section {{ background: {PANEL}; color: {MUTED}; padding: 5px 6px; border: none;
    border-bottom: 1px solid {BORDER_SOFT}; }}
QTableView, QListWidget, QTableWidget {{ background: {PANEL_2}; border: 1px solid {BORDER_SOFT};
    border-radius: 6px; alternate-background-color: {PANEL}; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {ACCENT_BG}; }}

/* ---------- seksi lipat di editor ---------- */
QPushButton#sectionHeader, QPushButton#sectionHeader:checked {{ background: transparent; border: none; border-bottom: 1px solid
    {BORDER_SOFT}; border-radius: 0; padding: 6px 2px; font-weight: bold; text-align: left;
    color: {TEXT}; }}
QPushButton#sectionHeader:hover {{ color: white; background: transparent; }}
QFrame#previewBox {{ background: #0f0c0d; border: 1px solid {BORDER}; border-radius: 8px; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {MUTED}; }}

/* ---------- log ---------- */
QPlainTextEdit#logView {{ background: #0f0c0d; border: 1px solid {BORDER_SOFT}; border-radius: 8px;
    font-family: Consolas, 'Courier New', monospace; font-size: 9pt; }}

/* ---------- lain-lain ---------- */
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 6px; }}
QSplitter::handle:vertical {{ height: 6px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #3d2f32; border-radius: 4px; min-height: 24px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #3d2f32; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: {BG}; color: {MUTED}; }}
QStatusBar QLabel {{ color: {MUTED}; padding: 0 8px; }}
QMenuBar {{ background: {BG}; }}
QMenuBar::item:selected {{ background: {PANEL_3}; border-radius: 4px; }}
QMenu {{ background: {PANEL_2}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 5px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT_BG}; }}
"""


def apply_dark_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 9)
    app.setFont(font)
    pal = QPalette()
    text = QColor(TEXT)
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.WindowText, text)
    pal.setColor(QPalette.ColorRole.Base, QColor(PANEL_2))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(PANEL))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(PANEL_2))
    pal.setColor(QPalette.ColorRole.ToolTipText, text)
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#7d7173"))
    pal.setColor(QPalette.ColorRole.Text, text)
    pal.setColor(QPalette.ColorRole.Button, QColor(PANEL_2))
    pal.setColor(QPalette.ColorRole.ButtonText, text)
    pal.setColor(QPalette.ColorRole.BrightText, QColor(RECORD_RED))
    pal.setColor(QPalette.ColorRole.Link, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT_DARK))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    disabled = QColor(DISABLED_FG)
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, disabled)
    app.setPalette(pal)
    check = (RESOURCES / "check.svg").as_posix()
    extra = (f"QCheckBox::indicator:checked, QTableView::indicator:checked, "
             f"QListWidget::indicator:checked {{ image: url({check}); }}\n"
             f"QTableView::indicator, QListWidget::indicator {{ width: 15px; height: 15px; "
             f"border-radius: 4px; border: 1px solid #6a5357; background: {PANEL_2}; }}\n"
             f"QTableView::indicator:checked, QListWidget::indicator:checked "
             f"{{ background: {ACCENT}; border-color: {ACCENT}; }}\n")
    app.setStyleSheet(STYLESHEET + extra)


RESOURCES = Path(__file__).resolve().parent / "resources"


def app_icon_path() -> Path | None:
    """Path logo aplikasi (assets/app_icon.png), atau None jika tidak ada."""
    from app.storage.settings import app_base_dir

    path = app_base_dir() / "assets" / "app_icon.png"
    return path if path.is_file() else None
