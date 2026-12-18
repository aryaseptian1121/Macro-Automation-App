"""Tampilan item di daftar flow: kartu kaca dengan titik status, nama,
ringkasan ("13 langkah • 2 mnt lalu"), dan tombol ▶ untuk langsung menjalankan."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QCursor, QFont, QLinearGradient, QPainter, QPen,
                           QPolygonF)
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from app.ui.theme import DISABLED_FG, GOLD, MUTED, OK_GREEN, RECORD_RED, TEXT, WARN_YELLOW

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
    "": "#8a777c",
}

ITEM_HEIGHT = 58
PLAY_SIZE = 30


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


def relative_when(when: datetime | None, now: datetime | None = None) -> str:
    """'Baru saja', '2 mnt lalu', '1 jam lalu', 'Kemarin', '3 hari lalu', atau tanggal."""
    if when is None:
        return ""
    now = now or datetime.now()
    seconds = (now - when).total_seconds()
    if seconds < 60:
        return "Baru saja"
    if seconds < 3600:
        return f"{int(seconds // 60)} mnt lalu"
    if when.date() == now.date():
        return f"{int(seconds // 3600)} jam lalu"
    days = (now.date() - when.date()).days
    if days == 1:
        return "Kemarin"
    if days < 7:
        return f"{days} hari lalu"
    return when.strftime("%d/%m/%Y")


def parse_when(iso: str = "", timestamp: float = 0.0) -> datetime | None:
    if iso:
        try:
            return datetime.fromisoformat(iso)
        except ValueError:
            pass
    if timestamp > 0:
        try:
            return datetime.fromtimestamp(timestamp)
        except (OSError, OverflowError, ValueError):
            return None
    return None


def macro_subtitle(step_count: int, status: str, last_time: str) -> str:
    parts = [f"{step_count} Step", STATUS_TEXT.get(status, status)]
    when = format_when(last_time)
    if when:
        parts.append(when)
    return " · ".join(parts)


def flow_subtitle(step_count: int, last_time: str = "", modified: float = 0.0,
                  now: datetime | None = None) -> str:
    """Ringkasan kartu flow: '13 langkah • 2 mnt lalu' (waktu run terakhir/diubah)."""
    parts = [f"{step_count} langkah"]
    when = relative_when(parse_when(last_time, modified), now)
    if when:
        parts.append(when)
    return " • ".join(parts)


class MacroItemDelegate(QStyledItemDelegate):
    """Kartu flow. Klik tombol ▶ memancarkan ``playClicked(folder)``."""

    playClicked = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pressed_play: str | None = None

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 (API Qt)
        return QSize(option.rect.width(), ITEM_HEIGHT + 6)

    @staticmethod
    def play_rect(item_rect: QRect) -> QRect:
        r = item_rect.adjusted(3, 3, -3, -3)
        return QRect(r.right() - 10 - PLAY_SIZE, r.center().y() - PLAY_SIZE // 2 + 1,
                     PLAY_SIZE, PLAY_SIZE)

    def editorEvent(self, event, model, option, index) -> bool:  # noqa: N802
        kind = event.type()
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                    QEvent.Type.MouseButtonDblClick):
            if index.data(ROLE_ERROR):
                return super().editorEvent(event, model, option, index)
            inside = self.play_rect(option.rect).contains(event.position().toPoint())
            folder = str(index.data(ROLE_FOLDER) or "")
            if kind == QEvent.Type.MouseButtonPress:
                self._pressed_play = folder if inside else None
                return inside
            if kind == QEvent.Type.MouseButtonDblClick:
                return inside
            pressed, self._pressed_play = self._pressed_play, None
            if inside and pressed == folder:
                self.playClicked.emit(folder)
                return True
            if pressed is not None:
                return True
        return super().editorEvent(event, model, option, index)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        rect = QRectF(option.rect).adjusted(3, 3, -3, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)

        # kartu kaca
        if selected:
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor(242, 180, 90, 70))
            grad.setColorAt(1.0, QColor(159, 18, 57, 90))
            painter.setBrush(grad)
            painter.setPen(QPen(QColor(GOLD), 1.2))
        elif hover:
            painter.setBrush(QColor(255, 255, 255, 30))
            painter.setPen(QPen(QColor(255, 255, 255, 50), 1))
        else:
            painter.setBrush(QColor(255, 255, 255, 16))
            painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.drawRoundedRect(rect, 12, 12)

        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        error = str(index.data(ROLE_ERROR) or "")
        subtitle = error or str(index.data(ROLE_SUBTITLE) or "")
        status = str(index.data(ROLE_STATUS) or "")

        r = option.rect.adjusted(3, 3, -3, -3)
        # titik status di kiri
        dot = 8
        cy = r.top() + 20
        color = QColor(RECORD_RED if error else STATUS_COLOR.get(status, "#8a777c"))
        if selected and not error:
            color = QColor(GOLD)
        glow = QColor(color)
        glow.setAlpha(70)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QRectF(r.left() + 12 - 3, cy - dot / 2 - 3, dot + 6, dot + 6))
        painter.setBrush(color)
        painter.drawEllipse(QRectF(r.left() + 12, cy - dot / 2, dot, dot))

        play = self.play_rect(option.rect)
        text_left = r.left() + 12 + dot + 10
        text_right = (play.left() - 8) if not error else r.right() - 10
        name_rect = QRect(text_left, r.top() + 9, text_right - text_left, 20)
        sub_rect = QRect(text_left, r.top() + 29, text_right - text_left, 18)

        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(TEXT if enabled else DISABLED_FG))
        shown = ("⚠ " if error else "") + name
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(shown, Qt.TextElideMode.ElideRight,
                                                          name_rect.width()))
        small = QFont(option.font)
        small.setPointSizeF(max(7.0, option.font.pointSizeF() - 1.0))
        painter.setFont(small)
        painter.setPen(QColor(RECORD_RED if error else MUTED))
        painter.drawText(sub_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(subtitle, Qt.TextElideMode.ElideRight,
                                                          sub_rect.width()))

        if not error:
            over_play = False
            widget = option.widget
            if hover and widget is not None and hasattr(widget, "viewport"):
                pos: QPoint = widget.viewport().mapFromGlobal(QCursor.pos())
                over_play = play.contains(pos)
            pr = QRectF(play)
            painter.setPen(QPen(QColor(255, 255, 255, 70 if not over_play else 140), 1))
            painter.setBrush(QColor(245, 158, 11, 120) if over_play
                             else QColor(255, 255, 255, 26))
            painter.drawRoundedRect(pr, 9, 9)
            tri = 9
            cx, cyy = pr.center().x() + 1.5, pr.center().y()
            poly = QPolygonF([QPointF(cx - tri * 0.45, cyy - tri * 0.55),
                              QPointF(cx - tri * 0.45, cyy + tri * 0.55),
                              QPointF(cx + tri * 0.6, cyy)])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(TEXT if enabled else DISABLED_FG))
            painter.drawPolygon(poly)
        painter.restore()
