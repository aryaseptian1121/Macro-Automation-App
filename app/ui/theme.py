"""Tema MacroFlow: kaca buram gelap di atas latar burgundy, aksen crimson/emerald/amber.

Warna dengan format ``#AARRGGBB`` hanya dipakai untuk menggambar dengan
QPainter (delegate daftar). Stylesheet memakai ``rgba()``.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

# Warna dasar (dialog dan cadangan bila gambar latar tidak ada)
BG = "#170c10"
PANEL = "#1f1216"
PANEL_DIALOG = "#1d1015"
TEXT = "#f3eaec"
MUTED = "#b5a3a8"
DIM = "#8a777c"

# Warna fungsional
RECORD_RED = "#E11D48"      # crimson: rekam
OK_GREEN = "#10B981"        # emerald: siap / berhasil
AMBER = "#F59E0B"           # amber-gold: aksi utama (Play)
WARN_YELLOW = "#F5B544"
INFO_BLUE = "#7cb6f0"
ACCENT = "#F0557A"          # rose-crimson: pilihan, fokus
ACCENT_DARK = "#9F1239"
GOLD = "#F2B45A"            # kilau flow aktif

# Warna isi kartu untuk QPainter (semi-transparan, #AARRGGBB)
PANEL_2 = "#14ffffff"                    # isi kartu baris: putih 8%
PANEL_3 = "#22ffffff"                    # hover: putih 13%
ACCENT_BG = "#5a9F1239"                  # baris terpilih: crimson 35%
BORDER = "#33ffffff"
BORDER_SOFT = "#1fffffff"

# Status baris step (QPainter)
RUNNING_BG = "#4010B981"
SUCCESS_BG = "#1f10B981"
FAILED_BG = "#55E11D48"
PROBLEM_BG = "#40F59E0B"
DISABLED_FG = "#7a686c"

BADGE_BG = "#1fffffff"
BADGE_FG = "#e2d5d8"
ERROR_BADGE_BG = "#55E11D48"
ERROR_BADGE_FG = "#ff8fa3"

# Potongan stylesheet yang sering dipakai
_GLASS_BTN = "rgba(255, 255, 255, 16)"
_GLASS_BTN_HOVER = "rgba(255, 255, 255, 30)"
_GLASS_EDGE = "rgba(255, 255, 255, 38)"
_GLASS_EDGE_SOFT = "rgba(255, 255, 255, 24)"
_INPUT_BG = "rgba(0, 0, 0, 60)"

STYLESHEET = f"""
* {{ outline: none; }}
QWidget#central, QWidget#header, QWidget#page {{ background: transparent; }}
QDialog, QMessageBox, QInputDialog, QFileDialog {{ background: {PANEL_DIALOG}; }}
QToolTip {{ color: {TEXT}; background-color: #24141a; border: 1px solid #4a2a33;
            padding: 5px 8px; border-radius: 6px; }}

/* ---------- header: logo, menu, cari, kecepatan, status ---------- */
QLabel#appName {{ font-size: 11.5pt; font-weight: 600; color: {TEXT}; padding-right: 6px; }}
QMenuBar#headerMenu {{ background: transparent; color: {TEXT}; }}
QMenuBar#headerMenu::item {{ background: transparent; padding: 6px 10px; border-radius: 8px; }}
QMenuBar#headerMenu::item:selected {{ background: {_GLASS_BTN_HOVER}; }}
QLineEdit#commandBox {{ background: rgba(0, 0, 0, 70); border: 1px solid {_GLASS_EDGE};
    border-radius: 16px; padding: 6px 14px; color: {TEXT}; min-height: 20px; }}
QLineEdit#commandBox:focus {{ border-color: rgba(245, 158, 11, 160); }}
QLabel#speedLabel {{ color: {MUTED}; }}
QLabel#statusPill {{ background: rgba(16, 185, 129, 40); color: #6EE7B7;
    border: 1px solid rgba(16, 185, 129, 150); border-radius: 14px; padding: 5px 14px;
    font-weight: 600; }}
QLabel#statusPill[state="merekam"], QLabel#statusPill[state="jeda_rekam"] {{
    background: rgba(225, 29, 72, 55); color: #fda4b4; border-color: rgba(225, 29, 72, 200); }}
QLabel#statusPill[state="memutar"], QLabel#statusPill[state="hitung_mundur"],
QLabel#statusPill[state="jeda_putar"] {{ background: rgba(245, 158, 11, 45); color: #fcd38a;
    border-color: rgba(245, 158, 11, 180); }}

