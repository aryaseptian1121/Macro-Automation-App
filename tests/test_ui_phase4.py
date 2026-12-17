"""Fase 4: tombol tes area di editor (OCR dan gambar), dengan layar/OCR palsu."""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from app.core import image_match as im  # noqa: E402
from app.core import ocr, screen  # noqa: E402
from app.core.ocr import OcrLine  # noqa: E402
from app.core.schema import new_step  # noqa: E402
from app.ui.step_editor import StepEditor, area_test  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def fake_screen(monkeypatch):
    img = np.random.default_rng(3).integers(0, 256, (200, 300, 3), dtype=np.uint8)
    monkeypatch.setattr(screen, "area_rect", lambda area: (100, 50, 300, 200))
    monkeypatch.setattr(screen, "grab", lambda l, t, w, h: img)

    class Engine:
        def read(self, image, origin):
            return [OcrLine("Total: 15.000", 0.9, origin[0] + 10, origin[1] + 10,
                            origin[0] + 140, origin[1] + 30)]
    monkeypatch.setattr(ocr, "get_engine", lambda: Engine())
    return img


def test_area_test_ocr_found_and_missing(fake_screen):
    s = new_step("wait_text")
    s.params["text"] = "15.000"
    ok, text, point = area_test(s, None)
    assert ok and "terlihat 1 kali" in text and point is not None
    s.params["text"] = "Lunas"
    ok, text, point = area_test(s, None)
    assert not ok and "Total: 15.000" in text and point is None
    r = new_step("ocr_read_to_variable")
    ok, text, _ = area_test(r, None)
    assert ok and "Terbaca" in text


def test_area_test_image(fake_screen, tmp_path):
    im.write_png(tmp_path / "assets" / "g.png", fake_screen[40:70, 60:110])
    s = new_step("wait_image")
    s.params["image"] = "assets/g.png"
    ok, text, point = area_test(s, tmp_path)
    assert ok and point == (100 + 60 + 25, 50 + 40 + 15)


def test_area_button_only_on_ocr_and_image_steps(qapp, tmp_path):
    ed = StepEditor()
    ed.set_macro_dir(tmp_path)

    def has_button(type_name):
        ed.set_step(new_step(type_name))
        return any(b.objectName() == "testAreaButton" for b in ed.findChildren(QPushButton))
    assert has_button("wait_text") and has_button("ocr_read_to_variable")
    assert has_button("wait_image") and has_button("if_text_exists")
    assert not has_button("wait_screen_stable") and not has_button("click")
