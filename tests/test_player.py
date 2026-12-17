"""Tes mesin playback dengan backend palsu (tanpa input sungguhan)."""
import threading
import time
from dataclasses import dataclass

import pytest

from app.actions.input_backend import DryRunBackend
from app.core.locator import Locator
from app.core.player import Player, PlayerCallbacks, RunOptions
from app.core.safety import RunToken
from app.core.schema import Macro, new_step


@dataclass(frozen=True)
class W:
    hwnd: int
    title: str
    process: str
    pid: int = 100
    left: int = 0
    top: int = 0
    right: int = 1000
    bottom: int = 800

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top


NOTEPAD = W(42, "Untitled - Notepad", "notepad.exe", left=200, top=100, right=1200, bottom=900)


class FakeBackend(DryRunBackend):
    def __init__(self, fail_focus=False):
        super().__init__()
        self.fail_focus = fail_focus

    def focus_window(self, hwnd):
        self._note("focus", hwnd)
        return not self.fail_focus


def step(type_name, **params):
    s = new_step(type_name)
    s.params.update(params)
    return s


def click(**over):
    p = dict(rel_pos={"x": 10, "y": 20}, pos={"x": 0, "y": 0},
             window_title="Untitled - Notepad", window_process="notepad.exe")
    p.update(over)
    return step("click", **p)


def run(steps, windows=(NOTEPAD,), options=None, token=None, backend=None, variables=None,
        tmp_path=None):
    macro = Macro(name="Uji", steps=steps, variables=variables or {})
    token = token or RunToken()
    backend = backend or FakeBackend()
    states = []
    shots = []

    def fake_shot(_dir, index):
        shots.append(index)
        return f"shot{index}.png"

    player = Player(macro, tmp_path or ".", tmp_path or ".", options or RunOptions(countdown_s=0),
                    token=token, backend=backend,
                    locator=Locator(token, macro.target_window, lambda: list(windows), own_pid=1),
                    callbacks=PlayerCallbacks(step_state=lambda i, s: states.append((i, s))),
                    screenshot=fake_shot)
    result = player.run()
    return result, backend, states, shots


def test_click_type_hotkey_sequence(tmp_path):
    steps = [click(), step("type_text", text="AWB 0012345678901234567"),
             step("hotkey", keys="ctrl+s"), step("press_key", key="Enter", count=2)]
    result, backend, states, _ = run(steps, tmp_path=tmp_path)
    assert result.ok and result.executed == 4
    assert backend.calls == [
        ("focus", 42), ("click", 210, 120, "left", 1),
        ("type", "AWB 0012345678901234567"),
        ("hotkey", ("ctrl", "s")), ("key", "enter", 2), ("release_all",)]
    assert [s for _, s in states] == ["mulai", "berhasil"] * 4


def test_double_right_middle_drag_scroll(tmp_path):
    steps = [step("double_click", **click().params), step("right_click", **click().params),
             click(button="middle"),
             step("drag", **click().params, end_rel_pos={"x": 110, "y": 220},
                  end_pos={"x": 0, "y": 0}),
             step("scroll", **click().params, dy=-3)]
    result, backend, _, _ = run(steps, tmp_path=tmp_path)
    assert result.ok
    sent = [c for c in backend.calls if c[0] != "focus"]
    assert sent[:5] == [("click", 210, 120, "left", 2), ("click", 210, 120, "right", 1),
                        ("click", 210, 120, "middle", 1),
                        ("drag", 210, 120, 310, 320, "left"), ("scroll", 210, 120, 0, -3)]


def test_target_not_found_never_clicks(tmp_path):
    s = click()
    s.timeout_s = 0.3
    result, backend, states, shots = run([s, step("type_text", text="x")], windows=(),
                                         tmp_path=tmp_path)
    assert result.status == "gagal" and result.failed_index == 0
    assert "tidak ditemukan" in result.message and "Tidak ada klik" in result.message
    assert not any(c[0] == "click" for c in backend.calls)
    assert not any(c[0] == "type" for c in backend.calls)  # macro berhenti
    assert shots == [0] and result.screenshot == "shot0.png"
    assert (0, "gagal") in states


def test_focus_failure_does_not_click(tmp_path):
    result, backend, _, _ = run([click()], backend=FakeBackend(fail_focus=True),
                                tmp_path=tmp_path)
    assert result.status == "gagal" and "tidak bisa dibawa ke depan" in result.message
    assert not any(c[0] == "click" for c in backend.calls)


