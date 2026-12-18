"""Efek kaca buram (glassmorphism) untuk jendela utama.

Qt tidak punya ``backdrop-filter`` seperti CSS, jadi efeknya dibuat sendiri:

* ``Backdrop`` memegang gambar latar dalam dua versi seukuran jendela: tajam
  (digambar jendela utama) dan buram (dipakai panel kaca).
* ``GlassFrame`` menggambar potongan versi buram tepat di bawah posisinya,
  lalu lapisan warna gelap transparan, kilau tipis di atas, dan garis tepi.
  Hasilnya panel terlihat seperti kaca buram di atas latar.

Panel di luar jendela utama (dialog) otomatis memakai warna gelap biasa.
"""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import QFrame, QWidget

from app.storage.logger import get_logger

log = get_logger("ui")

# Ukuran sisi panjang gambar sumber versi buram (kecil = buram + ringan).
BLUR_SOURCE_WIDTH = 320
BLUR_SIGMA = 6.0

# Lapisan di atas gambar latar tajam supaya teks tetap terbaca.
WINDOW_SHADE = QColor(8, 3, 6, 70)

GLASS_RADIUS = 16.0
GLASS_STYLES = {
    # nama: (warna lapisan, alpha kilau atas, warna tepi)
    "panel": (QColor(24, 10, 16, 150), 16, QColor(255, 255, 255, 30)),
    "card": (QColor(28, 12, 18, 140), 18, QColor(255, 255, 255, 34)),
    "inner": (QColor(12, 5, 9, 120), 8, QColor(255, 255, 255, 22)),
}
FALLBACK_FILL = QColor("#1c1215")


def blur_image(image: QImage, width: int = BLUR_SOURCE_WIDTH,
               sigma: float = BLUR_SIGMA) -> QImage:
    """Versi kecil dan buram dari ``image``; diperbesar lagi saat digambar."""
    if image.isNull():
        return QImage()
    small = image.scaledToWidth(max(16, width), Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QImage.Format.Format_RGB888)
    try:
        import cv2
        import numpy as np

        w, h, stride = small.width(), small.height(), small.bytesPerLine()
        arr = np.frombuffer(small.constBits(), np.uint8, count=stride * h)
        arr = arr.reshape(h, stride)[:, : w * 3].reshape(h, w, 3).copy()
        arr = cv2.GaussianBlur(arr, (0, 0), sigma)
        out = QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888)
        return out.copy()  # lepas dari buffer numpy
    except Exception as exc:  # cv2 tidak ada: perkecil-perbesar saja
        log.debug("Blur OpenCV tidak tersedia (%s); pakai skala.", exc)
        tiny = small.scaledToWidth(max(8, width // 6), Qt.TransformationMode.SmoothTransformation)
        return tiny.scaled(small.size(), Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)


def cover(image: QImage, size: QSize) -> QPixmap:
    """Skala ``image`` memenuhi ``size`` (dipotong di tengah, rasio tetap)."""
    if image.isNull() or size.isEmpty():
        return QPixmap()
    scaled = image.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                          Qt.TransformationMode.SmoothTransformation)
    x = max(0, (scaled.width() - size.width()) // 2)
    y = max(0, (scaled.height() - size.height()) // 2)
    return QPixmap.fromImage(scaled.copy(x, y, size.width(), size.height()))


class Backdrop:
    """Gambar latar jendela dalam versi tajam dan buram, seukuran jendela."""

    def __init__(self) -> None:
        self.source = QImage()
        self.blur_source = QImage()
        self.path: Path | None = None
        self.sharp = QPixmap()
        self.blurred = QPixmap()
        self._size = QSize()

    @property
    def loaded(self) -> bool:
        return not self.source.isNull()

    def load(self, path: Path | None) -> bool:
        image = QImage(str(path)) if path is not None else QImage()
        if image.isNull():
            self.source = QImage()
            self.blur_source = QImage()
            self.path = None
            self.sharp = self.blurred = QPixmap()
            return False
        self.source = image
        self.blur_source = blur_image(image)
        self.path = Path(path) if path is not None else None
        size, self._size = self._size, QSize()
        if size.isValid():
            self.resize(size)
        return True

    def resize(self, size: QSize) -> None:
        if size == self._size or not self.loaded:
            self._size = QSize(size)
            return
        self._size = QSize(size)
        self.sharp = cover(self.source, size)
        self.blurred = cover(self.blur_source, size)


def window_backdrop(widget: QWidget) -> Backdrop | None:
    backdrop = getattr(widget.window(), "backdrop", None)
    return backdrop if isinstance(backdrop, Backdrop) and backdrop.loaded else None


class GlassFrame(QFrame):
    """Panel kaca buram. ``style``: panel, card, atau inner."""

    def __init__(self, style: str = "panel", parent: QWidget | None = None,
                 radius: float = GLASS_RADIUS) -> None:
        super().__init__(parent)
        self.glass_style = style if style in GLASS_STYLES else "panel"
        self.radius = radius
        self.setObjectName("glass")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event) -> None:  # noqa: N802 (API Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self.radius, self.radius)
        tint, shine, edge = GLASS_STYLES[self.glass_style]

        backdrop = window_backdrop(self)
        if backdrop is not None and not backdrop.blurred.isNull():
            painter.save()
            painter.setClipPath(path)
            origin = self.mapTo(self.window(), QPoint(0, 0))
            painter.drawPixmap(0, 0, backdrop.blurred, origin.x(), origin.y(),
                               self.width(), self.height())
            painter.restore()
            painter.fillPath(path, tint)
        else:
            painter.fillPath(path, FALLBACK_FILL)

        if shine:
            grad = QLinearGradient(0, 0, 0, min(90.0, rect.height()))
            grad.setColorAt(0.0, QColor(255, 255, 255, shine))
            grad.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillPath(path, grad)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.end()


def paint_window_backdrop(widget: QWidget, backdrop: Backdrop | None,
                          fallback: QColor) -> None:
    """Gambar latar jendela (dipanggil dari paintEvent jendela utama)."""
    painter = QPainter(widget)
    if backdrop is not None and backdrop.loaded and not backdrop.sharp.isNull():
        painter.drawPixmap(0, 0, backdrop.sharp)
        painter.fillRect(widget.rect(), WINDOW_SHADE)
    else:
        painter.fillRect(widget.rect(), fallback)
    painter.end()


# ------------------------------------------------------------------ Windows 11
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36


def _colorref(color: QColor) -> int:
    return color.red() | (color.green() << 8) | (color.blue() << 16)


def style_title_bar(widget: QWidget, caption: str = "#160a0e", text: str = "#f2e8ea",
                    border: str = "#3a1820") -> bool:
    """Title bar gelap dengan warna senada (Windows 11). True jika berhasil."""
    if sys.platform != "win32":
        return False
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        ok = True
        for attr, value in ((DWMWA_USE_IMMERSIVE_DARK_MODE, 1),
                            (DWMWA_CAPTION_COLOR, _colorref(QColor(caption))),
                            (DWMWA_TEXT_COLOR, _colorref(QColor(text))),
                            (DWMWA_BORDER_COLOR, _colorref(QColor(border)))):
            val = ctypes.c_int(value)
            res = dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
            ok = ok and res == 0
        return ok
    except (AttributeError, OSError) as exc:
        log.debug("Warna title bar tidak bisa diatur: %s", exc)
        return False
