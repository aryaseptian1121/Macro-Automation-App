"""OCR offline dengan RapidOCR (onnxruntime) dan pencocokan teks.

- Model ikut terpasang di paket ``rapidocr`` (folder ``models``), jadi tidak
  butuh internet.
- Preprocessing: grayscale lalu perbesar 2x (tidak melebihi ``MAX_SIDE``),
  supaya teks kecil di layar terbaca lebih baik.
- Engine dibuat sekali per proses (pembuatan ±5 detik) dan dipakai bergantian
  dari thread mana pun lewat kunci.

Pencocokan teks (``find_text``) murni logika, bisa dites tanpa OCR.
"""
from __future__ import annotations

import difflib
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from app.storage.logger import get_logger

log = get_logger("ocr")

MAX_SIDE = 2000          # sisi terpanjang gambar setelah diperbesar
UPSCALE = 2.0
SLOW_S = 3.0             # OCR lebih lama dari ini: sarankan area lebih kecil

# Deteksi teks memakai batas sisi MAKSIMUM: bawaan RapidOCR (minimum 736)
# memperbesar area kecil berlebihan dan membuat OCR 10x lebih lambat.
ENGINE_PARAMS = {
    "Global.log_level": "error",
    "Det.limit_type": "max",
    "Det.limit_side_len": MAX_SIDE,
}


class OcrError(Exception):
    """OCR tidak bisa dijalankan."""


@dataclass(frozen=True)
class OcrLine:
    """Satu baris teks hasil OCR, kotak dalam koordinat layar."""
    text: str
    score: float
    left: int
    top: int
    right: int
    bottom: int

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2


@dataclass(frozen=True)
class TextMatch:
    """Bagian baris yang cocok dengan teks yang dicari."""
    line: OcrLine
    left: int
    right: int
    similarity: float

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.line.top + self.line.bottom) // 2


# ---------------------------------------------------------------- engine
class OcrEngine:
    def __init__(self) -> None:
        self._engine: Any = None
        self._lock = threading.Lock()
        self._error = ""
        self._slow_warned: set[tuple[int, int]] = set()

    def _ensure(self) -> Any:
        if self._engine is None:
            if self._error:
                raise OcrError(self._error)
            start = time.monotonic()
            try:
                from rapidocr import RapidOCR
                self._engine = RapidOCR(params=dict(ENGINE_PARAMS))
            except Exception as exc:
                self._error = f"Mesin OCR tidak bisa dimuat: {exc}"
                raise OcrError(self._error) from exc
            log.info("Mesin OCR siap (%.1f detik).", time.monotonic() - start)
        return self._engine

    def warm_up(self) -> None:
        """Muat model lebih awal (dipanggil di thread latar saat aplikasi mulai)."""
        import numpy as np
        try:
            self.read(np.full((40, 120, 3), 255, np.uint8))
        except OcrError as exc:
            log.warning("%s", exc)

    def read(self, image: Any, origin: tuple[int, int] = (0, 0)) -> list[OcrLine]:
        """Baca semua teks di gambar BGR. Kotak dikembalikan dalam koordinat layar
        (``origin`` = posisi layar pojok kiri atas gambar)."""
        prepared, scale = preprocess(image)
        with self._lock:
            engine = self._ensure()
            start = time.monotonic()
            try:
                result = engine(prepared, use_cls=False)
            except Exception as exc:
                raise OcrError(f"OCR gagal: {exc}") from exc
            elapsed = time.monotonic() - start
        h, w = image.shape[:2]
        if elapsed > SLOW_S and (w, h) not in self._slow_warned:
            self._slow_warned.add((w, h))
            log.warning("OCR area %d×%d butuh %.1f detik. Pilih area yang lebih kecil supaya "
                        "lebih cepat.", w, h, elapsed)
        return lines_from_result(result, scale, origin)


def preprocess(image: Any) -> tuple[Any, float]:
    """Grayscale lalu perbesar (maks 2x, sisi terpanjang tidak lebih dari MAX_SIDE)."""
    import cv2

    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape[:2]
    scale = max(1.0, min(UPSCALE, MAX_SIDE / max(1, max(h, w))))
    if scale < 1.25:
        scale = 1.0  # perbesaran sekecil ini tidak membantu, hanya memperlambat
    if scale > 1.0:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return gray, scale


