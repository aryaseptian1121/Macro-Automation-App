"""Fase 4: OCR, pencocokan teks, semua step tunggu, dan blok 'Jika teks ada'."""
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np
import pytest

from app.actions.input_backend import DryRunBackend
from app.core import image_match as im
from app.core.locator import Locator, TargetNotFound
from app.core.ocr import (OcrLine, find_text, joined_text, lines_from_result, normalize,
                          preprocess, reading_order)
from app.core.player import Player, PlayerCallbacks, RunOptions
from app.core.safety import RunToken
from app.core.schema import Macro, new_step

OWN = 1


@dataclass(frozen=True)
class W:
    hwnd: int
    title: str
    process: str
    pid: int = 100
    left: int = 0
    top: int = 0
    right: int = 800
    bottom: int = 600

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top


def L(text, left=0, top=0, w=None, h=20, score=0.95):
    w = w if w is not None else 10 * len(text)
    return OcrLine(text, score, left, top, left + w, top + h)


# ---------------------------------------------------------- pencocokan teks
def test_find_text_modes_and_partial_box():
    lines = [L("Nomor resi: JP1234567", left=100, top=50, w=210)]
    m = find_text(lines, "jp1234567", "mengandung")
    assert len(m) == 1 and (m[0].left, m[0].right) == (220, 310)
    assert find_text(lines, "jp1234567", "mengandung", ignore_case=False) == []
    assert find_text(lines, "Nomor resi: JP1234567", "persis")
    assert find_text(lines, "Nomor resi", "persis") == []
    # Salah baca OCR (0 terbaca O) tetap cocok di mode mirip.
    assert find_text(lines, "JP12345G7", "mirip", similarity=0.8)
    assert find_text(lines, "XYZ", "mirip", similarity=0.8) == []


def test_find_text_confidence_and_multiple():
    lines = [L("OK", 10, 10), L("Batal", 60, 10), L("OK", 10, 100, score=0.3),
             L("ok ok", 10, 200, w=50)]
    m = find_text(lines, "ok", "mengandung", min_confidence=0.5)
    assert [x.line.top for x in m] == [10, 200, 200]
    assert find_text(lines, "", "mengandung") == []


def test_reading_order_and_joined_text():
    lines = [L("dunia", 70, 12), L("Baris dua", 0, 40), L("Halo", 0, 10)]
    ordered = reading_order(lines)
    assert [l.text for l in ordered] == ["Halo", "dunia", "Baris dua"]
    assert joined_text(ordered) == "Halo dunia\nBaris dua"
    assert normalize("  A\n  b ") == "a b"


def test_preprocess_upscales_within_limit():
    g, s = preprocess(np.zeros((100, 300, 3), np.uint8))
    assert s == 2.0 and g.shape == (200, 600)
    g, s = preprocess(np.zeros((1080, 1920, 3), np.uint8))
    assert s == 1.0 and g.shape == (1080, 1920)


def test_lines_from_result_maps_back_to_screen():
    class R:
        boxes = np.array([[[20, 40], [220, 40], [220, 80], [20, 80]]], dtype=float)
        txts = ("Simpan",)
        scores = (0.97,)
    (line,) = lines_from_result(R(), 2.0, (-500, 100))
    assert (line.left, line.top, line.right, line.bottom) == (-490, 120, -390, 140)


# ------------------------------------------------------------ harness step
class FakeOcr:
    """OCR palsu: daftar hasil berurutan per pemanggilan (yang terakhir diulang)."""

    def __init__(self, *frames):
        self.frames = list(frames)
        self.calls = 0

    def __call__(self, image, origin):
        frame = self.frames[min(self.calls, len(self.frames) - 1)]
        self.calls += 1
        return list(frame)


