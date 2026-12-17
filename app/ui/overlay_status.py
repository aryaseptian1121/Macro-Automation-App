"""Penanda status kecil yang selalu di atas, untuk saat jendela utama mengecil.

Menampilkan hitung mundur besar di tengah layar dan pita status
("● Merekam — F9 stop · F10 jeda") di atas layar. Jendela ini tembus klik
(tidak menerima input) dan tidak mengambil fokus, jadi tidak mengganggu
aplikasi target maupun perekaman.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QWidget

from app.ui.theme import ACCENT, RECORD_RED

_FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
          | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput
          | Qt.WindowType.WindowDoesNotAcceptFocus)


class _OverlayLabel(QLabel):
    def __init__(self) -> None:
        super().__init__(None, _FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)


class StatusOverlay:
    def __init__(self) -> None:
        self.banner = _OverlayLabel()
        self.counter = _OverlayLabel()

    def _place(self, widget: QWidget, center: bool) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        widget.adjustSize()
        x = geo.x() + (geo.width() - widget.width()) // 2
        y = geo.y() + (geo.height() - widget.height()) // 2 if center else geo.y() + 8
        widget.move(x, y)

    def show_banner(self, text: str, color: str = RECORD_RED) -> None:
        self.banner.setText(text)
        self.banner.setStyleSheet(
            f"QLabel {{ background: rgba(20,20,20,215); color: white; border: 2px solid {color};"
            " border-radius: 8px; padding: 6px 14px; font-size: 11pt; font-weight: bold; }")
        self._place(self.banner, center=False)
        self.banner.show()
        self.banner.raise_()

    def hide_banner(self) -> None:
        self.banner.hide()

    def show_countdown(self, n: int) -> None:
        if n <= 0:
            self.counter.hide()
            return
        self.counter.setText(f"{n}")
        self.counter.setStyleSheet(
            f"QLabel {{ background: rgba(20,20,20,200); color: white; border: 3px solid {ACCENT};"
            " border-radius: 20px; padding: 10px 44px; font-size: 64pt; font-weight: bold; }")
        self._place(self.counter, center=True)
        self.counter.show()
        self.counter.raise_()

    def hide_all(self) -> None:
        self.banner.hide()
        self.counter.hide()
