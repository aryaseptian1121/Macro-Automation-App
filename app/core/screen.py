"""Mengambil gambar layar (koordinat fisik) untuk OCR dan step tunggu."""
from __future__ import annotations

import threading
from typing import Any

_local = threading.local()

Rect = tuple[int, int, int, int]  # left, top, width, height


def grab(left: int, top: int, width: int, height: int) -> Any:
    """Gambar BGR (numpy) area layar. Instance mss dibuat per thread."""
    import mss
    import numpy as np

    sct = getattr(_local, "sct", None)
    if sct is None:
        sct = mss.MSS()
        _local.sct = sct
    shot = sct.grab({"left": int(left), "top": int(top), "width": int(width),
                     "height": int(height)})
    return np.ascontiguousarray(np.asarray(shot)[:, :, :3])


def primary_rect() -> Rect:
    from app.core import winapi
    for m in winapi.monitors():
        if m.primary:
            return m.left, m.top, m.width, m.height
    vl, vt, vw, vh = winapi.virtual_screen()
    return vl, vt, vw, vh


def area_rect(area: Any) -> Rect:
    """Kotak dari parameter ``area``. Lebar/tinggi 0 = seluruh layar utama."""
    if isinstance(area, dict) and int(area.get("w", 0)) > 0 and int(area.get("h", 0)) > 0:
        return int(area.get("x", 0)), int(area.get("y", 0)), int(area["w"]), int(area["h"])
    return primary_rect()


def pixel(x: int, y: int) -> tuple[int, int, int]:
    """Warna (R, G, B) piksel di titik layar."""
    img = grab(x, y, 1, 1)
    b, g, r = (int(v) for v in img[0, 0])
    return r, g, b