def run_steps(steps, tmp_path, ocr=None, windows=(), extra=None, dry_run=False, token=None,
              variables=None, macro_dir=None):
    token = token or RunToken()
    backend = DryRunBackend()
    macro = Macro(name="Uji", steps=steps, variables=variables or {})
    player = Player(macro, macro_dir or tmp_path, tmp_path,
                    RunOptions(countdown_s=0, dry_run=dry_run), token=token, backend=backend,
                    locator=Locator(token, {}, list_windows=lambda: list(windows), own_pid=OWN),
                    callbacks=PlayerCallbacks(), screenshot=lambda *_: "")
    player.ctx.extra.update({"grab": lambda l, t, w, h: np.zeros((h, w, 3), np.uint8),
                             "area_rect": lambda area: (0, 0, 400, 300)})
    if ocr is not None:
        player.ctx.extra["ocr"] = ocr
    player.ctx.extra.update(extra or {})
    result = player.run()
    return result, backend, player


def step(type_name, timeout=None, **params):
    s = new_step(type_name)
    s.params.update(params)
    if "poll_ms" in s.params:
        s.params["poll_ms"] = 50
    if timeout is not None:
        s.timeout_s = timeout
    return s


def typed(backend):
    return [c[1] for c in backend.calls if c[0] == "type"]


# ------------------------------------------------------------- step OCR
def test_wait_text_appears_after_some_polls(tmp_path):
    ocr = FakeOcr([], [L("Memuat…")], [L("Data tersimpan")])
    r, _, _ = run_steps([step("wait_text", 5, text="tersimpan")], tmp_path, ocr)
    assert r.ok and ocr.calls == 3


def test_wait_text_timeout_reports_what_was_read(tmp_path):
    ocr = FakeOcr([L("Gagal koneksi")])
    r, _, _ = run_steps([step("ocr_wait_text", 0.3, text="Berhasil")], tmp_path, ocr)
    assert r.status == "gagal"
    assert "Batas waktu 0.3 detik" in r.message and "Gagal koneksi" in r.message


def test_wait_text_gone(tmp_path):
    ocr = FakeOcr([L("Loading")], [L("Loading")], [L("Selesai")])
    r, _, _ = run_steps([step("wait_text_gone", 5, text="loading")], tmp_path, ocr)
    assert r.ok and ocr.calls == 3


def test_ocr_click_text_clicks_matched_word_and_occurrence(tmp_path):
    ocr = FakeOcr([L("Simpan", 100, 100, w=60), L("Batal  Simpan", 100, 200, w=130)])
    r, backend, _ = run_steps([step("ocr_click_text", 2, text="simpan", occurrence=2)],
                              tmp_path, ocr)
    assert r.ok
    clicks = [c for c in backend.calls if c[0] == "click"]
    assert clicks == [("click", 197, 210, "left", 1)]


def test_ocr_read_to_variable_with_regex_then_used(tmp_path):
    ocr = FakeOcr([L("No. Resi: JP00012345", 0, 0), L("Total Rp 15.000", 0, 30)])
    steps = [step("ocr_read_to_variable", 2, variable="resi", pattern=r"Resi:\s*(\w+)"),
             step("type_text", text="AWB {{resi}}")]
    r, backend, player = run_steps(steps, tmp_path, ocr)
    assert r.ok, r.message
    assert typed(backend) == ["AWB JP00012345"]
    assert player.ctx.variables.get("resi") == "JP00012345"


def test_ocr_read_pattern_not_found_fails(tmp_path):
    ocr = FakeOcr([L("tidak ada nomor", 0, 0)])
    r, _, _ = run_steps([step("ocr_read_to_variable", 0.2, variable="x", pattern=r"\d{5}")],
                        tmp_path, ocr)
    assert r.status == "gagal" and "pola tidak cocok" in r.message


def if_block(text, with_else=True):
    steps = [step("if_text_exists", 0.2, text=text), step("type_text", text="ADA")]
    if with_else:
        steps += [new_step("else"), step("type_text", text="TIDAK")]
    steps += [new_step("end"), step("type_text", text="SETELAH")]
    return steps


def test_if_text_exists_branches(tmp_path):
    screen = [L("Peringatan: stok habis")]
    _, b, _ = run_steps(if_block("stok habis"), tmp_path, FakeOcr(screen))
    assert typed(b) == ["ADA", "SETELAH"]
    _, b, _ = run_steps(if_block("berhasil"), tmp_path, FakeOcr(screen))
    assert typed(b) == ["TIDAK", "SETELAH"]
    _, b, _ = run_steps(if_block("berhasil", with_else=False), tmp_path, FakeOcr(screen))
    assert typed(b) == ["SETELAH"]


