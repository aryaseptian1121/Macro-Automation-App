"""Fase 3: overlay picker, ambil target/gambar dari layar, dan Tes Cari Target."""
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from app.core import image_match as im  # noqa: E402
from app.core import target_capture as tc  # noqa: E402
from app.core.schema import new_step  # noqa: E402
from app.ui.overlay_picker import (MonitorRect, PickResult, ScreenPicker,  # noqa: E402
                                   normalize_rect)
from app.ui.step_editor import StepEditor  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def wait_until(qapp, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def fake_shot(w=400, h=300, seed=2):
    return np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)


# ----------------------------------------------------------- target_capture
def test_point_target_params_like_recording(tmp_path):
    shot = fake_shot()
    info = tc.PointInfo(window_title="Kasir", window_process="kasir.exe",
                        window_class="KasirWnd", win_left=-100, win_top=10, has_window=True,
                        uia={"automation_id": "btnOk", "name": "OK", "control_type": "Button",
                             "rect": (-80, 40, -20, 70)},
                        scale=1.25)
    p = tc.point_target_params(-50, 50, info, shot, (-200, 0), tmp_path,
                               {"locator_order": ["absolute"]})
    assert p["pos"] == {"x": -50, "y": 50} and p["rel_pos"] == {"x": 50, "y": 40}
    assert (p["window_title"], p["window_class"]) == ("Kasir", "KasirWnd")
    assert p["uia_automation_id"] == "btnOk" and p["uia_offset"] == {"x": 30, "y": 10}
    assert p["uia_size"] == {"x": 60, "y": 30}
    assert p["image_scale"] == 1.25
    assert p["locator_order"] == ["uia", "image", "ocr", "relative"]
    saved = im.read_image(tmp_path / p["image"])
    assert saved.shape[:2] == (64, 64)
    ox, oy = p["image_offset"]["x"], p["image_offset"]["y"]
    # Piksel di titik klik pada potongan = piksel di layar.
    assert (saved[oy, ox] == shot[50, 150]).all()


def test_point_without_window_uses_image_then_absolute(tmp_path):
    p = tc.point_target_params(5, 5, tc.PointInfo(), fake_shot(), (0, 0), tmp_path, {})
    assert p["locator_order"] == ["image", "absolute"]
    assert p["window_title"] == "" and p["uia_name"] == ""
    p2 = tc.point_target_params(5, 5, tc.PointInfo(), None, (0, 0), None, {})
    assert p2["locator_order"] == ["absolute"] and "image" not in p2


def test_image_target_params_offset_and_order():
    params = {"pos": {"x": 120, "y": 60}, "locator_order": ["uia", "relative"]}
    p = tc.image_target_params(100, 50, 40, 20, "assets/g.png", 1.0, params)
    assert p["image_offset"] == {"x": 20, "y": 10}
    assert p["locator_order"] == ["uia", "image", "relative"]
    params["pos"] = {"x": 0, "y": 0}
    p = tc.image_target_params(100, 50, 40, 20, "assets/g.png", 0, params)
    assert p["image_offset"] == {"x": 20, "y": 10} and p["image_scale"] == 0.0
    params["pos"] = {"x": 105, "y": 52}
    assert tc.image_target_params(100, 50, 40, 20, "a", 1, params)["image_offset"] == \
        {"x": 5, "y": 2}


def test_save_crop_and_too_small(tmp_path):
    shot = fake_shot()
    rel = tc.save_crop(shot, (-100, 0), -90, 20, 30, 15, tmp_path)
    img = im.read_image(tmp_path / rel)
    assert img.shape[:2] == (15, 30) and (img == shot[20:35, 10:40]).all()
    with pytest.raises(im.ImageError):
        tc.save_crop(shot, (0, 0), 1000, 1000, 10, 10, tmp_path)


def test_normalize_rect():
    assert normalize_rect(10, 20, 4, 8) == (4, 8, 7, 13)


# ------------------------------------------------------------- picker Qt
def test_picker_rect_and_point_and_cancel(qapp):
    picker = ScreenPicker()
    results = []
    picker.finished.connect(results.append)
    mons = [MonitorRect(0, 0, 400, 300, "x")]

    picker.active, picker.mode = True, "rect"
    picker.open_with(fake_shot(), (0, 0), mons)
    assert len(picker.surfaces) == 1
    picker.surfaces[0].grab()                 # paintEvent tanpa error
    picker.on_press(10, 10)
    picker.on_move(12, 12)
    assert picker.selection() == (10, 10, 3, 3)
    picker.surfaces[0].grab()
    picker.on_release(11, 11)                 # terlalu kecil: diabaikan
    assert picker.active
    picker.on_press(10, 10)
    picker.on_release(49, 29)
    assert wait_until(qapp, lambda: results)
    r = results.pop()
    assert (r.mode, r.x, r.y, r.w, r.h) == ("rect", 10, 10, 40, 20)
    assert r.shot is not None and picker.surfaces == []

    picker.active, picker.mode = True, "point"
    picker.open_with(fake_shot(), (0, 0), mons)
    picker.on_move(100, 120)
    picker.confirm_at_cursor()
    assert wait_until(qapp, lambda: results)
    assert (results[-1].mode, results[-1].x, results[-1].y) == ("point", 100, 120)

    picker.active = True
    picker.open_with(fake_shot(), (0, 0), mons)
    picker.cancel()
    assert wait_until(qapp, lambda: len(results) == 2)
    assert results[-1] is None