/* ---------- toolbar tombol pil kaca ---------- */
QToolBar#mainToolbar {{ background: transparent; border: none; spacing: 8px;
    padding: 2px 10px 6px 10px; }}
QToolBar#mainToolbar QToolButton {{ background: {_GLASS_BTN}; border: 1px solid {_GLASS_EDGE};
    border-radius: 11px; padding: 6px 14px; color: {TEXT}; }}
QToolBar#mainToolbar QToolButton:hover {{ background: {_GLASS_BTN_HOVER}; }}
QToolBar#mainToolbar QToolButton:checked {{ background: rgba(245, 158, 11, 50);
    border-color: rgba(245, 158, 11, 190); }}
QToolBar#mainToolbar QToolButton:disabled {{ color: rgba(255, 255, 255, 80);
    background: rgba(255, 255, 255, 6); border-color: {_GLASS_EDGE_SOFT}; }}
QToolBar#mainToolbar QToolButton#tbRecord {{ background: rgba(225, 29, 72, 95);
    border-color: rgba(255, 99, 132, 210); color: white; font-weight: 600; }}
QToolBar#mainToolbar QToolButton#tbRecord:hover {{ background: rgba(225, 29, 72, 140); }}
QToolBar#mainToolbar QToolButton#tbPlay {{ background: rgba(245, 158, 11, 70);
    border-color: rgba(245, 158, 11, 210); color: #ffe2a8; font-weight: 600; }}
QToolBar#mainToolbar QToolButton#tbPlay:hover {{ background: rgba(245, 158, 11, 110); }}
QToolBar#mainToolbar QToolButton#tbPlay:disabled {{ background: rgba(245, 158, 11, 18);
    color: rgba(255, 226, 168, 90); border-color: rgba(245, 158, 11, 70); }}
QToolBar::separator {{ background: {_GLASS_EDGE_SOFT}; width: 1px; margin: 6px 4px; }}

/* ---------- halaman ---------- */
QTabWidget#mainTabs::pane {{ border: none; background: transparent; }}
QStackedWidget {{ background: transparent; }}
QLabel#panelTitle, QLabel#cardTitle {{ font-weight: 600; font-size: 11pt; color: {TEXT};
    padding: 1px 0 3px 0; }}
QLabel#countBadge {{ background: rgba(255, 255, 255, 22); border: 1px solid {_GLASS_EDGE_SOFT};
    border-radius: 9px; padding: 0 7px; color: {MUTED}; font-size: 8.5pt; }}
QLabel#bigState {{ font-size: 17pt; font-weight: 600; }}
QLabel#hint {{ color: {MUTED}; }}
QLabel#mono {{ font-family: Consolas, 'Cascadia Mono', monospace; font-size: 10pt; }}
QLabel#chip {{ background: rgba(255, 255, 255, 18); border: 1px solid {_GLASS_EDGE_SOFT};
    border-radius: 11px; padding: 4px 11px; color: {BADGE_FG}; }}
QLabel#chip[tone="bad"] {{ background: rgba(225, 29, 72, 45); border-color: rgba(225, 29, 72, 150);
    color: #fda4b4; }}
QLabel#chip[tone="good"] {{ background: rgba(16, 185, 129, 40); border-color: rgba(16, 185, 129, 150);
    color: #6EE7B7; }}
QLabel#pill {{ background: rgba(16, 185, 129, 40); border: 1px solid rgba(16, 185, 129, 150);
    border-radius: 10px; padding: 2px 10px; color: #6EE7B7; }}
QLabel#pill[tone="bad"] {{ background: rgba(225, 29, 72, 45); border-color: rgba(225, 29, 72, 150);
    color: #fda4b4; }}
QLabel#stepTypeTitle {{ font-size: 12pt; font-weight: 600; color: {TEXT}; }}
QLabel#link {{ color: #fcd38a; }}

/* ---------- input ---------- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {_INPUT_BG}; border: 1px solid {_GLASS_EDGE_SOFT}; border-radius: 9px;
    padding: 5px 8px; color: {TEXT}; selection-background-color: {ACCENT_DARK}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus {{ border-color: rgba(240, 85, 122, 190); }}
QLineEdit#searchBox {{ border-radius: 12px; padding-left: 10px; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: #22131a; border: 1px solid #4a2a33;
    selection-background-color: rgba(240, 85, 122, 90); color: {TEXT}; }}
QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid rgba(255, 255, 255, 70); background: rgba(0, 0, 0, 60); }}
QCheckBox::indicator:checked {{ background: {OK_GREEN}; border-color: {OK_GREEN}; }}

/* ---------- tombol ---------- */
QPushButton, QToolButton {{ background: {_GLASS_BTN}; border: 1px solid {_GLASS_EDGE};
    border-radius: 10px; padding: 6px 13px; color: {TEXT}; }}