class PointBackend(FakeBackend):
    """Backend palsu yang tahu jendela apa yang terlihat di titik target."""

    def __init__(self, at_point, fail_focus=False, pids=None):
        super().__init__(fail_focus)
        self.at_point = at_point
        self.pids = pids or {}

    def window_at(self, x, y):
        return self.at_point

    def window_pid(self, hwnd):
        return self.pids.get(hwnd, 0)


TASKBAR = W(77, "", "explorer.exe", left=0, top=1032, right=1920, bottom=1080)
DESKTOP = W(78, "Program Manager", "explorer.exe", left=0, top=0, right=1920, bottom=1080)
FOLDER = W(79, "Downloads", "explorer.exe", left=50, top=50, right=900, bottom=700)


def test_taskbar_click_without_focus(tmp_path):
    s = step("click", pos={"x": 960, "y": 1056}, rel_pos={"x": 960, "y": 24},
             window_title="", window_process="explorer.exe", window_class="")
    backend = PointBackend((77, 500, ""), fail_focus=True, pids={77: 500})
    result, backend, _, _ = run([s], windows=(FOLDER, TASKBAR, DESKTOP), backend=backend,
                                tmp_path=tmp_path)
    assert result.ok, result.message
    assert ("click", 960, 1056, "left", 1) in backend.calls


def test_covered_target_point_is_not_clicked(tmp_path):
    backend = PointBackend((555, 900, "Jendela Lain"), pids={42: 100})
    result, backend, _, _ = run([click()], backend=backend, tmp_path=tmp_path)
    assert result.status == "gagal" and "tertutup jendela lain" in result.message
    assert not any(c[0] == "click" for c in backend.calls)


def test_popup_of_same_process_is_accepted(tmp_path):
    backend = PointBackend((555, 100, "menu"), pids={42: 100})
    result, backend, _, _ = run([click()], backend=backend, tmp_path=tmp_path)
    assert result.ok


def test_on_error_skip_continues(tmp_path):
    bad = click()
    bad.timeout_s = 0
    bad.on_error = "skip"
    result, backend, _, shots = run([bad, step("type_text", text="lanjut")], windows=(),
                                    tmp_path=tmp_path)
    assert result.ok and result.failed_steps == [0] and shots == [0]
    assert ("type", "lanjut") in backend.calls
    assert "1 step gagal" in result.message


def test_retry_attempts(tmp_path, monkeypatch):
    bad = click()
    bad.timeout_s = 0
    bad.on_error = "retry"
    bad.retry = 2
    import app.core.locator as locmod
    calls = []
    orig = locmod.Locator.find_window

    def counting(self, *args, **kwargs):
        calls.append(1)
        return orig(self, *args, **kwargs)

    monkeypatch.setattr(locmod.Locator, "find_window", counting)
    result, _, _, _ = run([bad], windows=(), tmp_path=tmp_path)
    assert result.status == "gagal"
    assert len(calls) == 3  # 1 + 2 ulangan


def test_on_error_runs_named_block(tmp_path):
    bad = click()
    bad.timeout_s = 0
    bad.on_error = "jalankan_blok"
    bad.on_error_block = "tangani"
    blk = step("block", name="tangani")
    steps = [bad, step("type_text", text="tidak dijalankan"), blk,
             step("hotkey", keys="esc"), step("end")]
    result, backend, _, _ = run(steps, windows=(), tmp_path=tmp_path)
    assert result.status == "gagal" and "tangani" in result.message
    assert ("hotkey", ("esc",)) in backend.calls
    assert ("type", "tidak dijalankan") not in backend.calls


def test_block_is_skipped_in_normal_run(tmp_path):
    steps = [step("block", name="x"), step("type_text", text="di blok"), step("end"),
             step("type_text", text="setelah")]
    result, backend, _, _ = run(steps, tmp_path=tmp_path)
    assert result.ok
    assert [c for c in backend.calls if c[0] == "type"] == [("type", "setelah")]


def test_disabled_steps_skipped_and_start_index_single_step(tmp_path):
    a, b, c = (step("type_text", text=t) for t in "abc")
    b.enabled = False
    result, backend, states, _ = run([a, b, c], tmp_path=tmp_path)
    assert [x for x in backend.calls if x[0] == "type"] == [("type", "a"), ("type", "c")]
    assert (1, "dilewati") in states

    result, backend, _, _ = run([a, b, c], options=RunOptions(start_index=2, countdown_s=0),
                                tmp_path=tmp_path)
    assert [x for x in backend.calls if x[0] == "type"] == [("type", "c")]

    a2 = step("type_text", text="hanya ini")
    result, backend, _, _ = run([a2, c], options=RunOptions(start_index=0, single_step=True,
                                                            countdown_s=0), tmp_path=tmp_path)
    assert [x for x in backend.calls if x[0] == "type"] == [("type", "hanya ini")]


