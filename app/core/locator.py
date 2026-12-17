"""Mencari titik target sebelum klik.

Urutan metode diatur per step lewat ``params["locator_order"]``:

- ``uia``      : elemen UI Automation (automation_id/name + control_type)
- ``image``    : template matching OpenCV (ambang ``params["threshold"]``)
- ``ocr``      : teks OCR (``params["ocr_text"]``), persis dulu lalu mengandung
- ``relative`` : koordinat relatif terhadap jendela target
- ``absolute`` : koordinat layar saat direkam

Prinsip:
- Jika tidak ada metode yang berhasil sampai batas waktu, lempar
  ``TargetNotFound``. Locator TIDAK PERNAH mengembalikan titik tebakan.
- Jika ada beberapa kecocokan, dipilih yang terdekat dengan posisi rekaman.
  Jika dua kecocokan sama dekat (dan sama kuat), dianggap gagal.
- Metode cadangan (relatif/absolut) yang berada setelah metode utama
  (UIA/gambar) baru dipakai setelah metode utama diberi kesempatan
  ``FALLBACK_GRACE_S`` detik, supaya target yang baru muncul tidak
  keburu diklik lewat koordinat.
"""
from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from app.core.safety import RunToken
from app.storage.logger import get_logger

log = get_logger("locator")

POLL_S = 0.2
FALLBACK_GRACE_S = 1.0
AMBIGUOUS_PX = 8          # selisih jarak di bawah ini = sama dekat
AMBIGUOUS_SCORE = 0.02    # selisih skor gambar di bawah ini = sama kuat
NOT_YET: dict[str, str] = {}
STRONG = ("uia", "image", "ocr")
FALLBACK = ("relative", "absolute")
KNOWN = STRONG + FALLBACK
METHOD_LABEL = {"uia": "Elemen UIA", "image": "Gambar template", "ocr": "Teks OCR",
                "relative": "Koordinat relatif", "absolute": "Koordinat layar"}

Rect = tuple[int, int, int, int]


class TargetNotFound(Exception):
    """Target tidak ditemukan. Step tidak boleh mengklik apa pun."""


class _Permanent(Exception):
    """Metode tidak akan pernah berhasil untuk step ini (misalnya gambar rusak)."""


@dataclass(frozen=True)
class Target:
    x: int
    y: int
    hwnd: int          # jendela yang harus difokuskan; 0 = tidak ada
    method: str
    window_title: str = ""
    detail: str = ""   # keterangan tambahan, misalnya skor kecocokan gambar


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


def pick_nearest(cands: list[tuple[int, int, float]], expected: tuple[int, int] | None,
                 what: str) -> tuple[tuple[int, int, float] | None, str]:
    """Pilih kandidat (x, y, skor) terdekat dengan posisi rekaman.

    Gagal (None, alasan) jika dua kandidat teratas sama dekat dan sama kuat.
    """
    if not cands:
        return None, f"{what} tidak ditemukan"
    if len(cands) == 1:
        return cands[0], ""
    if expected is None:
        ranked = sorted(cands, key=lambda c: -c[2])
        if ranked[0][2] - ranked[1][2] < AMBIGUOUS_SCORE:
            return None, (f"{what} ditemukan di {len(cands)} tempat dan tidak ada posisi "
                          "rekaman untuk memilih")
        return ranked[0], ""
    ex, ey = expected
    ranked = sorted(cands, key=lambda c: (math.hypot(c[0] - ex, c[1] - ey), -c[2]))
    d0 = math.hypot(ranked[0][0] - ex, ranked[0][1] - ey)
    d1 = math.hypot(ranked[1][0] - ex, ranked[1][1] - ey)
    if d1 - d0 < AMBIGUOUS_PX and abs(ranked[0][2] - ranked[1][2]) < AMBIGUOUS_SCORE:
        return None, (f"{what} ditemukan di {len(cands)} tempat yang sama dekat dengan posisi "
                      "rekaman, jadi tidak bisa dipastikan")
    return ranked[0], ""


