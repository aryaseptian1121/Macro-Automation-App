"""Template matching OpenCV untuk locator dan step tunggu gambar.

Modul ini murni pengolahan gambar (numpy + OpenCV), tanpa akses layar, supaya
bisa dites dengan gambar buatan. Semua gambar dalam format BGR atau grayscale.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

MIN_DETAIL = 6.0        # simpangan baku grayscale minimum; di bawah ini gambar dianggap polos
MAX_MATCHES = 20


class ImageError(Exception):
    """Gambar template tidak bisa dipakai."""


@dataclass(frozen=True)
class Match:
    x: int          # pojok kiri atas kecocokan (koordinat gambar layar)
    y: int
    score: float


def read_image(path: Path) -> np.ndarray:
    """Baca gambar sebagai BGR. Mendukung path dengan huruf non-ASCII."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError as exc:
        raise ImageError(f"gambar template '{Path(path).name}' tidak ditemukan") from exc
    image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if image is None:
        raise ImageError(f"gambar template '{Path(path).name}' tidak bisa dibaca")
    return image


def write_png(path: Path, image: np.ndarray) -> None:
    ok, buf = cv2.imencode(".png", image)
    if not ok:
        raise ImageError("gambar tidak bisa disimpan sebagai PNG")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    buf.tofile(str(path))


def to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def detail_level(gray: np.ndarray) -> float:
    return float(gray.std()) if gray.size else 0.0


def scale_image(image: np.ndarray, ratio: float) -> np.ndarray:
    if abs(ratio - 1.0) < 0.01:
        return image
    h, w = image.shape[:2]
    size = (max(1, int(round(w * ratio))), max(1, int(round(h * ratio))))
    interp = cv2.INTER_AREA if ratio < 1 else cv2.INTER_LINEAR
    return cv2.resize(image, size, interpolation=interp)


def find_matches(screen_gray: np.ndarray, tpl_gray: np.ndarray, threshold: float,
                 max_results: int = MAX_MATCHES) -> list[Match]:
    """Semua posisi dengan skor >= threshold, terbaik dulu, tanpa tumpang tindih."""
    th, tw = tpl_gray.shape[:2]
    sh, sw = screen_gray.shape[:2]
    if th > sh or tw > sw or th == 0 or tw == 0:
        return []
    result = cv2.matchTemplate(screen_gray, tpl_gray, cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=-1.0, posinf=-1.0, neginf=-1.0)
    matches: list[Match] = []
    # Kecocokan yang berdekatan (kurang dari setengah ukuran template) dianggap sama.
    rx, ry = max(1, tw // 2), max(1, th // 2)
    for _ in range(max_results):
        _min_v, max_v, _min_l, (x, y) = cv2.minMaxLoc(result)
        if max_v < threshold:
            break
        matches.append(Match(int(x), int(y), float(max_v)))
        result[max(0, y - ry):y + ry + 1, max(0, x - rx):x + rx + 1] = -1.0
    return matches


def crop_around(image: np.ndarray, x: int, y: int, size: int) -> tuple[np.ndarray, tuple[int, int]]:
    """Potongan ``size``×``size`` di sekitar (x, y), digeser supaya tetap di dalam gambar.

    Mengembalikan (potongan, offset titik di dalam potongan).
    """
    h, w = image.shape[:2]
    size_w, size_h = min(size, w), min(size, h)
    left = max(0, min(x - size_w // 2, w - size_w))
    top = max(0, min(y - size_h // 2, h - size_h))
    return image[top:top + size_h, left:left + size_w].copy(), (x - left, y - top)
