"""Mengubah titik atau area yang dipilih di layar menjadi parameter step.

Dipakai oleh overlay picker di editor. Bagian yang membaca Windows (jendela
dan elemen UIA di titik) dipisah dari bagian yang menyusun parameter, supaya
penyusunan parameter bisa dites dengan data buatan.
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core import image_match as im
from app.core.schema import DEFAULT_LOCATOR_ORDER
from app.storage.logger import get_logger

log = get_logger("picker")

CROP_SIZE = 64     # sama dengan potongan saat merekam
UIA_TIMEOUT_S = 3.0


@dataclass
class PointInfo:
    """Jendela dan elemen UIA di titik layar yang dipilih."""
    window_title: str = ""
    window_process: str = ""
    window_class: str = ""
    win_left: int = 0
    win_top: int = 0
    has_window: bool = False
    uia: dict[str, Any] = field(default_factory=dict)
    scale: float = 0.0


def read_point_info(x: int, y: int) -> PointInfo:
    """Baca jendela dan elemen UIA di titik layar (x, y). Jendela MacroFlow diabaikan."""
    from app.core import winapi

    info = PointInfo(scale=winapi.scale_at(x, y))
    hwnd = winapi.window_from_point(x, y)
    if hwnd and not winapi.is_own_window(hwnd):
        win = winapi.window_info(hwnd)
        if win is not None:
            info.has_window = True
            info.window_title, info.window_process = win.title, win.process
            info.window_class = win.class_name
            info.win_left, info.win_top = win.left, win.top
    if info.has_window:
        info.uia = _uia_at(x, y)
    return info


def _uia_at(x: int, y: int) -> dict[str, Any]:
    # UIA dibaca di thread sendiri dengan batas waktu: aplikasi target yang
    # macet tidak boleh membekukan MacroFlow.
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            from app.core.uia import UiaClient
            box["value"] = UiaClient().element_at(x, y)
        except Exception as exc:
            log.debug("UIA di titik pilihan gagal dibaca: %s", exc)

    t = threading.Thread(target=work, name="uia-pilih", daemon=True)
    t.start()
    t.join(UIA_TIMEOUT_S)
    if t.is_alive():
        log.warning("Info elemen UIA tidak terbaca dalam %g detik, dilewati.", UIA_TIMEOUT_S)
    return box.get("value") or {}


def _unique_asset(macro_dir: Path, prefix: str) -> tuple[Path, str]:
    name = f"{prefix}_{uuid.uuid4().hex[:10]}.png"
    return macro_dir / "assets" / name, f"assets/{name}"


def save_crop(shot: Any, origin: tuple[int, int], left: int, top: int, width: int,
              height: int, macro_dir: Path, prefix: str = "gambar") -> str:
    """Simpan area layar (koordinat fisik) dari screenshot sebagai PNG di assets macro."""
    ox, oy = origin
    h, w = shot.shape[:2]
    x0, y0 = max(0, left - ox), max(0, top - oy)
    x1, y1 = min(w, left - ox + width), min(h, top - oy + height)
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise im.ImageError("area yang dipilih terlalu kecil atau di luar layar")
    path, rel = _unique_asset(macro_dir, prefix)
    im.write_png(path, shot[y0:y1, x0:x1, :3])
    return rel


def point_target_params(x: int, y: int, info: PointInfo, shot: Any | None,
                        origin: tuple[int, int], macro_dir: Path | None,
                        params: dict[str, Any]) -> dict[str, Any]:
    """Parameter target baru untuk titik (x, y), seperti hasil rekaman klik."""
    p: dict[str, Any] = {"pos": {"x": int(x), "y": int(y)}}
    if info.has_window:
        p.update({
            "rel_pos": {"x": int(x - info.win_left), "y": int(y - info.win_top)},
            "window_title": info.window_title, "window_process": info.window_process,
            "window_class": info.window_class,
        })
    else:
        p.update({"rel_pos": {"x": 0, "y": 0}, "window_title": "", "window_process": "",
                  "window_class": ""})
    uia = info.uia if info.has_window else {}
    p["uia_automation_id"] = str(uia.get("automation_id", ""))
    p["uia_name"] = str(uia.get("name", ""))
    p["uia_control_type"] = str(uia.get("control_type", ""))
    rect = uia.get("rect")
    if (isinstance(rect, (tuple, list)) and len(rect) == 4
            and rect[0] <= x < rect[2] and rect[1] <= y < rect[3]):
        p["uia_offset"] = {"x": int(x - rect[0]), "y": int(y - rect[1])}
        p["uia_size"] = {"x": int(rect[2] - rect[0]), "y": int(rect[3] - rect[1])}
    else:
        p["uia_offset"] = {"x": 0, "y": 0}
        p["uia_size"] = {"x": 0, "y": 0}
    if shot is not None and macro_dir is not None:
        ox, oy = origin
        crop, (cx, cy) = im.crop_around(shot[:, :, :3], int(x - ox), int(y - oy), CROP_SIZE)
        path, rel = _unique_asset(macro_dir, "klik")
        im.write_png(path, crop)
        p["image"] = rel
        p["image_offset"] = {"x": int(cx), "y": int(cy)}
        p["image_scale"] = round(float(info.scale), 3) if info.scale > 0 else 0.0
    if info.has_window:
        order = [m for m in params.get("locator_order") or [] if m != "absolute"]
        p["locator_order"] = order if "relative" in order else list(DEFAULT_LOCATOR_ORDER)
    else:
        p["locator_order"] = ["image", "absolute"] if "image" in p else ["absolute"]
    return p


def image_target_params(left: int, top: int, width: int, height: int, rel_image: str,
                        scale: float, params: dict[str, Any]) -> dict[str, Any]:
    """Parameter setelah gambar template diambil dari area layar.

    Titik klik di dalam gambar: posisi target step sekarang jika berada di
    dalam area, selain itu titik tengah area.
    """
    pos = params.get("pos") if isinstance(params.get("pos"), dict) else {}
    px, py = int(pos.get("x", 0)), int(pos.get("y", 0))
    if left <= px < left + width and top <= py < top + height:
        off = {"x": px - left, "y": py - top}
    else:
        off = {"x": width // 2, "y": height // 2}
    p: dict[str, Any] = {"image": rel_image, "image_offset": off,
                         "image_scale": round(float(scale), 3) if scale > 0 else 0.0}
    order = list(params.get("locator_order") or [])
    if order and "image" not in order:
        insert_at = order.index("uia") + 1 if "uia" in order else 0
        order.insert(insert_at, "image")
        p["locator_order"] = order
    return p