# -------------------------------------------------------------- editor
def make_editor(tmp_path, step):
    ed = StepEditor()
    ed.set_macro_dir(tmp_path)
    ed.set_step(step)
    edits = []
    ed.stepEdited.connect(lambda s, k: edits.append((s, k)))
    return ed, edits


def buttons(ed):
    return {b.objectName(): b for b in ed.findChildren(QPushButton) if b.objectName()}


def test_editor_has_target_tools_only_for_target_steps(qapp, tmp_path):
    ed, _ = make_editor(tmp_path, new_step("click"))
    names = buttons(ed)
    assert {"pickTargetButton", "testTargetButton", "captureImageButton"} <= set(names)
    ed.set_step(new_step("type_text"))
    assert "pickTargetButton" not in buttons(ed)
    ed.set_step(new_step("wait_image"))
    names = buttons(ed)
    assert "captureImageButton" in names and "pickTargetButton" not in names


def test_editor_apply_target_pick(qapp, tmp_path, monkeypatch):
    step = new_step("click")
    ed, edits = make_editor(tmp_path, step)
    info = tc.PointInfo(window_title="Kasir", window_process="kasir.exe", win_left=0,
                        win_top=0, has_window=True,
                        uia={"name": "Simpan", "control_type": "Button",
                             "rect": (90, 90, 150, 120)}, scale=1.0)
    monkeypatch.setattr(tc, "read_point_info", lambda x, y: info)
    ed.apply_pick("target", "pos", PickResult("point", 100, 100, shot=fake_shot()))
    assert len(edits) == 1                      # satu langkah undo
    p = edits[0][0].params
    assert p["pos"] == {"x": 100, "y": 100} and p["uia_name"] == "Simpan"
    assert (tmp_path / p["image"]).exists()
    assert "Target diambil" in ed.tool_status.text() and "Simpan" in ed.tool_status.text()


def test_editor_capture_image_and_area_and_drag_end(qapp, tmp_path):
    step = new_step("click")
    step.params["pos"] = {"x": 30, "y": 25}
    ed, edits = make_editor(tmp_path, step)
    ed.apply_pick("image", "image", PickResult("rect", 20, 20, 40, 20, shot=fake_shot()))
    p = edits[-1][0].params
    assert p["image_offset"] == {"x": 10, "y": 5}
    assert im.read_image(tmp_path / p["image"]).shape[:2] == (20, 40)

    wait = new_step("wait_text")
    ed.set_step(wait)
    ed.apply_pick("area", "area", PickResult("rect", -50, 5, 100, 40))
    assert edits[-1][0].params["area"] == {"x": -50, "y": 5, "w": 100, "h": 40}

    wimg = new_step("wait_image")
    ed.set_step(wimg)
    ed.apply_pick("image", "image", PickResult("rect", 0, 0, 10, 10, shot=fake_shot()))
    assert edits[-1][0].params["image"].startswith("assets/")
    assert "image_offset" not in edits[-1][0].params

    drag = new_step("drag")
    drag.params.update(pos={"x": 300, "y": 200}, rel_pos={"x": 100, "y": 50})
    ed.set_step(drag)
    ed.apply_pick("end", "end_pos", PickResult("point", 500, 260))
    p = edits[-1][0].params
    assert p["end_pos"] == {"x": 500, "y": 260} and p["end_rel_pos"] == {"x": 300, "y": 110}


def test_editor_test_target_reports_error_without_click(qapp, tmp_path):
    step = new_step("click")
    step.params.update(locator_order=["uia", "image"])
    ed, _ = make_editor(tmp_path, step)
    ed._busy = True
    ed._run_test(dict(step.params), {}, tmp_path, 0.1)
    assert wait_until(qapp, lambda: not ed._busy)
    assert ed.tool_status.text().startswith("✖") and "metode" in ed.tool_status.text()


def test_close_window_has_no_error_from_undo_stack(qapp, tmp_path, monkeypatch):
    import sys

    from app.storage.settings import AppPaths, AppSettings
    from app.ui.main_window import MainWindow

    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: errors.append(exc))
    paths = AppPaths.for_base(tmp_path)
    w = MainWindow(paths, AppSettings(paths.settings_file))
    w.new_macro = lambda: None
    folder, _ = w.repo.create("Uji tutup")
    w.refresh_macro_list()
    w.load_macro(folder)
    w.step_list.add_step("click")              # perubahan belum disimpan
    w._confirm_discard = lambda: True           # pengguna memilih buang perubahan
    assert w.close()
    import shiboken6
    shiboken6.delete(w)          # hancurkan objek C++ sekarang, seperti saat aplikasi keluar
    qapp.processEvents()
    assert errors == []
