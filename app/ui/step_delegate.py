"""Penggambar baris step bergaya kartu untuk tabel daftar step.

Satu baris tabel digambar sebagai satu kartu membulat yang membentang di semua
kolom: pegangan geser + centang aktif, nomor, ikon + jenis, keterangan dua
baris dengan badge, dan tombol aksi (jalankan step ini, edit).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QModelIndex, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from app.ui import theme
from app.ui.step_list import ROLE_BADGES, ROLE_FLAGS, ROLE_ICON, ROLE_RUN_STATE, StepTableModel

ROW_HEIGHT = 54
HANDLE_W = 20
ACTION_SIZE = 26
ACTION_GAP = 6
RADIUS = 8.0

BADGE_COLORS = {
    "normal": (theme.BADGE_BG, theme.BADGE_FG),
    "muted": ("#14ffffff", "#9c8a8f"),
    "warn": ("#40F59E0B", theme.WARN_YELLOW),
    "error": (theme.ERROR_BADGE_BG, theme.ERROR_BADGE_FG),
}

STATE_STYLE = {  # isi, garis
    "mulai": (theme.RUNNING_BG, theme.OK_GREEN),
    "berhasil": (theme.SUCCESS_BG, "#9910B981"),
    "gagal": (theme.FAILED_BG, theme.RECORD_RED),
}


class StepRowDelegate(QStyledItemDelegate):
    runClicked = Signal(int)
    editClicked = Signal(int)

    # ------------------------------------------------------------ ukuran
    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        size = super().sizeHint(option, index)
        return QSize(size.width(), ROW_HEIGHT)

    @staticmethod
    def action_rects(cell: QRect) -> tuple[QRect, QRect]:
        y = cell.center().y() - ACTION_SIZE // 2
        right = cell.right() - 10
        edit = QRect(right - ACTION_SIZE, y, ACTION_SIZE, ACTION_SIZE)
        run = QRect(edit.left() - ACTION_GAP - ACTION_SIZE, y, ACTION_SIZE, ACTION_SIZE)
        return run, edit

    @staticmethod
    def _check_option(option: QStyleOptionViewItem) -> QStyleOptionViewItem:
        opt = QStyleOptionViewItem(option)
        opt.rect = option.rect.adjusted(HANDLE_W + 4, 0, 0, 0)
        return opt

    # ------------------------------------------------------------ gambar
    def _card_colors(self, option, index) -> tuple[QColor, QColor]:
        state = index.data(ROLE_RUN_STATE) or ""
        flags = index.data(ROLE_FLAGS) or {}
        fill, line = QColor(theme.PANEL_2), QColor(theme.BORDER_SOFT)
        if flags.get("error"):
            fill = QColor("#30E11D48")   # penanda utamanya garis merah di kiri (lihat _paint_card)
        if state in STATE_STYLE:
            fill, line = (QColor(c) for c in STATE_STYLE[state])
        if option.state & QStyle.StateFlag.State_Selected:
            fill = QColor(theme.ACCENT_BG)
            line = QColor(theme.ACCENT)
        return fill, line

    def _paint_card(self, painter: QPainter, option, index) -> None:
        col = index.column()
        last = index.model().columnCount() - 1
        r = QRectF(option.rect).adjusted(0, 3, 0, -3)
        extend = 2 * RADIUS + 4
        if col != 0:
            r.adjust(-extend, 0, 0, 0)
        if col != last:
            r.adjust(0, 0, extend, 0)
        fill, line = self._card_colors(option, index)
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(line, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        if col == 0 and (index.data(ROLE_FLAGS) or {}).get("error"):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.RECORD_RED))
            painter.drawRoundedRect(QRectF(r.left() + 1, r.top() + 6, 3.5, r.height() - 12),
                                    1.5, 1.5)
        painter.restore()

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        self._paint_card(painter, option, index)
        col = index.column()
        flags = index.data(ROLE_FLAGS) or {}
        enabled = flags.get("enabled", True)
        text_color = QColor(theme.TEXT if enabled else theme.DISABLED_FG)
        muted = QColor(theme.MUTED)
        rect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        if col == StepTableModel.COL_ENABLED:
            painter.setPen(muted)
            handle = QRect(rect.left() + 6, rect.top(), HANDLE_W, rect.height())
            painter.drawText(handle, Qt.AlignmentFlag.AlignCenter, "⠿")
            painter.restore()
            opt = self._check_option(option)
            self.initStyleOption(opt, index)
            opt.state &= ~QStyle.StateFlag.State_Selected
            opt.state &= ~QStyle.StateFlag.State_HasFocus
            opt.backgroundBrush = Qt.GlobalColor.transparent
            opt.text = ""
            widget = option.widget
            style = widget.style() if widget is not None else QApplication.style()
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)
            return

        if col == StepTableModel.COL_NO:
            painter.setPen(muted)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                             str(index.data(Qt.ItemDataRole.DisplayRole) or ""))
        elif col == StepTableModel.COL_TYPE:
            icon = str(index.data(ROLE_ICON) or "")
            icon_rect = QRect(rect.left() + 4, rect.top(), 22, rect.height())
            painter.setPen(QColor(theme.ACCENT) if enabled else muted)
            painter.drawText(icon_rect, Qt.AlignmentFlag.AlignCenter, icon)
            painter.setPen(text_color)
            text_rect = rect.adjusted(30, 0, -4, 0)
            label = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
            fm = QFontMetrics(option.font)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter,
                             fm.elidedText(label, Qt.TextElideMode.ElideRight, text_rect.width()))
        elif col == StepTableModel.COL_SUMMARY:
            self._paint_summary(painter, option, index, text_color)
        elif col == StepTableModel.COL_ACTIONS:
            run, edit = self.action_rects(rect)
            for box, glyph in ((run, "▶"), (edit, "✎")):
                painter.setPen(QPen(QColor(theme.BORDER), 1))
                painter.setBrush(QColor(theme.PANEL_3))
                painter.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
                painter.setPen(QColor(theme.TEXT))
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, glyph)
        painter.restore()

    def _paint_summary(self, painter: QPainter, option, index, color: QColor) -> None:
        rect = option.rect.adjusted(4, 7, -6, -7)
        font = QFont(option.font)
        fm = QFontMetrics(font)
        line1 = QRect(rect.left(), rect.top(), rect.width(), fm.height())
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(line1, Qt.AlignmentFlag.AlignVCenter,
                         fm.elidedText(text, Qt.TextElideMode.ElideRight, line1.width()))

        badges = index.data(ROLE_BADGES) or []
        if not badges:
            return
        small = QFont(font)
        small.setPointSizeF(max(7.0, font.pointSizeF() - 1.0))
        sfm = QFontMetrics(small)
        painter.setFont(small)
        x = rect.left()
        y = line1.bottom() + 5
        h = sfm.height() + 4
        for text, kind in badges:
            w = sfm.horizontalAdvance(text) + 12
            if x + w > rect.right():
                break
            bg, fg = BADGE_COLORS.get(kind, BADGE_COLORS["normal"])
            box = QRectF(x, y, w, h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor(fg))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            x += w + 6

    # ------------------------------------------------------------ klik
    def editorEvent(self, event, model, option, index) -> bool:  # noqa: N802
        col = index.column()
        if col == StepTableModel.COL_ENABLED:
            return super().editorEvent(event, model, self._check_option(option), index)
        if col == StepTableModel.COL_ACTIONS and event.type() in (
                QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonDblClick):
            run, edit = self.action_rects(option.rect)
            pos = event.position().toPoint()
            hit_run, hit_edit = run.contains(pos), edit.contains(pos)
            if not (hit_run or hit_edit):
                return False
            if event.type() == QEvent.Type.MouseButtonRelease \
                    and event.button() == Qt.MouseButton.LeftButton:
                (self.runClicked if hit_run else self.editClicked).emit(index.row())
            return True  # jangan sampai klik tombol mengubah pilihan/drag
        return super().editorEvent(event, model, option, index)