QPushButton:hover, QToolButton:hover {{ background: {_GLASS_BTN_HOVER}; }}
QPushButton:pressed, QToolButton:pressed {{ background: rgba(255, 255, 255, 40); }}
QPushButton:disabled, QToolButton:disabled {{ color: rgba(255, 255, 255, 80);
    background: rgba(255, 255, 255, 6); border-color: {_GLASS_EDGE_SOFT}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QAbstractSpinBox {{ qproperty-buttonSymbols: NoButtons; }}
QPushButton#btnRecord {{ background: rgba(225, 29, 72, 95); border-color: rgba(255, 99, 132, 210);
    color: white; font-weight: 600; }}
QPushButton#btnRecord:hover {{ background: rgba(225, 29, 72, 140); }}
QPushButton#btnPlay {{ background: rgba(245, 158, 11, 60); border-color: rgba(245, 158, 11, 200);
    color: #ffe2a8; font-weight: 600; }}
QPushButton#btnPlay:hover {{ background: rgba(245, 158, 11, 100); }}
QPushButton#btnStop {{ font-weight: 600; }}
QPushButton#btnPrimary {{ background: rgba(245, 158, 11, 60); border-color: rgba(245, 158, 11, 200);
    color: #ffe2a8; font-weight: 600; }}
QPushButton#btnPrimary:hover {{ background: rgba(245, 158, 11, 100); }}
QPushButton#btnDanger {{ color: #fda4b4; border-color: rgba(225, 29, 72, 140); }}
QPushButton#btnDanger:hover {{ background: rgba(225, 29, 72, 60); }}
QPushButton#btnSmall {{ padding: 4px 11px; border-radius: 9px; }}
QToolButton#iconButton {{ padding: 3px 7px; }}
QPushButton#navButton {{ background: transparent; border: 1px solid transparent; text-align: left;
    padding: 8px 12px; border-radius: 10px; color: {MUTED}; }}
QPushButton#navButton:hover {{ background: rgba(255, 255, 255, 18); color: {TEXT}; }}
QPushButton#navButton:checked {{ background: rgba(245, 158, 11, 38);
    border-color: rgba(245, 158, 11, 120); color: #ffe2a8; }}

/* ---------- tab kecil (kategori, panel kanan, filter log) ---------- */
QTabBar#segTabs {{ qproperty-drawBase: 0; background: transparent; }}
QTabBar#segTabs::tab {{ background: transparent; color: {MUTED}; padding: 4px 10px;
    border: 1px solid transparent; border-radius: 9px; margin-right: 2px; }}
QTabBar#segTabs::tab:selected {{ background: rgba(255, 255, 255, 28); color: {TEXT};
    border-color: {_GLASS_EDGE_SOFT}; }}
QTabBar#segTabs::tab:hover:!selected {{ color: {TEXT}; }}
QTabWidget#sideTabs::pane {{ border: none; background: transparent; }}
QTabWidget#sideTabs > QTabBar::tab {{ background: rgba(255, 255, 255, 12); color: {MUTED};
    padding: 6px 16px; border: 1px solid {_GLASS_EDGE_SOFT}; margin-right: 4px;
    border-radius: 10px; min-width: 52px; }}
QTabWidget#sideTabs > QTabBar::tab:selected {{ background: rgba(240, 85, 122, 60); color: {TEXT};
    border-color: rgba(240, 85, 122, 170); }}

/* ---------- daftar & tabel ---------- */
QListWidget#macroList, QListWidget#flowPreview {{ background: transparent; border: none; }}
QListWidget#macroList::item {{ border: none; }}
QTableView#stepTable {{ background: transparent; border: none; gridline-color: transparent;
    selection-background-color: transparent; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: transparent; color: {MUTED}; padding: 6px 8px; border: none;
    border-bottom: 1px solid {_GLASS_EDGE_SOFT}; font-weight: 600; }}
QTableView, QListWidget, QTableWidget, QTreeWidget {{ background: rgba(0, 0, 0, 45);
    border: 1px solid {_GLASS_EDGE_SOFT}; border-radius: 10px;
    alternate-background-color: rgba(255, 255, 255, 8); color: {TEXT}; }}
QTableWidget#flowTable {{ background: transparent; border: none; }}
QTableWidget#flowTable::item {{ padding: 4px 6px; border-bottom: 1px solid rgba(255, 255, 255, 14); }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: rgba(242, 180, 90, 45);
    color: {TEXT}; }}
