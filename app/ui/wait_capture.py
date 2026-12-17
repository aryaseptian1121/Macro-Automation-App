"""Fitur "tunggu loading" saat merekam (hotkey F8).

Alur: rekaman dijeda → pengguna menarik kotak di sekitar tombol/teks yang
baru muncul → MacroFlow membaca teks di kotak itu (OCR) → pengguna memilih
"tunggu gambar ini" atau "tunggu teks ini" → step tunggu disisipkan ke
rekaman → rekaman dilanjutkan.

Saat diputar, step ini menunggu sampai gambar/teks tersebut muncul (paling
lama ``WAIT_TIMEOUT_S`` detik) sebelum melanjutkan ke klik berikutnya, jadi
jeda tetap yang lama tidak dibutuhkan.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from app.core.schema import Step, new_step
from app.storage.logger import get_logger
from app.ui.overlay_picker import PickResult, ScreenPicker

log = get_logger("ui.wait_capture")

WAIT_TIMEOUT_S = 60.0
# Area OCR = kotak pilihan + margin ini (teks loading bisa sedikit bergeser).
OCR_MARGIN_X = 120
OCR_MARGIN_Y = 60
MAX_TEXT_LEN = 60

HINT = ("TUNGGU LOADING: tarik kotak di sekitar tombol/teks yang ditunggu   ·   "
        "Esc = batal")


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


def monitor_for(sel: Rect, monitors: list[Rect]) -> Rect:
    """Monitor yang memuat titik tengah pilihan (atau monitor pertama)."""
    cx, cy = sel.left + sel.width // 2, sel.top + sel.height // 2
    for mon in monitors:
        if mon.contains(cx, cy):
            return mon
    return monitors[0] if monitors else sel


def expand_within(sel: Rect, bounds: Rect, mx: int, my: int) -> Rect:
    left = max(bounds.left, sel.left - mx)
    top = max(bounds.top, sel.top - my)
    right = min(bounds.right, sel.right + mx)
    bottom = min(bounds.bottom, sel.bottom + my)
    return Rect(left, top, max(1, right - left), max(1, bottom - top))


def rect_param(r: Rect) -> dict[str, int]:
    return {"x": r.left, "y": r.top, "w": r.width, "h": r.height}


def clean_text(text: str) -> str:
    text = " ".join(text.split())
    if len(text) > MAX_TEXT_LEN:
        text = text[:MAX_TEXT_LEN].rsplit(" ", 1)[0] or text[:MAX_TEXT_LEN]
    return text


def build_wait_step(kind: str, sel: Rect, monitors: list[Rect], image: str = "",
                    text: str = "", timeout_s: float = WAIT_TIMEOUT_S) -> Step:
    """Buat step ``wait_image`` atau ``wait_text`` dari area yang dipilih."""
    mon = monitor_for(sel, monitors)
    if kind == "image":
        if not image:
            raise ValueError("gambar belum disimpan")
        step = new_step("wait_image")
        step.params["image"] = image
        # Gambar dicari di seluruh monitor: cepat (±0,1 detik) dan tahan geser.
        step.params["area"] = rect_param(mon)
        step.label = "Tunggu loading (gambar muncul)"
    elif kind == "text":
        text = clean_text(text)
        if not text:
            raise ValueError("teks kosong")
        step = new_step("wait_text")
        step.params["text"] = text
        step.params["match_mode"] = "mengandung"
        # OCR seluruh layar lambat; cukup area sekitar pilihan.
        step.params["area"] = rect_param(expand_within(sel, mon, OCR_MARGIN_X, OCR_MARGIN_Y))
        step.label = f"Tunggu loading (teks “{text}”)"
    else:
        raise ValueError(f"jenis tunggu tidak dikenal: {kind}")
    step.timeout_s = float(timeout_s)
    return step


def read_text(shot: Any, origin: tuple[int, int], sel: Rect) -> str:
    """OCR isi kotak pilihan dari screenshot (dipanggil di thread latar)."""
    from app.core.ocr import get_engine, joined_text
    ox, oy = origin
    crop = shot[sel.top - oy:sel.bottom - oy, sel.left - ox:sel.right - ox, :3]
    if crop.size == 0:
        return ""
    lines = get_engine().read(crop, (sel.left, sel.top))
    return clean_text(joined_text([ln for ln in lines if ln.score >= 0.5]))


class WaitCapture(QObject):
    """Mengatur alur F8: pilih area → OCR → pilih jenis tunggu → sisipkan step."""

    stepReady = Signal(object)          # Step
    finished = Signal()                 # selesai (berhasil atau batal)
    _ocrDone = Signal(object, str)      # (konteks, teks)

    def __init__(self, macro_dir_fn: Callable[[], Path | None],
                 parent_widget: QWidget | None = None, parent: QObject | None = None,
                 ask: Callable[[str, str], str] | None = None) -> None:
        super().__init__(parent)
        self._macro_dir_fn = macro_dir_fn
        self._parent_widget = parent_widget
        self._ask = ask or self._ask_dialog
        self.picker = ScreenPicker(self)
        self.picker.finished.connect(self._on_picked)
        self._ocrDone.connect(self._on_ocr_done)
        self.active = False

    def start(self) -> bool:
        if self.active or self.picker.active:
            return False
        self.active = True
        self.picker.start("rect", None, HINT)
        return True

    # ------------------------------------------------------------ alur
    def _on_picked(self, result: PickResult | None) -> None:
        if result is None or result.mode != "rect" or result.shot is None:
            self._done()
            return
        if result.w < 4 or result.h < 4:
            log.warning("Area tunggu terlalu kecil; step tunggu tidak dibuat.")
            self._done()
            return
        sel = Rect(result.x, result.y, result.w, result.h)
        macro_dir = self._macro_dir_fn()
        if macro_dir is None:
            self._done()
            return
        try:
            from app.core.target_capture import save_crop
            rel = save_crop(result.shot, result.origin, sel.left, sel.top, sel.width,
                            sel.height, macro_dir, prefix="tunggu")
        except Exception as exc:
            log.error("Gambar area tunggu gagal disimpan: %s", exc)
            self._done()
            return
        try:
            from app.core import winapi
            monitors = [Rect(m.left, m.top, m.width, m.height) for m in winapi.monitors()]
        except Exception:
            monitors = []
        ctx = {"sel": sel, "image": rel, "monitors": monitors}
        shot, origin = result.shot, result.origin

        def work() -> None:
            try:
                text = read_text(shot, origin, sel)
            except Exception as exc:
                log.warning("Teks di area tunggu tidak bisa dibaca: %s", exc)
                text = ""
            self._ocrDone.emit(ctx, text)

        threading.Thread(target=work, name="wait-capture-ocr", daemon=True).start()

    def _on_ocr_done(self, ctx: dict, text: str) -> None:
        choice = self._ask(ctx["image"], text)
        if choice != "image":
            self._remove_asset(ctx["image"])
        try:
            if choice == "image":
                step = build_wait_step("image", ctx["sel"], ctx["monitors"], image=ctx["image"])
            elif choice == "text":
                step = build_wait_step("text", ctx["sel"], ctx["monitors"], text=text)
            else:
                log.info("Step tunggu loading dibatalkan.")
                self._done()
                return
        except ValueError as exc:
            log.warning("Step tunggu tidak dibuat: %s", exc)
            self._done()
            return
        log.info("Step '%s' disisipkan ke rekaman.", step.label)
        self.stepReady.emit(step)
        self._done()

    def _remove_asset(self, rel: str) -> None:
        macro_dir = self._macro_dir_fn()
        if macro_dir is None:
            return
        try:
            (Path(macro_dir) / rel).unlink()
        except OSError:
            pass

    def _done(self) -> None:
        self.active = False
        self.finished.emit()

    def _ask_dialog(self, image: str, text: str) -> str:
        box = QMessageBox(self._parent_widget)
        box.setWindowTitle("Tunggu loading")
        box.setIcon(QMessageBox.Icon.Question)
        msg = ("Saat macro diputar, MacroFlow akan menunggu sampai area ini muncul "
               f"(paling lama {int(WAIT_TIMEOUT_S)} detik) sebelum lanjut.\n\n")
        msg += (f"Teks terbaca: “{text}”" if text else "Tidak ada teks yang terbaca di area ini.")
        box.setText(msg)
        btn_image = box.addButton("Tunggu gambar ini muncul", QMessageBox.ButtonRole.AcceptRole)
        btn_text = None
        if text:
            btn_text = box.addButton(f"Tunggu teks “{text[:30]}” muncul",
                                     QMessageBox.ButtonRole.AcceptRole)
        btn_cancel = box.addButton("Batal", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_text or btn_image)
        from PySide6.QtCore import Qt
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_image:
            return "image"
        if btn_text is not None and clicked is btn_text:
            return "text"
        if clicked is btn_cancel:
            return ""
        return ""


__all__ = ["WaitCapture", "build_wait_step", "read_text", "Rect", "monitor_for",
           "expand_within", "clean_text", "WAIT_TIMEOUT_S"]
