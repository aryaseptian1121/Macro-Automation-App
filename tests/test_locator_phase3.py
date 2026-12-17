"""Fase 3: locator elemen UIA dan template gambar, dengan layar dan UIA palsu."""
import time
from dataclasses import dataclass

import cv2
import numpy as np
import pytest

from app.actions.input_backend import DryRunBackend
from app.core import image_match as im
from app.core.locator import Locator, TargetNotFound, pick_nearest, uia_click_point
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


class FakeScreen:
    """Desktop buatan: gambar acak (tekstur unik) dengan pojok kiri atas di (ox, oy)."""

    def __init__(self, width=1200, height=900, ox=0, oy=0, seed=1, smooth=False):
        rng = np.random.default_rng(seed)
        img = rng.integers(0, 256, (height, width, 3), dtype=np.uint8)
        if smooth:
            img = cv2.GaussianBlur(img, (0, 0), 3)
            img = cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX)
        self.img = img
        self.ox, self.oy = ox, oy
        self.grabs = 0

    def bounds(self):
        h, w = self.img.shape[:2]
        return self.ox, self.oy, w, h

    def grab(self, left, top, width, height):
        self.grabs += 1
        x, y = left - self.ox, top - self.oy
        return self.img[y:y + height, x:x + width].copy()

    def crop(self, x, y, w, h):
        return self.img[y - self.oy:y - self.oy + h, x - self.ox:x - self.ox + w].copy()

    def paste(self, x, y, patch):
        h, w = patch.shape[:2]
        self.img[y - self.oy:y - self.oy + h, x - self.ox:x - self.ox + w] = patch


def save_template(tmp_path, image, name="t.png"):
    im.write_png(tmp_path / "assets" / name, image)
    return f"assets/{name}"


def make_locator(tmp_path, windows, screen=None, uia=None, scale=1.0):
    screen = screen or FakeScreen()
    return Locator(RunToken(), {}, list_windows=lambda: list(windows), own_pid=OWN,
                   macro_dir=tmp_path, uia_finder=uia, grab=screen.grab,
                   screen_bounds=screen.bounds, scale_at=lambda x, y: scale)


def params(**over):
    p = {"pos": {"x": 330, "y": 260}, "rel_pos": {"x": 230, "y": 160},
         "window_title": "Kasir", "window_process": "kasir.exe", "window_class": "",
         "uia_automation_id": "", "uia_name": "", "uia_control_type": "",
         "uia_offset": {"x": 0, "y": 0}, "uia_size": {"x": 0, "y": 0},
         "image": "", "image_offset": {"x": 0, "y": 0}, "image_scale": 0.0,
         "threshold": 0.85, "locator_order": ["uia", "image", "relative"]}
    p.update(over)
    return p


WIN = W(5, "Kasir", "kasir.exe", left=100, top=100, right=900, bottom=700)


# ------------------------------------------------------------------ gambar
def test_image_found_after_window_moved(tmp_path):
    screen = FakeScreen()
    moved = W(5, "Kasir", "kasir.exe", left=250, top=180, right=1050, bottom=780)
    # Tombol sebenarnya ada di (250+230+7, 180+160-4): sedikit bergeser dari titik relatif.
    patch = screen.crop(470, 320, 40, 30)
    rel = save_template(tmp_path, patch)
    loc = make_locator(tmp_path, [moved], screen)
    t = loc.locate(params(image=rel, image_offset={"x": 17, "y": 16},
                          locator_order=["image", "relative"]), timeout_s=0)
    assert (t.x, t.y, t.method, t.hwnd) == (487, 336, "image", 5)
    assert "skor 1.00" in t.detail


