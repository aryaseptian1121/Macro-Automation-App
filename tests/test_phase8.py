"""Fase 8: tes mandiri (--self-test), skrip build, dan shortcut."""
import importlib.util
from pathlib import Path

import pytest

from app import selftest

ROOT = Path(__file__).resolve().parents[1]


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_selftest_cli_writes_report(tmp_path, monkeypatch):
    def boom():
        raise RuntimeError("rusak")
    monkeypatch.setattr(selftest, "CHECKS", [("Satu", lambda: "baik"), ("Dua", boom)])
    code = selftest.run_cli(tmp_path)
    text = (tmp_path / "selftest.txt").read_text(encoding="utf-8")
    assert code == 1
    assert "[LULUS] Satu: baik" in text and "[GAGAL] Dua: RuntimeError: rusak" in text
    monkeypatch.setattr(selftest, "CHECKS", [("Satu", lambda: "baik")])
    assert selftest.run_cli(tmp_path) == 0
    assert "SEMUA LULUS" in (tmp_path / "selftest.txt").read_text(encoding="utf-8")


def test_selftest_light_checks_pass():
    for name, fn in selftest.CHECKS:
        if name in ("Playback (dry run)", "Excel (openpyxl)", "Variabel rahasia"):
            assert fn()


def test_build_args_bundle_ocr_and_icon():
    build = load_tool("build_exe")
    args = build.pyinstaller_args()
    joined = " ".join(args)
    assert "--collect-all rapidocr" in joined and "--windowed" in args
    assert "--onedir" in args and "comtypes.gen" in joined
    icon = Path(args[args.index("--icon") + 1])
    assert icon.is_file()
    assert set(build.USER_DATA).isdisjoint(build.PROGRAM_ITEMS)


def test_build_install_keeps_user_data(tmp_path, monkeypatch):
    build = load_tool("build_exe")
    stage = tmp_path / "stage"
    (stage / "_internal").mkdir(parents=True)
    (stage / "MacroFlow.exe").write_bytes(b"baru")
    dist = tmp_path / "dist" / "MacroFlow"
    (dist / "macros" / "A").mkdir(parents=True)
    (dist / "macros" / "A" / "macro.json").write_text("{}", encoding="utf-8")
    (dist / "_internal").mkdir()
    (dist / "_internal" / "lama.dll").write_bytes(b"x")
    (dist / "MacroFlow.exe").write_bytes(b"lama")
    monkeypatch.setattr(build, "DIST", dist)
    build.install_program(stage)
    assert (dist / "MacroFlow.exe").read_bytes() == b"baru"
    assert not (dist / "_internal" / "lama.dll").exists()
    assert (dist / "macros" / "A" / "macro.json").is_file()
    assert (dist / "assets" / "MacroFlow.ico").is_file()


def test_shortcut_tool_paths():
    sc = load_tool("buat_shortcut")
    assert sc.EXE.name == "MacroFlow.exe" and sc.EXE.parent.name == "MacroFlow"


@pytest.mark.skipif(not (ROOT / "dist" / "MacroFlow" / "MacroFlow.exe").is_file(),
                    reason="exe belum di-build")
def test_built_exe_has_ocr_models():
    internal = ROOT / "dist" / "MacroFlow" / "_internal"
    assert list((internal / "rapidocr" / "models").glob("*.onnx"))
    assert (internal / "rapidocr" / "config.yaml").is_file()


# ---------------------------------------------- perbaikan dari uji Notepad 10x
def test_release_all_skips_modifiers_not_held(monkeypatch):
    """Key-up Alt/Win tanpa key-down membuka menu/Start: jangan dikirim."""
    from app.actions import input_backend as ib

    class FakeKb:
        def __init__(self):
            self.released = []

        def release(self, key):
            self.released.append(key)

    b = ib.PynputBackend.__new__(ib.PynputBackend)
    b._held_buttons, b._held_keys, b._keyboard = set(), [], FakeKb()
    monkeypatch.setattr(ib, "modifier_is_down", lambda name: name == "shift")
    b.release_all()
    assert b._keyboard.released == [ib.pynput_key("shift")]


def test_type_settle_bounds():
    from app.actions.input_backend import type_settle_s
    assert type_settle_s(0) == 0.15 and type_settle_s(20) == pytest.approx(0.21)
    assert type_settle_s(10_000) == 0.5


def test_open_app_waits_until_window_stops_changing(tmp_path):
    from tests.test_phase5 import FakeOps, win
    import numpy as np
    windows = [win(1, "Lain", "lain.exe", 10)]
    ops = FakeOps(windows)
    ops.window_info = lambda h: next((w for w in windows if w.hwnd == h), None)
    idle = []
    ops.wait_input_idle = lambda pid, ms: idle.append(pid) or True
    frames = iter([0, 50, 120, 120])     # layar masih berubah 2x lalu stabil
    grabs = []

    def grab(l, t, w, h):
        v = next(frames, 120)
        grabs.append(v)
        return np.full((h, w, 3), v, np.uint8)

    def launch(*a):
        windows.insert(0, win(7, "Baru", "baru.exe", 77))
        return 77

    exe = tmp_path / "baru.exe"
    exe.write_bytes(b"MZ")
    from tests.test_phase4 import step
    s = step("open_app", path=str(exe), window_title="Baru")
    s.timeout_s = 5
    from tests.test_phase4 import run_steps
    result, _, _ = run_steps([s], tmp_path, windows=windows,
                             extra={"winops": ops, "launch": launch, "grab": grab})
    assert result.ok, result.message
    assert idle == [77] and grabs[:4] == [0, 50, 120, 120]