def test_if_text_exists_waits_until_timeout_for_text(tmp_path):
    ocr = FakeOcr([], [], [L("Muncul")])
    steps = if_block("muncul")
    steps[0].timeout_s = 5
    _, b, _ = run_steps(steps, tmp_path, ocr)
    assert typed(b) == ["ADA", "SETELAH"]


def test_nested_if_blocks_and_disabled_if(tmp_path):
    screen = FakeOcr([L("A B")])
    steps = [step("if_text_exists", 0, text="A"),
             step("if_text_exists", 0, text="Z"), step("type_text", text="AZ"),
             new_step("else"), step("type_text", text="A-bukan-Z"), new_step("end"),
             new_step("else"), step("type_text", text="bukan-A"), new_step("end"),
             step("type_text", text="akhir")]
    _, b, _ = run_steps(steps, tmp_path, screen)
    assert typed(b) == ["A-bukan-Z", "akhir"]
    steps[0].enabled = False
    _, b, _ = run_steps(steps, tmp_path, FakeOcr([L("A B")]))
    assert typed(b) == ["akhir"]


def test_dry_run_wait_does_not_fail_or_wait(tmp_path):
    ocr = FakeOcr([L("lain")])
    start = time.monotonic()
    r, _, _ = run_steps([step("wait_text", 30, text="tidak ada")], tmp_path, ocr, dry_run=True)
    assert r.ok and time.monotonic() - start < 1.0 and ocr.calls == 1


def test_f12_stops_unlimited_wait_quickly(tmp_path):
    token = RunToken()
    ocr = FakeOcr([L("lain")])
    threading.Timer(0.3, token.stop, args=("Stop darurat (F12)",)).start()
    start = time.monotonic()
    r, _, _ = run_steps([step("wait_text", 0, text="tidak pernah")], tmp_path, ocr, token=token)
    assert r.status == "dihentikan" and time.monotonic() - start < 0.9


# ------------------------------------------------------------ tunggu lain
def test_wait_pixel_color(tmp_path):
    colors = iter([(0, 0, 0), (250, 250, 248), (255, 255, 255)])
    r, _, _ = run_steps([step("wait_pixel_color", 5, pos={"x": 5, "y": 5}, color="#FFFFFF",
                              tolerance=10)], tmp_path,
                        extra={"pixel": lambda x, y: next(colors)})
    assert r.ok
    r, _, _ = run_steps([step("wait_pixel_color", 0.2, color="#00FF00")], tmp_path,
                        extra={"pixel": lambda x, y: (1, 2, 3)})
    assert r.status == "gagal" and "#010203" in r.message


def test_wait_window_conditions(tmp_path):
    wins = [W(5, "Laporan - Excel", "EXCEL.EXE")]
    r, _, _ = run_steps([step("wait_window", 1, window_title="laporan")], tmp_path, windows=wins)
    assert r.ok
    r, _, _ = run_steps([step("wait_window", 0.2, window_title="Laporan", condition="hilang")],
                        tmp_path, windows=wins)
    assert r.status == "gagal" and "tertutup" in r.message
    r, _, _ = run_steps([step("wait_window", 0.2, window_title="Laporan", condition="aktif")],
                        tmp_path, windows=wins, extra={"foreground": lambda: 5})
    assert r.ok
    r, _, _ = run_steps([step("wait_window", 0.2, window_title=r"^Lap.*Excel$",
                              title_match="regex", window_process="excel.exe")],
                        tmp_path, windows=wins)
    assert r.ok
    r, _, _ = run_steps([step("wait_window", 0.2)], tmp_path, windows=wins)
    assert r.status == "gagal" and "Isi judul" in r.message


