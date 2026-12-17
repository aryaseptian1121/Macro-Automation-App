"""Overlay transparen seluruh layar untuk memilih satu titik atau kotak area.

Cara kerja:
1. Jendela MacroFlow dikecilkan, lalu seluruh desktop (semua monitor) difoto.
2. Satu jendela overlay dibuka per monitor, menampilkan foto itu dengan
   lapisan gelap tipis, garis bidik, kaca pembesar, dan koordinat.
3. Posisi selalu dibaca dari kursor Windows dalam piksel FISIK, jadi hasilnya
   tepat di monitor dengan skala berbeda dan koordinat negatif.

Kontrol: klik untuk memilih titik, tarik untuk memilih area, panah untuk
menggeser kursor 1 piksel (Shift = 10 piksel), Enter memilih titik di kursor,
Esc atau klik kanan untuk batal.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QKeyEvent, QMouseEvent,
                           QPainter, QPaintEvent, QPen)
from PySide6.QtWidgets import QWidget

from app.storage.logger import get_logger
from app.ui.theme import ACCENT

log = get_logger("picker")

MAGNIFY_SRC = 15        # piksel layar di kaca pembesar (ganjil, supaya ada piksel tengah)
MAGNIFY_ZOOM = 8
MIN_RECT = 4
SETTLE_MS = 350         # tunggu animasi minimize sebelum memotret layar


@dataclass
class PickResult:
    mode: str                   # point | rect
    x: int
    y: int
    w: int = 0
    h: int = 0
    shot: Any = None            # numpy BGR seluruh desktop, sebelum overlay muncul
    origin: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class MonitorRect:
    left: int
    top: int
    width: int
    height: int
    device: str = ""

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.left + self.width and self.top <= y < self.top + self.height


def normalize_rect(x1: int, y1: int, x2: int, y2: int) -> tuple[int, int, int, int]:
    """Kotak (left, top, w, h) dari dua titik sudut, termasuk piksel ujungnya."""
    left, top = min(x1, x2), min(y1, y2)
    return left, top, abs(x2 - x1) + 1, abs(y2 - y1) + 1


def capture_desktop() -> tuple[Any, tuple[int, int]]:
    """Foto seluruh desktop. Mengembalikan (gambar BGR, (left, top) virtual screen)."""
    import mss
    import numpy as np

    with mss.MSS() as sct:
        mon = sct.monitors[0]
        shot = sct.grab(mon)
        return np.ascontiguousarray(np.asarray(shot)[:, :, :3]), (mon["left"], mon["top"])


def _qimage(bgr: Any) -> QImage:
    h, w = bgr.shape[:2]
    img = QImage(bgr.data, w, h, int(bgr.strides[0]), QImage.Format.Format_BGR888)
    return img.copy()  # lepas dari buffer numpy


class PickerSurface(QWidget):
    """Satu jendela overlay yang menutupi satu monitor."""

    def __init__(self, picker: "ScreenPicker", monitor: MonitorRect, image: QImage) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.picker = picker
        self.monitor = monitor
        self.image = image
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ------------------------------------------------------- koordinat
    def _factor(self) -> tuple[float, float]:
        return (self.width() / max(1, self.monitor.width),
                self.height() / max(1, self.monitor.height))

    def to_local(self, x: float, y: float) -> QPointF:
        fx, fy = self._factor()
        return QPointF((x - self.monitor.left) * fx, (y - self.monitor.top) * fy)

    def from_local(self, pos: QPointF) -> tuple[int, int]:
        fx, fy = self._factor()
        return (int(self.monitor.left + pos.x() / fx), int(self.monitor.top + pos.y() / fy))

    def place(self) -> None:
        """Tutupi monitor ini tepat dalam piksel fisik."""
        screen = next((s for s in QGuiApplication.screens()
                       if s.name() == self.monitor.device), None)
        if screen is not None:
            self.setScreen(screen)
            self.setGeometry(screen.geometry())
        self.show()
        try:
            from app.core import winapi
            winapi.place_window(int(self.winId()), self.monitor.left, self.monitor.top,
                                self.monitor.width, self.monitor.height, activate=True)
        except Exception as exc:  # pragma: no cover - hanya jika winapi tidak ada
            log.debug("Overlay tidak bisa ditempatkan dengan koordinat fisik: %s", exc)

    # ---------------------------------------------------------- input
    def _cursor(self, event: QMouseEvent | None = None) -> tuple[int, int]:
        return self.picker.cursor_physical(self, event.position() if event else None)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self.picker.on_move(*self._cursor(event))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self.picker.cancel()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.picker.on_press(*self._cursor(event))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.picker.on_release(*self._cursor(event))

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.picker.cancel()
            return
        step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        moves = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
                 Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if key in moves:
            self.picker.nudge(*moves[key])
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.picker.confirm_at_cursor()

    # ----------------------------------------------------------- gambar
    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.drawImage(QRectF(self.rect()), self.image)
        p.fillRect(self.rect(), QColor(0, 0, 0, 70))
        pk = self.picker
        sel = pk.selection()
        if sel is not None:
            left, top, w, h = sel
            a, b = self.to_local(left, top), self.to_local(left + w, top + h)
            area = QRectF(a, b)
            p.drawImage(area, self.image, QRectF(left - self.monitor.left,
                                                 top - self.monitor.top, w, h))
            p.setPen(QPen(QColor(ACCENT), 2))
            p.drawRect(area)
        cx, cy = pk.cursor
        if self.monitor.contains(cx, cy):
            self._paint_crosshair(p, cx, cy)
            self._paint_magnifier(p, cx, cy, sel)
        self._paint_help(p)
        p.end()

    def _paint_crosshair(self, p: QPainter, cx: int, cy: int) -> None:
        c = self.to_local(cx + 0.5, cy + 0.5)
        p.setPen(QPen(QColor(255, 255, 255, 150), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(0, c.y()), QPointF(self.width(), c.y()))
        p.drawLine(QPointF(c.x(), 0), QPointF(c.x(), self.height()))

    def _paint_magnifier(self, p: QPainter, cx: int, cy: int,
                         sel: tuple[int, int, int, int] | None) -> None:
        half = MAGNIFY_SRC // 2
        size = MAGNIFY_SRC * MAGNIFY_ZOOM
        c = self.to_local(cx, cy)
        box_x = c.x() + 24 if c.x() + 24 + size < self.width() else c.x() - 24 - size
        box_y = c.y() + 24 if c.y() + 24 + size + 40 < self.height() else c.y() - 24 - size - 40
        box = QRectF(box_x, box_y, size, size)
        src = QRectF(cx - self.monitor.left - half, cy - self.monitor.top - half,
                     MAGNIFY_SRC, MAGNIFY_SRC)
        p.fillRect(box, QColor(20, 20, 20))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawImage(box, self.image, src)
        p.setPen(QPen(QColor(ACCENT), 1))
        mid = QRectF(box.x() + half * MAGNIFY_ZOOM, box.y() + half * MAGNIFY_ZOOM,
                     MAGNIFY_ZOOM, MAGNIFY_ZOOM)
        p.drawRect(mid)
        p.setPen(QPen(QColor(255, 255, 255), 2))
        p.drawRect(box)
        text = f"X {cx}   Y {cy}"
        if sel is not None:
            text += f"\n{sel[2]} × {sel[3]} px"
        label = QRectF(box.x(), box.bottom() + 4, size, 38)
        p.fillRect(label, QColor(20, 20, 20, 225))
        p.setPen(QColor(255, 255, 255))
        p.setFont(QFont("Segoe UI", 9))
        p.drawText(label, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_help(self, p: QPainter) -> None:
        text = self.picker.help_text()
        p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        metrics = p.fontMetrics()
        w = metrics.horizontalAdvance(text) + 32
        rect = QRect((self.width() - w) // 2, 16, w, metrics.height() + 14)
        p.setPen(QPen(QColor(ACCENT), 2))
        p.setBrush(QColor(20, 20, 20, 225))
        p.drawRoundedRect(rect, 8, 8)
        p.setPen(QColor(255, 255, 255))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class ScreenPicker(QObject):
    """Pemilih titik/area. Hasil lewat signal ``finished`` (PickResult atau None).

    Jendela ``host`` dikecilkan selama memilih. Mengembalikannya adalah tugas
    pemanggil (setelah info jendela di titik terpilih dibaca), lewat
    ``restore_host()``.
    """

    finished = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.mode = "point"
        self.hint = ""              # teks bantuan khusus (kosong = bawaan)
        self.cursor: tuple[int, int] = (0, 0)
        self.surfaces: list[PickerSurface] = []
        self._press: tuple[int, int] | None = None
        self._shot: Any = None
        self._origin: tuple[int, int] = (0, 0)
        self._host: QWidget | None = None
        self._host_state = Qt.WindowState.WindowNoState
        self.active = False
        # update() biasa tidak selalu menggambar ulang jendela frameless layar
        # penuh di Windows, jadi repaint() langsung, dibatasi ±60 kali/detik.
        self._repaint_timer = QTimer(self)
        self._repaint_timer.setSingleShot(True)
        self._repaint_timer.setInterval(15)
        self._repaint_timer.timeout.connect(self._repaint_all)

    # ----------------------------------------------------------- mulai
    def start(self, mode: str, host: QWidget | None, hint: str = "") -> None:
        if self.active:
            return
        self.active = True
        self.mode = mode
        self.hint = hint
        self._press = None
        self._host = host
        if host is not None:
            self._host_state = host.windowState()
            host.showMinimized()
        QTimer.singleShot(SETTLE_MS, self._open)

    def _open(self) -> None:
        try:
            shot, origin = capture_desktop()
            from app.core import winapi
            monitors = [MonitorRect(m.left, m.top, m.width, m.height, m.device)
                        for m in winapi.monitors()]
            self.cursor = winapi.cursor_pos()
        except Exception as exc:
            log.error("Layar tidak bisa diambil untuk memilih: %s", exc)
            self._finish(None)
            return
        self.open_with(shot, origin, monitors)

    def open_with(self, shot: Any, origin: tuple[int, int],
                  monitors: list[MonitorRect]) -> None:
        """Tampilkan overlay dari foto desktop yang sudah ada (juga dipakai tes)."""
        self._shot, self._origin = shot, origin
        ox, oy = origin
        for mon in monitors:
            part = shot[mon.top - oy:mon.top - oy + mon.height,
                        mon.left - ox:mon.left - ox + mon.width]
            surface = PickerSurface(self, mon, _qimage(part))
            self.surfaces.append(surface)
            surface.place()
        target = next((s for s in self.surfaces if s.monitor.contains(*self.cursor)),
                      self.surfaces[0] if self.surfaces else None)
        if target is not None:
            target.raise_()
            target.activateWindow()
            target.setFocus()
            target.grabKeyboard()

    # ------------------------------------------------------- koordinat
    def cursor_physical(self, surface: PickerSurface, local: QPointF | None) -> tuple[int, int]:
        try:
            from app.core import winapi
            pos = winapi.cursor_pos()
            if any(s.monitor.contains(*pos) for s in self.surfaces):
                return pos
        except Exception:
            pass
        if local is not None:
            return surface.from_local(local)
        return self.cursor

    def selection(self) -> tuple[int, int, int, int] | None:
        if self.mode != "rect" or self._press is None:
            return None
        return normalize_rect(*self._press, *self.cursor)

    def help_text(self) -> str:
        if self.hint:
            return self.hint
        if self.mode == "rect":
            return "Tarik kotak area   ·   Esc / klik kanan = batal"
        return ("Klik titik target   ·   panah = geser 1 px   ·   Enter = pilih   ·   "
                "Esc = batal")

    # ------------------------------------------------------------ input
    def _refresh(self) -> None:
        if not self._repaint_timer.isActive():
            self._repaint_timer.start()

    def _repaint_all(self) -> None:
        for s in self.surfaces:
            if s.isVisible():
                s.repaint()

    def on_move(self, x: int, y: int) -> None:
        self.cursor = (x, y)
        self._refresh()

    def on_press(self, x: int, y: int) -> None:
        self.cursor = (x, y)
        if self.mode == "rect":
            self._press = (x, y)
            self._refresh()
        else:
            self._done(PickResult("point", x, y))

    def on_release(self, x: int, y: int) -> None:
        self.cursor = (x, y)
        if self.mode != "rect" or self._press is None:
            return
        left, top, w, h = normalize_rect(*self._press, x, y)
        self._press = None
        if w < MIN_RECT or h < MIN_RECT:
            self._refresh()  # terlalu kecil: anggap belum memilih
            return
        self._done(PickResult("rect", left, top, w, h))

    def nudge(self, dx: int, dy: int) -> None:
        x, y = self.cursor[0] + dx, self.cursor[1] + dy
        try:
            from app.core import winapi
            winapi.set_cursor_pos(x, y)
        except Exception:
            pass
        self.on_move(x, y)

    def confirm_at_cursor(self) -> None:
        if self.mode == "point":
            self._done(PickResult("point", *self.cursor))

    def cancel(self) -> None:
        self._finish(None)

    # ------------------------------------------------------------ selesai
    def _done(self, result: PickResult) -> None:
        result.shot, result.origin = self._shot, self._origin
        self._finish(result)

    def _close_surfaces(self) -> None:
        self._repaint_timer.stop()
        for s in self.surfaces:
            s.releaseKeyboard()
            s.close()
        self.surfaces = []

    def _finish(self, result: PickResult | None) -> None:
        if not self.active:
            return
        self.active = False
        self._close_surfaces()
        self._shot = None
        # Beri waktu overlay benar-benar hilang sebelum jendela di titik dibaca.
        QTimer.singleShot(150, lambda: self.finished.emit(result))

    def restore_host(self) -> None:
        host, self._host = self._host, None
        if host is None:
            return
        state = self._host_state & ~Qt.WindowState.WindowMinimized
        host.setWindowState(state | Qt.WindowState.WindowActive)
        host.show()
        host.raise_()
        host.activateWindow()


class TargetMarker(QWidget):
    """Lingkaran sorot sesaat di titik layar (koordinat fisik), tembus klik."""

    SIZE = 72

    def __init__(self, ok: bool = True) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.ok = ok
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(self.SIZE, self.SIZE)

    def show_at(self, x: int, y: int, duration_ms: int = 1800) -> None:
        self.show()
        try:
            from app.core import winapi
            side = int(round(self.SIZE * winapi.scale_at(x, y)))
            winapi.place_window(int(self.winId()), x - side // 2, y - side // 2, side, side)
        except Exception as exc:  # pragma: no cover
            log.debug("Penanda tidak bisa ditempatkan: %s", exc)
        QTimer.singleShot(duration_ms, self.close)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(70, 200, 120) if self.ok else QColor(230, 70, 70)
        w, h = self.width(), self.height()
        c = QPointF(w / 2, h / 2)
        p.setPen(QPen(QColor(0, 0, 0, 160), 5))
        p.drawEllipse(c, w / 2 - 6, h / 2 - 6)
        p.setPen(QPen(color, 3))
        p.drawEllipse(c, w / 2 - 6, h / 2 - 6)
        p.drawLine(QPointF(c.x(), 4), QPointF(c.x(), h - 4))
        p.drawLine(QPointF(4, c.y()), QPointF(w - 4, c.y()))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(c, 3, 3)
        p.end()


__all__ = ["PickResult", "ScreenPicker", "TargetMarker", "MonitorRect", "normalize_rect",
           "capture_desktop"]