QTableCornerButton::section {{ background: transparent; border: none; }}

/* ---------- seksi lipat di editor ---------- */
QPushButton#sectionHeader, QPushButton#sectionHeader:checked {{ background: transparent;
    border: none; border-bottom: 1px solid {_GLASS_EDGE_SOFT}; border-radius: 0; padding: 6px 2px;
    font-weight: 600; text-align: left; color: {TEXT}; }}
QPushButton#sectionHeader:hover {{ color: white; background: transparent; }}
QFrame#previewBox {{ background: rgba(0, 0, 0, 70); border: 1px solid {_GLASS_EDGE_SOFT};
    border-radius: 10px; }}
QGroupBox {{ border: 1px solid {_GLASS_EDGE_SOFT}; border-radius: 10px; margin-top: 14px;
    padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {MUTED}; }}

/* ---------- log ---------- */
QPlainTextEdit#logView {{ background: rgba(0, 0, 0, 80); border: 1px solid {_GLASS_EDGE_SOFT};
    border-radius: 10px; font-family: Consolas, 'Cascadia Mono', monospace; font-size: 9pt;
    padding: 4px 6px; }}

/* ---------- area gulir transparan ---------- */
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QDialog QScrollArea > QWidget > QWidget {{ background: transparent; }}

/* ---------- lain-lain ---------- */
QSplitter {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 10px; }}
QSplitter::handle:vertical {{ height: 10px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 3px; }}
QScrollBar::handle:vertical {{ background: rgba(255, 255, 255, 45); border-radius: 4px;
    min-height: 24px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 3px; }}
QScrollBar::handle:horizontal {{ background: rgba(255, 255, 255, 45); border-radius: 4px;
    min-width: 24px; }}
QScrollBar::handle:hover {{ background: rgba(255, 255, 255, 75); }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: rgba(10, 4, 7, 120); color: {MUTED}; border-top: 1px solid
    {_GLASS_EDGE_SOFT}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {MUTED}; padding: 0 10px; }}
QMenu {{ background: #22131a; border: 1px solid #4a2a33; padding: 5px; border-radius: 8px; }}
QMenu::item {{ padding: 6px 22px 6px 14px; border-radius: 6px; color: {TEXT}; }}
QMenu::item:selected {{ background: rgba(240, 85, 122, 80); }}
QMenu::item:disabled {{ color: {DIM}; }}
QMenu::separator {{ height: 1px; background: #3a2229; margin: 4px 8px; }}
"""


def apply_dark_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Segoe UI Variable Text", "Segoe UI", "Inter"])
    font.setPointSizeF(9.5)
    app.setFont(font)
    pal = QPalette()
    text = QColor(TEXT)
    pal.setColor(QPalette.ColorRole.Window, QColor(PANEL_DIALOG))
    pal.setColor(QPalette.ColorRole.WindowText, text)
    pal.setColor(QPalette.ColorRole.Base, QColor("#160b0f"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(PANEL))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#24141a"))
    pal.setColor(QPalette.ColorRole.ToolTipText, text)
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(DIM))
    pal.setColor(QPalette.ColorRole.Text, text)
    pal.setColor(QPalette.ColorRole.Button, QColor("#2a171e"))
    pal.setColor(QPalette.ColorRole.ButtonText, text)
    pal.setColor(QPalette.ColorRole.BrightText, QColor(RECORD_RED))
    pal.setColor(QPalette.ColorRole.Link, QColor(GOLD))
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
             f"QTableView::indicator, QListWidget::indicator {{ width: 16px; height: 16px; "
             f"border-radius: 5px; border: 1px solid rgba(255, 255, 255, 70); "
             f"background: rgba(0, 0, 0, 60); }}\n"
             f"QTableView::indicator:checked, QListWidget::indicator:checked "
             f"{{ background: {OK_GREEN}; border-color: {OK_GREEN}; }}\n")
    app.setStyleSheet(STYLESHEET + extra)


RESOURCES = Path(__file__).resolve().parent / "resources"


def app_icon_path() -> Path | None:
    """Path logo aplikasi (assets/app_icon.png), atau None jika tidak ada."""
    from app.storage.settings import app_base_dir

    path = app_base_dir() / "assets" / "app_icon.png"
    return path if path.is_file() else None


def default_background_path() -> Path | None:
    """Gambar latar bawaan (assets/background.jpg), atau None jika tidak ada."""
    from app.storage.settings import app_base_dir

    path = app_base_dir() / "assets" / "background.jpg"
    return path if path.is_file() else None