def test_wait_screen_stable(tmp_path):
    frames = iter([np.full((10, 10, 3), v, np.uint8) for v in (0, 80, 160)]
                  + [np.full((10, 10, 3), 200, np.uint8)] * 100)
    s = step("wait_screen_stable", 5, stable_ms=200)
    start = time.monotonic()
    r, _, _ = run_steps([s], tmp_path, extra={"grab": lambda *a: next(frames)})
    assert r.ok and time.monotonic() - start >= 0.2


def test_wait_file_appears_and_is_stable(tmp_path):
    target = tmp_path / "unduhan" / "laporan_01.pdf"
    target.parent.mkdir()

    def write():
        target.write_bytes(b"x" * 2000)
    threading.Timer(0.2, write).start()
    s = step("wait_file", 5, path=str(tmp_path / "unduhan" / "*.pdf"), min_size_bytes=1000)
    r, _, player = run_steps([s], tmp_path)
    assert r.ok and player.ctx.extra["last_file"] == str(target)
    gone = step("wait_file", 0.2, path=str(target), condition="hilang")
    r, _, _ = run_steps([gone], tmp_path)
    assert r.status == "gagal" and "laporan_01.pdf" in r.message


def test_wait_image_and_gone(tmp_path):
    rng = np.random.default_rng(4)
    screen = rng.integers(0, 256, (300, 400, 3), dtype=np.uint8)
    im.write_png(tmp_path / "assets" / "ikon.png", screen[100:130, 200:240])
    empty = np.zeros_like(screen)
    frames = iter([empty, empty, screen])
    s = step("wait_image", 5, image="assets/ikon.png")
    r, _, _ = run_steps([s], tmp_path, extra={"grab": lambda *a: next(frames)})
    assert r.ok
    s = step("wait_image_gone", 0.2, image="assets/ikon.png")
    r, _, _ = run_steps([s], tmp_path, extra={"grab": lambda *a: screen})
    assert r.status == "gagal" and "skor 1.00" in r.message
    im.write_png(tmp_path / "assets" / "polos.png", np.full((20, 20, 3), 9, np.uint8))
    r, _, _ = run_steps([step("wait_image", 1, image="assets/polos.png")], tmp_path)
    assert r.status == "gagal" and "terlalu polos" in r.message


# ---------------------------------------------------------- locator OCR
def test_locator_ocr_method_prefers_exact_and_nearest(tmp_path):
    win = W(3, "Kasir", "kasir.exe", left=100, top=100, right=700, bottom=500)
    lines = [L("Simpan sebagai", 150, 150, w=140), L("Simpan", 400, 400, w=60),
             L("Simpan", 150, 420, w=60)]
    seen = []

    def fake_ocr(image, origin):
        seen.append((image.shape, origin))
        return lines
    loc = Locator(RunToken(), {}, list_windows=lambda: [win], own_pid=OWN, ocr=fake_ocr,
                  grab=lambda l, t, w, h: np.zeros((h, w, 3), np.uint8),
                  screen_bounds=lambda: (0, 0, 1920, 1080))
    p = {"pos": {"x": 0, "y": 0}, "rel_pos": {"x": 330, "y": 300}, "window_title": "Kasir",
         "window_process": "kasir.exe", "ocr_text": "simpan", "locator_order": ["ocr"]}
    t = loc.locate(p, 0)
    assert (t.method, t.x, t.y) == ("ocr", 430, 410)      # persis & terdekat
    assert seen[0] == ((400, 600, 3), (100, 100))          # hanya area jendela
    with pytest.raises(TargetNotFound, match="tidak ditemukan"):
        loc.locate({**p, "ocr_text": "Hapus"}, 0)


# ------------------------------------------------------ OCR sungguhan
def test_real_ocr_reads_rendered_text_offline():
    from app.core.ocr import get_engine
    img = np.full((80, 420, 3), 255, np.uint8)
    cv2.putText(img, "Resi JP1234567", (10, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)
    lines = get_engine().read(img, (1000, 500))
    found = find_text(lines, "JP1234567", "mirip", similarity=0.8)
    assert found, [l.text for l in lines]
    x, y = found[0].center
    assert 1000 < x < 1420 and 500 < y < 580