def lines_from_result(result: Any, scale: float, origin: tuple[int, int]) -> list[OcrLine]:
    boxes = getattr(result, "boxes", None)
    txts = getattr(result, "txts", None)
    scores = getattr(result, "scores", None)
    if boxes is None or txts is None or scores is None:
        return []
    ox, oy = origin
    lines = []
    for box, text, score in zip(boxes, txts, scores):
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        lines.append(OcrLine(str(text), float(score),
                             ox + int(min(xs) / scale), oy + int(min(ys) / scale),
                             ox + int(round(max(xs) / scale)), oy + int(round(max(ys) / scale))))
    return reading_order(lines)


_ENGINE: OcrEngine | None = None
_ENGINE_LOCK = threading.Lock()


def get_engine() -> OcrEngine:
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _ENGINE = OcrEngine()
        return _ENGINE


def warm_up_in_background() -> threading.Thread:
    t = threading.Thread(target=get_engine().warm_up, name="ocr-siap", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------ pencocokan
def reading_order(lines: list[OcrLine]) -> list[OcrLine]:
    """Urutkan seperti membaca: baris atas dulu, lalu kiri ke kanan."""
    rows: list[list[OcrLine]] = []
    for line in sorted(lines, key=lambda l: (l.top + l.bottom) / 2):
        cy = (line.top + line.bottom) / 2
        if rows:
            ref = rows[-1][0]
            if abs(cy - (ref.top + ref.bottom) / 2) <= max(4, (ref.bottom - ref.top) / 2):
                rows[-1].append(line)
                continue
        rows.append([line])
    return [l for row in rows for l in sorted(row, key=lambda l: l.left)]


def normalize(text: str, ignore_case: bool = True) -> str:
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text.casefold() if ignore_case else text


def _best_window(hay: str, needle: str) -> tuple[float, int]:
    """Kemiripan terbaik ``needle`` dengan potongan ``hay`` sepanjang needle."""
    if not hay or not needle:
        return 0.0, 0
    n = len(needle)
    if len(hay) <= n:
        return difflib.SequenceMatcher(None, hay, needle).ratio(), 0
    best, at = 0.0, 0
    for i in range(len(hay) - n + 1):
        r = difflib.SequenceMatcher(None, hay[i:i + n], needle).ratio()
        if r > best:
            best, at = r, i
    return best, at


def _part(line: OcrLine, start: int, length: int, total: int) -> tuple[int, int]:
    """Perkiraan posisi x sebagian teks di dalam kotak baris (proporsional)."""
    if total <= 0:
        return line.left, line.right
    width = line.right - line.left
    left = line.left + int(width * start / total)
    right = line.left + int(round(width * min(total, start + length) / total))
    return left, max(left + 1, right)


def find_text(lines: list[OcrLine], text: str, mode: str = "mengandung",
              ignore_case: bool = True, min_confidence: float = 0.5,
              similarity: float = 0.8) -> list[TextMatch]:
    """Semua kemunculan ``text`` di hasil OCR, urut seperti membaca.

    mode: ``persis`` (seluruh baris sama), ``mengandung`` (baris memuat teks),
    ``mirip`` (toleran salah baca, kemiripan >= ``similarity``).
    """
    needle = normalize(text, ignore_case)
    if not needle:
        return []
    matches: list[TextMatch] = []
    for line in lines:
        if line.score < min_confidence:
            continue
        hay = normalize(line.text, ignore_case)
        if mode == "persis":
            if hay == needle:
                matches.append(TextMatch(line, line.left, line.right, 1.0))
        elif mode == "mirip":
            ratio, at = _best_window(hay, needle)
            if ratio >= similarity:
                left, right = _part(line, at, len(needle), len(hay))
                matches.append(TextMatch(line, left, right, ratio))
        else:
            start = 0
            while True:
                at = hay.find(needle, start)
                if at < 0:
                    break
                left, right = _part(line, at, len(needle), len(hay))
                matches.append(TextMatch(line, left, right, 1.0))
                start = at + max(1, len(needle))
    return matches


def joined_text(lines: list[OcrLine], min_confidence: float = 0.0) -> str:
    """Teks lengkap: baris pada ketinggian sama digabung spasi, baris baru dipisah enter."""
    rows: list[list[OcrLine]] = []
    for line in lines:
        if line.score < min_confidence:
            continue
        if rows:
            ref = rows[-1][0]
            cy, rcy = (line.top + line.bottom) / 2, (ref.top + ref.bottom) / 2
            if abs(cy - rcy) <= max(4, (ref.bottom - ref.top) / 2):
                rows[-1].append(line)
                continue
        rows.append([line])
    return "\n".join(" ".join(l.text for l in row) for row in rows)
