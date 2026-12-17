"""Tampilan item di daftar macro: nama, ringkasan, dan titik status run terakhir."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from app.ui.theme import (ACCENT, ACCENT_BG, BORDER, DISABLED_FG, MUTED, OK_GREEN, PANEL_2,
                          PANEL_3, RECORD_RED, TEXT, WARN_YELLOW)

ROLE_FOLDER = Qt.ItemDataRole.UserRole
ROLE_CATEGORY = Qt.ItemDataRole.UserRole + 1
ROLE_SUBTITLE = Qt.ItemDataRole.UserRole + 2
ROLE_STATUS = Qt.ItemDataRole.UserRole + 3
ROLE_ERROR = Qt.ItemDataRole.UserRole + 4

STATUS_TEXT = {
    "berhasil": "Berhasil",
    "gagal": "Gagal",
    "dihentikan": "Dihentikan",
    "": "Belum dijalankan",
}
STATUS_COLOR = {
    "berhasil": OK_GREEN,
    "gagal": RECORD_RED,
    "dihentikan": WARN_YELLOW,
    "": DISABLED_FG,
}

ITEM_HEIGHT = 50


def format_when(iso: str, now: datetime | None = None) -> str:
    """'14:32' untuk hari ini, '16/12 14:32' untuk hari lain, '' jika kosong/tidak valid."""
    if not iso:
        return ""
    try:
        when = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    now = now or datetime.now()
    if when.date() == now.date():
        return when.strftime("%H:%M")
    return when.strftime("%d/%m %H:%M")


def macro_subtitle(step_count: int, status: str, last_time: str) -> str:
    parts = [f"{step_count} Step", STATUS_TEXT.get(status, status)]
    when = format_when(last_time)
    if when:
        parts.append(when)
    return " · ".join(parts)


class MacroItemDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:  # noqa: N802 (API Qt)
        return QSize(option.rect.width(), ITEM_HEIGHT + 4)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        if selected:
            painter.setPen(QPen(QColor(ACCENT), 1))
            painter.setBrush(QColor(ACCENT_BG))
        elif hover:
            painter.setPen(QPen(QColor(BORDER), 1))
            painter.setBrush(QColor(PANEL_3))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(PANEL_2))
        painter.drawRoundedRect(rect, 8, 8)

        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        error = str(index.data(ROLE_ERROR) or "")
        subtitle = error or str(index.data(ROLE_SUBTITLE) or "")
        status = str(index.data(ROLE_STATUS) or "")

        r = option.rect
        dot = 9
        text_left = r.left() + 14
        text_right = r.right() - 14 - dot - 8
        name_rect = QRect(text_left, r.top() + 8, text_right - text_left, 18)
        sub_rect = QRect(text_left, r.top() + 27, text_right - text_left, 16)

        font = QFont(option.font)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(TEXT if enabled else DISABLED_FG))
        shown = ("⚠ " if error else "") + name
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(shown, Qt.TextElideMode.ElideRight,
                                                          name_rect.width()))
        small = QFont(option.font)
        small.setPointSizeF(max(7.0, option.font.pointSizeF() - 0.5))
        painter.setFont(small)
        painter.setPen(QColor(RECORD_RED if error else MUTED))
        painter.drawText(sub_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(subtitle, Qt.TextElideMode.ElideRight,
                                                          sub_rect.width()))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(STATUS_COLOR.get(status, DISABLED_FG)))
        cy = r.top() + r.height() // 2
        painter.drawEllipse(QRectF(r.right() - 14 - dot, cy - dot / 2, dot, dot))
        painter.restore()