def uia_click_point(rect: Rect, params: dict[str, Any],
                    expected: tuple[int, int] | None) -> tuple[int, int]:
    """Titik klik di dalam elemen UIA.

    Jika rekaman menyimpan offset dan ukuran elemen, offset dipakai (diskalakan
    jika ukuran elemen berubah). Rekaman lama tanpa data itu: posisi rekaman
    jika berada di dalam elemen, selain itu titik tengah elemen.
    """
    left, top, right, bottom = rect
    w, h = right - left, bottom - top
    off, size = params.get("uia_offset"), params.get("uia_size")
    if isinstance(off, dict) and isinstance(size, dict) \
            and int(size.get("x", 0)) > 0 and int(size.get("y", 0)) > 0:
        x = left + int(round(int(off.get("x", 0)) * w / int(size["x"])))
        y = top + int(round(int(off.get("y", 0)) * h / int(size["y"])))
    elif expected is not None and left <= expected[0] < right and top <= expected[1] < bottom:
        x, y = expected
    else:
        x, y = left + w // 2, top + h // 2
    return min(max(x, left), right - 1), min(max(y, top), bottom - 1)


class Locator:
    """Pencari target. Fungsi akses layar/UIA bisa diganti untuk tes."""

    def __init__(self, token: RunToken, default_window: dict[str, str] | None = None,
                 list_windows: Callable[[], list[Any]] | None = None,
                 own_pid: int | None = None, macro_dir: Path | None = None,
                 uia_finder: Callable[[int, str, str, str], list[Rect]] | None = None,
                 grab: Callable[[int, int, int, int], Any] | None = None,
                 screen_bounds: Callable[[], tuple[int, int, int, int]] | None = None,
                 scale_at: Callable[[int, int], float] | None = None,
                 ocr: Callable[[Any, tuple[int, int]], list] | None = None) -> None:
        if list_windows is None:
            from app.core.winapi import list_windows as _lw
            list_windows = _lw
        self.token = token
        self.default_window = default_window or {}
        self.list_windows = list_windows
        self.own_pid = own_pid
        self.macro_dir = Path(macro_dir) if macro_dir is not None else None
        self._uia_finder = uia_finder
        self._grab = grab
        self._screen_bounds = screen_bounds
        self._scale_at = scale_at
        self._ocr = ocr
        self._uia_client: Any = None
        self._uia_error = ""
        self._local = threading.local()
        self._templates: dict[tuple[str, float], Any] = {}
        self._warned: set[str] = set()

    # ------------------------------------------------------------ jendela
    def window_spec(self, params: dict[str, Any]) -> tuple[str, str, str]:
        title = str(params.get("window_title") or "")
        process = str(params.get("window_process") or "")
        class_name = str(params.get("window_class") or "")
        if not title and not process and not class_name:
            title = str(self.default_window.get("title") or "")
            process = str(self.default_window.get("process") or "")
        return title, process, class_name

    def has_window_spec(self, params: dict[str, Any]) -> bool:
        return any(self.window_spec(params))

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

    def current_window(self, params: dict[str, Any], point_key: str = "pos") -> Any | None:
        """Jendela target step saat ini, atau None (tanpa menunggu)."""
        if not self.has_window_spec(params):
            return None
        try:
            return self.find_window(*self.window_spec(params),
                                    pos=self._recorded_pos(params, point_key))
        except TargetNotFound:
            return None

    @staticmethod
    def _recorded_pos(params: dict[str, Any], key: str) -> tuple[int, int] | None:
        pos = params.get(key)
        if isinstance(pos, dict) and ("x" in pos or "y" in pos):
            return int(pos.get("x", 0)), int(pos.get("y", 0))
        return None

    def _expected(self, params: dict[str, Any], win: Any, point_key: str,
                  rel_key: str) -> tuple[int, int] | None:
        """Posisi target menurut rekaman, mengikuti jendela yang mungkin sudah pindah."""
        rel = params.get(rel_key)
        if win is not None and isinstance(rel, dict):
            return win.left + int(rel.get("x", 0)), win.top + int(rel.get("y", 0))
        return self._recorded_pos(params, point_key)

    # ---------------------------------------------------- kelayakan metode
    def inapplicable(self, method: str, params: dict[str, Any]) -> str:
        """Alasan metode tidak bisa dipakai untuk step ini, atau "" jika bisa."""
        if method not in KNOWN:
            return f"metode '{method}' tidak dikenal"
        if method in NOT_YET:
            return f"{METHOD_LABEL[method]} belum tersedia ({NOT_YET[method]})"
        if method == "uia":
            if not (params.get("uia_automation_id") or params.get("uia_name")):
                return "step tidak punya info elemen UIA"
            if not self.has_window_spec(params):
                return "elemen UIA butuh info jendela"
        if method == "image":
            if not params.get("image"):
                return "step tidak punya gambar template"
            if self.macro_dir is None:
                return "folder macro tidak diketahui"
        if method == "ocr" and not str(params.get("ocr_text") or "").strip():
            return "step tidak punya teks OCR"
        if method == "relative" and not self.has_window_spec(params):
            return "step tidak punya info jendela"
        return ""

    def needs_visible_window(self, params: dict[str, Any]) -> bool:
        """True jika metode yang dipakai butuh jendela target terlihat di depan."""
        order = params.get("locator_order") or []
        return any(m in ("uia", "image", "ocr") and not self.inapplicable(m, params)
                   for m in order)

    # ------------------------------------------------------------- UIA
    def _find_uia(self, hwnd: int, aid: str, name: str, ctype: str) -> list[Rect]:
        if self._uia_finder is not None:
            return self._uia_finder(hwnd, aid, name, ctype)
        from app.core.uia import UiaClient, UiaError
        client = getattr(self._local, "uia", None)
        if client is None:
            if self._uia_error:
                raise UiaError(self._uia_error)
            try:
                client = UiaClient()
            except UiaError as exc:
                self._uia_error = str(exc)
                raise _Permanent(str(exc)) from exc
            self._local.uia = client
        return client.find_elements(hwnd, aid, name, ctype)

    def _try_uia(self, params: dict[str, Any], point_key: str,
                 rel_key: str) -> tuple[Target | None, str]:
        try:
            win = self.find_window(*self.window_spec(params),
                                   pos=self._recorded_pos(params, point_key))
        except TargetNotFound as exc:
            return None, str(exc)
        aid = str(params.get("uia_automation_id") or "")
        name = str(params.get("uia_name") or "")
        ctype = str(params.get("uia_control_type") or "")
        what = f"elemen UIA {('id=' + aid) if aid else repr(name)}"
        if ctype:
            what += f" ({ctype})"
        try:
            rects = self._find_uia(win.hwnd, aid, name, ctype)
        except _Permanent:
            raise
        except Exception as exc:  # UiaError atau error COM lain
            return None, f"{what} tidak bisa dicari: {exc}"
        expected = self._expected(params, win, point_key, rel_key)
        cands = []
        for rect in rects:
            x, y = uia_click_point(rect, params, expected)
            if _contains(win, (x, y)):
                cands.append((x, y, 1.0))
        best, reason = pick_nearest(cands, expected, f"{what} di '{win.title}'")
        if best is None:
            return None, reason
        extra = f"{len(cands)} cocok, dipilih yang terdekat" if len(cands) > 1 else ""
        return Target(best[0], best[1], win.hwnd, "uia", win.title, extra), ""

    # ----------------------------------------------------------- gambar
    def _grab_region(self, left: int, top: int, width: int, height: int) -> Any:
        if self._grab is not None:
            return self._grab(left, top, width, height)
        import mss
        import numpy as np

        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.MSS()
            self._local.sct = sct
        shot = sct.grab({"left": left, "top": top, "width": width, "height": height})
        return np.asarray(shot)[:, :, :3]  # BGRA -> BGR

    def _bounds(self) -> tuple[int, int, int, int]:
        if self._screen_bounds is not None:
            return self._screen_bounds()
        from app.core.winapi import virtual_screen
        return virtual_screen()

    def _scale(self, x: int, y: int) -> float:
        if self._scale_at is not None:
            return self._scale_at(x, y)
        from app.core.winapi import scale_at
        return scale_at(x, y)

    def _template(self, rel: str, ratio: float) -> Any:
        from app.core import image_match as im
        assert self.macro_dir is not None
        path = self.macro_dir / rel
        try:
            mtime = path.stat().st_mtime
        except OSError as exc:
            raise im.ImageError(f"gambar template '{rel}' tidak ditemukan") from exc
        key = (f"{path}|{mtime}", round(ratio, 3))
        cached = self._templates.get(key)
        if cached is None:
            gray = im.to_gray(im.read_image(path))
            if im.detail_level(gray) < im.MIN_DETAIL:
                raise im.ImageError(
                    f"gambar template '{rel}' terlalu polos (hampir satu warna) sehingga bisa "
                    "cocok di mana saja; ambil ulang gambar yang punya detail")
            cached = im.scale_image(gray, ratio)
            self._templates[key] = cached
        return cached

    def _try_image(self, params: dict[str, Any], point_key: str,
                   rel_key: str) -> tuple[Target | None, str]:
        from app.core import image_match as im

        win = None
        if self.has_window_spec(params):
            try:
                win = self.find_window(*self.window_spec(params),
                                       pos=self._recorded_pos(params, point_key))
            except TargetNotFound as exc:
                return None, str(exc)
        expected = self._expected(params, win, point_key, rel_key)
        rel_image = str(params.get("image"))
        recorded_scale = float(params.get("image_scale") or 0.0)
        ratio = 1.0
        if recorded_scale > 0:
            ref = expected
            if ref is None:
                ref = (((win.left + win.right) // 2, (win.top + win.bottom) // 2)
                       if win is not None else (0, 0))
            ratio = self._scale(*ref) / recorded_scale
        try:
            tpl = self._template(rel_image, ratio)
        except im.ImageError as exc:
            raise _Permanent(str(exc)) from exc
        th, tw = tpl.shape[:2]

        vl, vt, vw, vh = self._bounds()
        left, top, right, bottom = vl, vt, vl + vw, vt + vh
        if win is not None:
            # Area jendela ditambah sedikit, karena potongan gambar di tepi
            # jendela bisa ikut memuat bagian di luar jendela.
            left, top = max(left, win.left - tw), max(top, win.top - th)
            right, bottom = min(right, win.right + tw), min(bottom, win.bottom + th)
        if right - left < tw or bottom - top < th:
            return None, "area pencarian gambar lebih kecil dari gambar template"
        try:
            shot = self._grab_region(left, top, right - left, bottom - top)
        except Exception as exc:
            return None, f"layar tidak bisa diambil untuk mencari gambar: {exc}"
        gray = im.to_gray(shot)
        threshold = float(params.get("threshold", 0.85))
        matches = im.find_matches(gray, tpl, threshold)
        off = params.get("image_offset") or {}
        ox = int(round(int(off.get("x", 0)) * ratio))
        oy = int(round(int(off.get("y", 0)) * ratio))
        cands = [(left + m.x + ox, top + m.y + oy, m.score) for m in matches]
        if win is not None:
            cands = [c for c in cands if _contains(win, (c[0], c[1]))]
        where = f" di '{win.title}'" if win is not None else " di layar"
        if not cands:
            best = im.find_matches(gray, tpl, -1.0, max_results=1)
            score = f" (kecocokan terbaik {best[0].score:.2f}, ambang {threshold:.2f})" \
                if best else ""
            return None, f"gambar template tidak ditemukan{where}{score}"
        chosen, reason = pick_nearest(cands, expected, f"gambar template{where}")
        if chosen is None:
            return None, reason
        detail = f"skor {chosen[2]:.2f}"
        if len(cands) > 1:
            detail += f", {len(cands)} cocok, dipilih yang terdekat"
        if abs(ratio - 1.0) >= 0.01:
            detail += f", gambar diskalakan {ratio:.2f}x"
        return Target(chosen[0], chosen[1], win.hwnd if win is not None else 0, "image",
                      win.title if win is not None else "", detail), ""

    # -------------------------------------------------------------- OCR
    def _read_ocr(self, image: Any, origin: tuple[int, int]) -> list:
        if self._ocr is not None:
            return self._ocr(image, origin)
        from app.core.ocr import get_engine
        return get_engine().read(image, origin)

    def _try_ocr(self, params: dict[str, Any], point_key: str,
                 rel_key: str) -> tuple[Target | None, str]:
        from app.core.ocr import OcrError, find_text

        win = None
        if self.has_window_spec(params):
            try:
                win = self.find_window(*self.window_spec(params),
                                       pos=self._recorded_pos(params, point_key))
            except TargetNotFound as exc:
                return None, str(exc)
        text = str(params.get("ocr_text") or "").strip()
        vl, vt, vw, vh = self._bounds()
        left, top, right, bottom = vl, vt, vl + vw, vt + vh
        if win is not None:
            left, top = max(left, win.left), max(top, win.top)
            right, bottom = min(right, win.right), min(bottom, win.bottom)
        if right - left < 4 or bottom - top < 4:
            return None, "area pencarian teks OCR terlalu kecil"
        try:
            shot = self._grab_region(left, top, right - left, bottom - top)
            lines = self._read_ocr(shot, (left, top))
        except OcrError as exc:
            raise _Permanent(str(exc)) from exc
        except Exception as exc:
            return None, f"teks OCR tidak bisa dibaca: {exc}"
        found = find_text(lines, text, "persis") or find_text(lines, text, "mengandung")
        cands = [(m.center[0], m.center[1], m.similarity) for m in found]
        if win is not None:
            cands = [c for c in cands if _contains(win, (c[0], c[1]))]
        where = f" di '{win.title}'" if win is not None else " di layar"
        expected = self._expected(params, win, point_key, rel_key)
        chosen, reason = pick_nearest(cands, expected, f"teks OCR “{text}”{where}")
        if chosen is None:
            return None, reason
        detail = f"{len(cands)} cocok, dipilih yang terdekat" if len(cands) > 1 else ""
        return Target(chosen[0], chosen[1], win.hwnd if win is not None else 0, "ocr",
                      win.title if win is not None else "", detail), ""

    # ---------------------------------------------------- relatif/absolut
    def _try(self, method: str, params: dict[str, Any], point_key: str,
             rel_key: str) -> tuple[Target | None, str]:
        if method == "uia":
            return self._try_uia(params, point_key, rel_key)
        if method == "image":
            return self._try_image(params, point_key, rel_key)
        if method == "ocr":
            return self._try_ocr(params, point_key, rel_key)
        if method == "relative":
            title, process, class_name = self.window_spec(params)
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

    # -------------------------------------------------------------- utama
    def locate(self, params: dict[str, Any], timeout_s: float, point_key: str = "pos",
               rel_key: str = "rel_pos") -> Target:
        order = [m for m in (params.get("locator_order") or []) if isinstance(m, str)]
        if not order:
            raise TargetNotFound("Urutan pencarian target kosong. Centang minimal satu metode.")
        skipped = {m: self.inapplicable(m, params) for m in order}
        usable = [m for m in order if not skipped[m]]
        for m in order:
            if skipped[m] and m not in self._warned:
                self._warned.add(m)
                log.debug("Metode '%s' dilewati: %s.", m, skipped[m])
        if not usable:
            detail = "; ".join(f"{METHOD_LABEL.get(m, m)}: {skipped[m]}" for m in order)
            raise TargetNotFound(
                f"Tidak ada metode pencarian yang bisa dipakai di step ini ({detail}). "
                "Centang 'Koordinat relatif jendela' atau lengkapi data target.")
        start = time.monotonic()
        deadline = start + max(0.0, timeout_s)
        grace_end = start + min(FALLBACK_GRACE_S, max(0.0, timeout_s))
        permanent: list[str] = []

        def strong_before(method: str) -> bool:
            # Masih ada metode utama yang bisa dipakai di urutan sebelum metode ini?
            return any(m in STRONG for m in usable[:usable.index(method)])

        while True:
            reasons: list[str] = list(permanent)
            now = time.monotonic()
            for method in list(usable):
                if method in FALLBACK and now < grace_end and strong_before(method):
                    continue  # beri kesempatan metode utama dulu
                try:
                    target, reason = self._try(method, params, point_key, rel_key)
                except _Permanent as exc:
                    # Tidak perlu dicoba ulang; metode cadangan langsung boleh dipakai.
                    usable.remove(method)
                    permanent.append(str(exc))
                    reasons.append(str(exc))
                    if not usable:
                        raise TargetNotFound(f"Target tidak ditemukan: {exc}.") from exc
                    continue
                if target is not None:
                    if reasons and method in FALLBACK:
                        log.info("Target memakai %s karena: %s.",
                                 METHOD_LABEL[method].lower(), "; ".join(dict.fromkeys(reasons)))
                    return target
                if reason:
                    reasons.append(reason)
            if time.monotonic() >= deadline:
                detail = "; ".join(dict.fromkeys(reasons)) or "tidak ada metode yang cocok"
                raise TargetNotFound(
                    f"Target tidak ditemukan dalam {timeout_s:g} detik: {detail}.")
            self.token.sleep(POLL_S)