def test_planned_phase_message():
    from app.actions import base
    base.PLANNED_PHASE["contoh_nanti"] = "Fase 9"
    try:
        with pytest.raises(base.StepError, match="Fase 9"):
            base.get_executor("contoh_nanti")
        with pytest.raises(base.StepError, match="tidak dikenal"):
            base.get_executor("tidak_ada")
    finally:
        base.PLANNED_PHASE.pop("contoh_nanti")


def test_structure_problem_blocks_run(tmp_path):
    result, backend, _, _ = run([step("loop"), step("type_text", text="x")], tmp_path=tmp_path)
    assert result.status == "gagal" and "belum ditutup" in result.message
    assert not any(c[0] == "type" for c in backend.calls)


def test_stop_during_wait_is_fast_and_releases_keys(tmp_path):
    token = RunToken()
    threading.Timer(0.2, token.stop, args=("Stop darurat (F12)",)).start()
    start = time.monotonic()
    result, backend, _, _ = run([step("wait_seconds", seconds=30),
                                 step("type_text", text="x")], token=token, tmp_path=tmp_path)
    assert time.monotonic() - start < 0.5
    assert result.status == "dihentikan" and "F12" in result.message
    assert backend.calls[-1] == ("release_all",)


def test_countdown_and_speed_affect_only_delay(tmp_path):
    counts = []
    s1 = step("type_text", text="a")
    s1.delay_after_ms = 400
    s1.timeout_s = 10
    macro = Macro(name="x", steps=[s1, step("type_text", text="b")])
    token = RunToken()
    player = Player(macro, tmp_path, tmp_path, RunOptions(countdown_s=1, speed=2.0),
                    token=token, backend=FakeBackend(),
                    callbacks=PlayerCallbacks(countdown=counts.append),
                    locator=Locator(token, {}, lambda: [], own_pid=1))
    start = time.monotonic()
    assert player.run().ok
    elapsed = time.monotonic() - start
    assert counts == [1, 0]
    assert 1.15 <= elapsed < 1.6  # 1 detik hitung mundur + 0,2 detik jeda (400 ms / 2x)


def test_variables_rendered_and_secret_not_logged(tmp_path, monkeypatch, caplog):
    import app.core.variables as variables
    monkeypatch.setattr(variables, "get_secret", lambda mid, name: "S3cret!")
    steps = [step("type_text", text="Halo {{kota}}"), step("type_text", text="{{pw}}")]
    with caplog.at_level("INFO", logger="macroflow"):
        result, backend, _, _ = run(steps, tmp_path=tmp_path, variables={
            "kota": {"value": "Jakarta", "secret": False},
            "pw": {"value": "", "secret": True}})
    assert result.ok
    assert ("type", "Halo Jakarta") in backend.calls and ("type", "S3cret!") in backend.calls
    assert "S3cret!" not in caplog.text


def test_unknown_variable_is_clear_error(tmp_path):
    result, _, _, _ = run([step("type_text", text="{{tidak_ada}}")], tmp_path=tmp_path)
    assert result.status == "gagal" and "tidak_ada" in result.message


def test_bad_key_name_is_clear_error(tmp_path):
    result, _, _, _ = run([step("press_key", key="tombolajaib")], tmp_path=tmp_path)
    assert result.status == "gagal" and "tidak dikenal" in result.message


@pytest.mark.parametrize("speed", [0.1, 9])
def test_speed_clamped(tmp_path, speed):
    macro = Macro(name="x", steps=[step("type_text", text="a")])
    p = Player(macro, tmp_path, tmp_path, RunOptions(countdown_s=0, speed=speed),
               backend=FakeBackend(), locator=Locator(RunToken(), {}, lambda: [], own_pid=1))
    assert 0.5 <= p.ctx.speed <= 3.0


def test_hotkey_with_repeat_count(tmp_path):
    r, backend, _, _ = run([step("hotkey", keys="alt+tab", count=3)], tmp_path=tmp_path)
    assert r.ok and ("hotkey", ("alt", "tab"), 3) in backend.calls