def test_image_nearest_of_duplicates_and_ambiguous(tmp_path):
    screen = FakeScreen()
    patch = screen.crop(300, 250, 40, 30)
    screen.paste(600, 250, patch)                       # salinan kedua, jauh
    rel = save_template(tmp_path, patch)
    loc = make_locator(tmp_path, [WIN], screen)
    p = params(image=rel, image_offset={"x": 20, "y": 15}, locator_order=["image"],
               rel_pos={"x": 220, "y": 165})            # rekaman dekat salinan pertama
    t = loc.locate(p, timeout_s=0)
    assert (t.x, t.y) == (320, 265)
    assert "2 cocok" in t.detail
    # Titik rekaman tepat di tengah kedua salinan: tidak bisa dipastikan.
    p["rel_pos"] = {"x": (320 + 620) // 2 - 100, "y": 165}
    with pytest.raises(TargetNotFound, match="sama dekat"):
        loc.locate(p, timeout_s=0)


def test_flat_template_is_rejected(tmp_path):
    rel = save_template(tmp_path, np.full((30, 40, 3), 240, np.uint8))
    loc = make_locator(tmp_path, [WIN])
    with pytest.raises(TargetNotFound, match="terlalu polos"):
        loc.locate(params(image=rel, locator_order=["image"]), timeout_s=0)


def test_missing_template_file_reports_clearly(tmp_path):
    loc = make_locator(tmp_path, [WIN])
    with pytest.raises(TargetNotFound, match="tidak ditemukan"):
        loc.locate(params(image="assets/hilang.png", locator_order=["image"]), timeout_s=0)


def test_image_not_on_screen_reports_best_score(tmp_path):
    other = FakeScreen(seed=99).crop(10, 10, 40, 30)
    rel = save_template(tmp_path, other)
    loc = make_locator(tmp_path, [WIN])
    with pytest.raises(TargetNotFound, match="kecocokan terbaik 0\\.\\d\\d, ambang 0.85"):
        loc.locate(params(image=rel, locator_order=["image"]), timeout_s=0)


def test_image_search_limited_to_target_window(tmp_path):
    screen = FakeScreen()
    patch = screen.crop(1000, 800, 40, 30)              # di luar jendela Kasir
    rel = save_template(tmp_path, patch)
    loc = make_locator(tmp_path, [WIN], screen)
    with pytest.raises(TargetNotFound, match="tidak ditemukan di 'Kasir'"):
        loc.locate(params(image=rel, locator_order=["image"]), timeout_s=0)


def test_fallback_waits_grace_period_before_relative(tmp_path):
    rel = save_template(tmp_path, FakeScreen(seed=7).crop(10, 10, 40, 30))
    loc = make_locator(tmp_path, [WIN])
    p = params(image=rel, locator_order=["image", "relative"])
    start = time.monotonic()
    t = loc.locate(p, timeout_s=5)
    elapsed = time.monotonic() - start
    assert t.method == "relative" and (t.x, t.y) == (330, 260)
    assert 0.9 <= elapsed < 2.0
    # Batas waktu 0: langsung pakai cadangan.
    start = time.monotonic()
    assert loc.locate(p, timeout_s=0).method == "relative"
    assert time.monotonic() - start < 0.5


def test_relative_first_in_order_is_not_delayed(tmp_path):
    rel = save_template(tmp_path, FakeScreen(seed=7).crop(10, 10, 40, 30))
    loc = make_locator(tmp_path, [WIN])
    start = time.monotonic()
    t = loc.locate(params(image=rel, locator_order=["relative", "image"]), timeout_s=5)
    assert t.method == "relative" and time.monotonic() - start < 0.5


def test_image_appearing_later_wins_over_fallback(tmp_path):
    import threading
    screen = FakeScreen()
    patch = FakeScreen(seed=5).crop(0, 0, 40, 30)
    rel = save_template(tmp_path, patch)
    loc = make_locator(tmp_path, [WIN], screen)
    threading.Timer(0.4, screen.paste, args=(400, 300, patch)).start()
    t = loc.locate(params(image=rel, image_offset={"x": 5, "y": 5},
                          locator_order=["image", "relative"]), timeout_s=5)
    assert (t.method, t.x, t.y) == ("image", 405, 305)


def test_image_scaled_for_new_display_scale(tmp_path):
    screen = FakeScreen(smooth=True)
    base = FakeScreen(seed=3, smooth=True).crop(0, 0, 48, 36)
    big = cv2.resize(base, (72, 54), interpolation=cv2.INTER_LINEAR)
    screen.paste(400, 300, big)
    rel = save_template(tmp_path, base)
    p = params(image=rel, image_offset={"x": 24, "y": 18}, image_scale=1.0,
               locator_order=["image"])
    loc = make_locator(tmp_path, [WIN], screen, scale=1.5)
    t = loc.locate(p, timeout_s=0)
    assert abs(t.x - 436) <= 2 and abs(t.y - 327) <= 2
    assert "diskalakan 1.50x" in t.detail


def test_image_on_monitor_with_negative_coordinates(tmp_path):
    screen = FakeScreen(width=1920, height=900, ox=-1920)
    win = W(8, "Kasir", "kasir.exe", left=-1500, top=100, right=-700, bottom=700)
    patch = screen.crop(-1200, 400, 40, 30)
    rel = save_template(tmp_path, patch)
    loc = make_locator(tmp_path, [win], screen)
    t = loc.locate(params(image=rel, image_offset={"x": 10, "y": 10},
                          rel_pos={"x": 310, "y": 310}, locator_order=["image"]), timeout_s=0)
    assert (t.x, t.y, t.hwnd) == (-1190, 410, 8)


def test_image_without_window_searches_whole_screen(tmp_path):
    screen = FakeScreen()
    patch = screen.crop(1000, 800, 40, 30)
    rel = save_template(tmp_path, patch)
    loc = make_locator(tmp_path, [], screen)
    p = params(image=rel, window_title="", window_process="", pos={"x": 1010, "y": 810},
               image_offset={"x": 10, "y": 10}, locator_order=["image"])
    t = loc.locate(p, timeout_s=0)
    assert (t.x, t.y, t.hwnd) == (1010, 810, 0)


# --------------------------------------------------------------------- UIA
def fake_uia(rects, calls=None):
    def finder(hwnd, aid, name, ctype):
        if calls is not None:
            calls.append((hwnd, aid, name, ctype))
        return list(rects)
    return finder


def test_uia_uses_recorded_offset_inside_element(tmp_path):
    calls = []
    loc = make_locator(tmp_path, [WIN], uia=fake_uia([(500, 400, 600, 430)], calls))
    t = loc.locate(params(uia_automation_id="btnSimpan", uia_control_type="Button",
                          uia_offset={"x": 10, "y": 5}, uia_size={"x": 100, "y": 30}),
                   timeout_s=0)
    assert (t.x, t.y, t.method, t.hwnd) == (510, 405, "uia", 5)
    assert calls == [(5, "btnSimpan", "", "Button")]


def test_uia_offset_scales_when_element_resized():
    p = params(uia_offset={"x": 50, "y": 10}, uia_size={"x": 100, "y": 20})
    assert uia_click_point((0, 0, 200, 40), p, None) == (100, 20)


def test_uia_old_recording_uses_expected_point_or_center():
    p = params()
    assert uia_click_point((300, 200, 400, 300), p, (310, 220)) == (310, 220)
    assert uia_click_point((300, 200, 400, 300), p, (10, 10)) == (350, 250)


def test_uia_nearest_and_ambiguous(tmp_path):
    rects = [(300, 250, 360, 270), (600, 250, 660, 270)]
    loc = make_locator(tmp_path, [WIN], uia=fake_uia(rects))
    p = params(uia_name="OK", uia_offset={"x": 30, "y": 10}, uia_size={"x": 60, "y": 20},
               locator_order=["uia"])
    assert loc.locate(p, timeout_s=0).x == 330
    p["rel_pos"] = {"x": (330 + 630) // 2 - 100, "y": 160}
    with pytest.raises(TargetNotFound, match="sama dekat"):
        loc.locate(p, timeout_s=0)


def test_uia_ignores_elements_outside_window(tmp_path):
    loc = make_locator(tmp_path, [WIN], uia=fake_uia([(950, 50, 990, 80)]))
    with pytest.raises(TargetNotFound, match="tidak ditemukan"):
        loc.locate(params(uia_name="X", locator_order=["uia"]), timeout_s=0)


def test_uia_error_falls_back_to_relative(tmp_path):
    def broken(*_a):
        raise RuntimeError("COM macet")
    loc = make_locator(tmp_path, [WIN], uia=broken)
    t = loc.locate(params(uia_name="Simpan"), timeout_s=0)
    assert t.method == "relative"
    with pytest.raises(TargetNotFound, match="COM macet"):
        loc.locate(params(uia_name="Simpan", locator_order=["uia"]), timeout_s=0)


def test_uia_needs_window_info(tmp_path):
    loc = make_locator(tmp_path, [], uia=fake_uia([]))
    p = params(uia_name="Simpan", window_title="", window_process="", locator_order=["uia"])
    assert loc.inapplicable("uia", p) == "elemen UIA butuh info jendela"
    assert not loc.needs_visible_window(p)
    assert loc.needs_visible_window(params(uia_name="Simpan"))


def test_pick_nearest_without_expected_uses_score():
    best, _ = pick_nearest([(0, 0, 0.9), (50, 50, 0.99)], None, "x")
    assert best == (50, 50, 0.99)
    best, reason = pick_nearest([(0, 0, 0.95), (50, 50, 0.95)], None, "x")
    assert best is None and "tidak ada posisi" in reason


# ---------------------------------------------------- playback + fokus dulu
class FocusBackend(DryRunBackend):
    def window_at(self, x, y):
        return (5, 100, "Kasir")


def test_player_focuses_window_before_image_search_then_clicks(tmp_path):
    screen = FakeScreen()
    patch = screen.crop(470, 320, 40, 30)
    rel = save_template(tmp_path, patch)
    step = new_step("click")
    step.params.update(params(image=rel, image_offset={"x": 20, "y": 15}))
    token = RunToken()
    backend = FocusBackend()
    loc = Locator(token, {}, list_windows=lambda: [WIN], own_pid=OWN, macro_dir=tmp_path,
                  uia_finder=fake_uia([]), grab=screen.grab, screen_bounds=screen.bounds,
                  scale_at=lambda x, y: 1.0)
    player = Player(Macro(name="Uji", steps=[step]), tmp_path, tmp_path,
                    RunOptions(countdown_s=0), token=token, backend=backend, locator=loc,
                    callbacks=PlayerCallbacks(), screenshot=lambda *_: "")
    result = player.run()
    assert result.ok, result.message
    assert backend.calls[0] == ("focus", 5)
    assert ("click", 490, 335, "left", 1) in backend.calls


def test_permanent_image_problem_skips_grace_period(tmp_path):
    rel = save_template(tmp_path, np.full((30, 40, 3), 240, np.uint8))
    loc = make_locator(tmp_path, [WIN])
    start = time.monotonic()
    t = loc.locate(params(image=rel, locator_order=["image", "relative"]), timeout_s=5)
    assert t.method == "relative" and time.monotonic() - start < 0.5
    start = time.monotonic()
    with pytest.raises(TargetNotFound, match="terlalu polos"):
        loc.locate(params(image=rel, locator_order=["image"]), timeout_s=5)
    assert time.monotonic() - start < 0.5
