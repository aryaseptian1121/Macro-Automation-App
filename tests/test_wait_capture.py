"""Fitur F8 "tunggu loading" saat merekam."""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.recorder import RecEvent, StepBuilder  # noqa: E402
from app.core.safety import GlobalHotkeys  # noqa: E402
from app.core.schema import new_step  # noqa: E402
from app.ui import wait_capture as wc  # noqa: E402
from app.ui.overlay_picker import PickResult  # noqa: E402

MON = [wc.Rect(0, 0, 1920, 1080), wc.Rect(1920, 0, 1280, 1024)]


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


def test_build_wait_image_uses_whole_monitor():
    s = wc.build_wait_step("image", wc.Rect(2000, 100, 80, 30), MON, image="assets/tunggu_1.png")
    assert s.type == "wait_image" and s.params["image"] == "assets/tunggu_1.png"
    assert s.params["area"] == {"x": 1920, "y": 0, "w": 1280, "h": 1024}
    assert s.timeout_s == wc.WAIT_TIMEOUT_S


def test_build_wait_text_uses_area_around_selection_clamped():
    s = wc.build_wait_step("text", wc.Rect(50, 20, 200, 40), MON, text="  Simpan \n data ")
    assert s.type == "wait_text" and s.params["text"] == "Simpan data"
    assert s.params["area"] == {"x": 0, "y": 0, "w": 50 + 200 + wc.OCR_MARGIN_X,
                                "h": 20 + 40 + wc.OCR_MARGIN_Y}
    assert "Simpan data" in s.label
    with pytest.raises(ValueError):
        wc.build_wait_step("text", wc.Rect(0, 0, 10, 10), MON, text="  ")
    with pytest.raises(ValueError):
        wc.build_wait_step("image", wc.Rect(0, 0, 10, 10), MON)


def test_builder_insert_replaces_waiting_gap():
    b = StepBuilder(double_click_ms=500, double_click_px=4)
    b.feed(RecEvent("down", 1.0, x=10, y=10, button="left", ctx=None))
    b.feed(RecEvent("up", 1.05, x=10, y=10, button="left"))
    wait = new_step("wait_image")
    b.insert(wait, 9.0)            # pengguna menunggu loading ±8 detik
    b.feed(RecEvent("down", 9.5, x=20, y=20, button="left", ctx=None))
    b.feed(RecEvent("up", 9.55, x=20, y=20, button="left"))
    steps = b.finish()
    assert [s.type for s in steps] == ["click", "wait_image", "click"]
    assert steps[0].delay_after_ms == 0           # jeda 8 detik TIDAK disimpan
    assert steps[1].delay_after_ms == 500         # setelah tunggu: jeda normal


def test_global_hotkeys_wait_key():
    from pynput.keyboard import Key
    calls = []
    hk = GlobalHotkeys(on_wait=lambda: calls.append("wait"), wait_key="f8")
    hk._on_press(Key.f8)
    hk._on_release(Key.f8)
    assert calls == ["wait"] and "f8" in hk.hotkey_names


def _pick(tmp_path):
    (tmp_path / "assets").mkdir(exist_ok=True)
    shot = np.full((300, 400, 3), 255, np.uint8)
    shot[100:140, 100:220] = (40, 120, 200)
    return PickResult("rect", 100, 100, 120, 40, shot=shot, origin=(0, 0))


@pytest.mark.parametrize("choice,expected", [("image", "wait_image"), ("text", "wait_text"),
                                             ("", None)])
def test_wait_capture_flow(qapp, tmp_path, monkeypatch, choice, expected):
    monkeypatch.setattr(wc, "read_text", lambda shot, origin, sel: "Proses selesai")
    asked = []

    def ask(image, text):
        asked.append((image, text))
        return choice

    cap = wc.WaitCapture(lambda: tmp_path, ask=ask)
    got, done = [], []
    cap.stepReady.connect(got.append)
    cap.finished.connect(lambda: done.append(True))
    cap.active = True
    cap._on_picked(_pick(tmp_path))
    for _ in range(200):
        qapp.processEvents()
        if done:
            break
        import time
        time.sleep(0.01)
    assert done and not cap.active
    image, text = asked[0]
    assert text == "Proses selesai"
    # gambar hanya disimpan kalau dipakai step
    assert (tmp_path / image).is_file() == (expected == "wait_image")
    if expected is None:
        assert got == []
    else:
        assert got[0].type == expected


def test_wait_capture_cancelled_pick(qapp, tmp_path):
    cap = wc.WaitCapture(lambda: tmp_path, ask=lambda i, t: "image")
    done = []
    cap.finished.connect(lambda: done.append(True))
    cap.active = True
    cap._on_picked(None)
    assert done and not cap.active


def test_read_text_real_ocr():
    """OCR sungguhan pada gambar teks buatan (butuh model rapidocr)."""
    cv2 = pytest.importorskip("cv2")
    img = np.full((80, 400, 3), 255, np.uint8)
    cv2.putText(img, "Loading done", (10, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    text = wc.read_text(img, (0, 0), wc.Rect(0, 0, 400, 80))
    assert "Loading" in text
