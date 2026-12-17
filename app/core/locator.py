"""Mencari titik target sebelum klik.

Urutan metode diatur per step lewat ``params["locator_order"]``:

- ``uia``      : elemen UI Automation          (Fase 3)
- ``image``    : template matching OpenCV       (Fase 3)
- ``ocr``      : teks OCR                       (Fase 4)
- ``relative`` : koordinat relatif terhadap jendela target
- ``absolute`` : koordinat layar saat direkam

Prinsip: jika tidak ada metode yang berhasil sampai batas waktu, lempar
``TargetNotFound``. Locator TIDAK PERNAH mengembalikan titik tebakan.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Callable

from app.core.safety import RunToken
from app.storage.logger import get_logger

log = get_logger("locator")

POLL_S = 0.2
NOT_YET = {"uia": "Fase 3", "image": "Fase 3", "ocr": "Fase 4"}


class TargetNotFound(Exception):
    """Target tidak ditemukan. Step tidak boleh mengklik apa pun."""


@dataclass(frozen=True)
class Target:
    x: int
    y: int
    hwnd: int          # jendela yang harus difokuskan; 0 = tidak ada
    method: str
    window_title: str = ""


def _clean_title(title: str) -> str:
    # Banyak aplikasi menandai dokumen belum disimpan dengan * di depan judul.
    return title.strip().lstrip("*●• ").strip().casefold()


def _contains(w: Any, pos: tuple[int, int] | None) -> bool:
    return pos is not None and w.left <= pos[0] < w.right and w.top <= pos[1] < w.bottom


def _prefer_at(pool: list[Any], pos: tuple[int, int] | None) -> Any:
    """Dari beberapa kandidat, pilih yang paling depan di titik rekaman; jika tidak
    ada yang menutupi titik itu, yang paling depan."""
    at_pos = [w for w in pool if _contains(w, pos)]
    return (at_pos or pool)[0]


def choose_window(windows: list[Any], title: str, process: str,
                  own_pid: int | None = None, class_name: str = "",
                  pos: tuple[int, int] | None = None) -> Any:
    """Pilih jendela yang cocok dari daftar (urutan = paling depan dulu).

    Aturan:
    1. Hanya jendela dengan proses (dan kelas jendela) yang sama, jika diisi.
    2. Judul persis sama, termasuk sama-sama tanpa judul (misalnya taskbar).
    3. Judul saling mengandung (mengabaikan tanda * dan huruf besar/kecil).
    4. Tidak ada judul cocok tapi proses hanya punya satu jendela -> pakai itu
       (misalnya judul Notepad berubah setelah file disimpan).
    Jika masih ada beberapa kandidat, pilih yang menutupi titik rekaman
    ``pos`` (paling depan). Selain itu lempar TargetNotFound.
    """
    own_pid = os.getpid() if own_pid is None else own_pid
    cands = [w for w in windows if w.pid != own_pid]
    proc = process.strip().casefold()
    if proc:
        cands = [w for w in cands if w.process.casefold() == proc]
    if class_name:
        cands = [w for w in cands if getattr(w, "class_name", "") == class_name]
    label = f"'{title}'" if title else "tanpa judul"
    extra = ", ".join(x for x in (process, f"kelas {class_name}" if class_name else "") if x)
    if extra:
        label += f" ({extra})"
    if not cands:
        raise TargetNotFound(f"Jendela {label} tidak ditemukan")

    exact = [w for w in cands if w.title == title]
    if exact:
        return _prefer_at(exact, pos)
    if title:
        want = _clean_title(title)
        loose = [w for w in cands if want and (
            want in _clean_title(w.title)
            or (len(_clean_title(w.title)) >= 3 and _clean_title(w.title) in want))]
        if loose:
            return _prefer_at(loose, pos)
    titled = [w for w in cands if w.title]
    if proc and len(titled) == 1 and title:
        return titled[0]
    if class_name and len(cands) == 1:
        return cands[0]
    raise TargetNotFound(
        f"Jendela {label} tidak ditemukan; ada {len(cands)} jendela lain dari proses yang "
        "sama dengan judul berbeda, jadi tidak bisa dipastikan")


class Locator:
    def __init__(self, token: RunToken, default_window: dict[str, str] | None = None,
                 list_windows: Callable[[], list[Any]] | None = None,
                 own_pid: int | None = None) -> None:
        if list_windows is None:
            from app.core.winapi import list_windows as _lw
            list_windows = _lw
        self.token = token
        self.default_window = default_window or {}
        self.list_windows = list_windows
        self.own_pid = own_pid
        self._warned: set[str] = set()

    def window_spec(self, params: dict[str, Any]) -> tuple[str, str, str]:
        title = str(params.get("window_title") or "")
        process = str(params.get("window_process") or "")
        class_name = str(params.get("window_class") or "")
        if not title and not process and not class_name:
            title = str(self.default_window.get("title") or "")
            process = str(self.default_window.get("process") or "")
        return title, process, class_name

    def find_window(self, title: str, process: str, class_name: str = "",
                    pos: tuple[int, int] | None = None) -> Any:
        return choose_window(self.list_windows(), title, process, self.own_pid,
                             class_name=class_name, pos=pos)

    def wait_window(self, title: str, process: str, timeout_s: float,
                    class_name: str = "") -> Any:
        deadline = time.monotonic() + max(0.0, timeout_s)
        while True:
            try:
                return self.find_window(title, process, class_name)
            except TargetNotFound:
                if time.monotonic() >= deadline:
                    raise
            self.token.sleep(POLL_S)

    @staticmethod
    def _recorded_pos(params: dict[str, Any], key: str) -> tuple[int, int] | None:
        pos = params.get(key)
        if isinstance(pos, dict) and ("x" in pos or "y" in pos):
            return int(pos.get("x", 0)), int(pos.get("y", 0))
        return None

    def _try(self, method: str, params: dict[str, Any], point_key: str,
             rel_key: str) -> tuple[Target | None, str]:
        if method in NOT_YET:
            if method not in self._warned:
                self._warned.add(method)
                log.debug("Metode '%s' belum tersedia (%s), dilewati.", method, NOT_YET[method])
            return None, ""
        if method == "relative":
            title, process, class_name = self.window_spec(params)
            if not title and not process and not class_name:
                return None, "step tidak punya info jendela"
            try:
                win = self.find_window(title, process, class_name,
                                       self._recorded_pos(params, point_key))
            except TargetNotFound as exc:
                return None, str(exc)
            rel = params.get(rel_key) or {}
            x = win.left + int(rel.get("x", 0))
            y = win.top + int(rel.get("y", 0))
            if not (win.left <= x < win.right and win.top <= y < win.bottom):
                return None, (f"titik relatif ({rel.get('x', 0)}, {rel.get('y', 0)}) berada di "
                              f"luar jendela '{win.title}' ({win.width}×{win.height})")
            return Target(x, y, win.hwnd, "relative", win.title), ""
        if method == "absolute":
            pos = params.get(point_key) or {}
            hwnd = 0
            title, process, class_name = self.window_spec(params)
            if title or process or class_name:
                try:
                    hwnd = self.find_window(title, process, class_name,
                                            self._recorded_pos(params, point_key)).hwnd
                except TargetNotFound:
                    hwnd = 0
            return Target(int(pos.get("x", 0)), int(pos.get("y", 0)), hwnd, "absolute"), ""
        return None, f"metode '{method}' tidak dikenal"

    def locate(self, params: dict[str, Any], timeout_s: float, point_key: str = "pos",
               rel_key: str = "rel_pos") -> Target:
        order = [m for m in (params.get("locator_order") or []) if isinstance(m, str)]
        if not order:
            raise TargetNotFound("Urutan pencarian target kosong. Centang minimal satu metode.")
        usable = [m for m in order if m not in NOT_YET]
        if not usable:
            waiting = ", ".join(f"{m} ({NOT_YET[m]})" for m in order)
            raise TargetNotFound(
                f"Semua metode pencarian di step ini belum tersedia: {waiting}. "
                "Tambahkan 'Koordinat relatif jendela'.")
        deadline = time.monotonic() + max(0.0, timeout_s)
        while True:
            reasons = []
            for method in order:
                target, reason = self._try(method, params, point_key, rel_key)
                if target is not None:
                    return target
                if reason:
                    reasons.append(reason)
            if time.monotonic() >= deadline:
                detail = "; ".join(dict.fromkeys(reasons)) or "tidak ada metode yang cocok"
                raise TargetNotFound(
                    f"Target tidak ditemukan dalam {timeout_s:g} detik: {detail}.")
            self.token.sleep(POLL_S)
