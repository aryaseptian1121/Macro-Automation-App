"""Tes logika perekam (StepBuilder) tanpa hook mouse/keyboard sungguhan."""
from app.core.recorder import PASSWORD_LABEL, ClickContext, RecEvent, StepBuilder


def ctx(title="Untitled - Notepad", process="notepad.exe", left=100, top=50, image=""):
    return ClickContext(window_title=title, window_process=process, win_left=left,
                        win_top=top, has_window=True,
                        uia={"automation_id": "15", "name": "Text editor",
                             "control_type": "Document"},
                        image=image, image_offset=(32, 32))


class Feeder:
    def __init__(self, **kw):
        self.b = StepBuilder(double_click_ms=500, double_click_px=4, **kw)

    def click(self, t, x, y, button="left", c=None, up_dt=0.05, up_x=None, up_y=None):
        self.b.feed(RecEvent("down", t, x=x, y=y, button=button, ctx=c or ctx()))
        self.b.feed(RecEvent("up", t + up_dt, x=up_x if up_x is not None else x,
                             y=up_y if up_y is not None else y, button=button))

    def key(self, t, key, char="", password=False):
        self.b.feed(RecEvent("key_down", t, key=key, char=char, password=password))

    def key_up(self, t, key):
        self.b.feed(RecEvent("key_up", t, key=key))

    def type(self, t, text, dt=0.1, password=False):
        for i, ch in enumerate(text):
            self.key(t + i * dt, ch.lower() if ch.isalpha() else ch, ch, password)
        return t + len(text) * dt

    @property
    def steps(self):
        return self.b.finish()


def test_click_records_full_target_info():
    f = Feeder()
    f.click(1.0, 300, 200, c=ctx(image="assets/klik_1.png"))
    (s,) = f.steps
    assert s.type == "click"
    p = s.params
    assert p["button"] == "left"
    assert p["pos"] == {"x": 300, "y": 200}
    assert p["rel_pos"] == {"x": 200, "y": 150}
    assert p["window_title"] == "Untitled - Notepad" and p["window_process"] == "notepad.exe"
    assert (p["uia_automation_id"], p["uia_name"], p["uia_control_type"]) == \
        ("15", "Text editor", "Document")
    assert p["image"] == "assets/klik_1.png" and p["image_offset"] == {"x": 32, "y": 32}


def test_click_without_window_uses_absolute_only():
    f = Feeder()
    f.b.feed(RecEvent("down", 1.0, x=-500, y=20, button="left", ctx=None))
    f.b.feed(RecEvent("up", 1.05, x=-500, y=20, button="left"))
    (s,) = f.steps
    assert s.params["pos"] == {"x": -500, "y": 20}
    assert s.params["locator_order"] == ["absolute"]


def test_double_click_merges_two_clicks():
    f = Feeder()
    f.click(1.0, 300, 200)
    f.click(1.2, 302, 201)
    (s,) = f.steps
    assert s.type == "double_click"
    assert "button" not in s.params


def test_slow_or_far_clicks_stay_separate():
    f = Feeder()
    f.click(1.0, 300, 200)
    f.click(1.8, 300, 200)        # terlalu lambat
    f.click(1.9, 400, 200)        # terlalu jauh
    assert [s.type for s in f.steps] == ["click", "click", "click"]


def test_right_middle_and_drag():
    f = Feeder()
    f.click(1.0, 10, 10, button="right")
    f.click(2.0, 10, 10, button="middle")
    f.click(3.0, 200, 300, up_dt=0.4, up_x=260, up_y=330)
    steps = f.steps
    assert [s.type for s in steps] == ["right_click", "click", "drag"]
    assert steps[1].params["button"] == "middle"
    drag = steps[2].params
    assert drag["pos"] == {"x": 200, "y": 300} and drag["end_pos"] == {"x": 260, "y": 330}
    assert drag["end_rel_pos"] == {"x": 160, "y": 280}
    assert drag["duration_ms"] == 400 and drag["button"] == "left"


def test_typing_merges_and_backspace_edits():
    f = Feeder()
    t = f.type(1.0, "Halo")
    f.key(t, "backspace")
    t = f.type(t + 0.1, "o!")
    (s,) = f.steps
    assert s.type == "type_text" and s.params["text"] == "Halo!"


def test_long_pause_breaks_text_and_sets_delay():
    f = Feeder()
    t = f.type(1.0, "ab")               # selesai di t=1.1
    f.type(t + 3.0, "cd")               # jeda ±3 detik
    steps = f.steps
    assert [s.params["text"] for s in steps] == ["ab", "cd"]
    assert steps[0].delay_after_ms == 3100
    assert steps[-1].delay_after_ms == 0


def test_delay_between_click_and_typing():
    f = Feeder()
    f.click(1.0, 300, 200)              # up di 1.05
    f.type(2.55, "x")
    steps = f.steps
    assert steps[0].delay_after_ms == 1500


def test_hotkeys_and_special_keys():
    f = Feeder()
    f.key(1.0, "ctrl")
    f.key(1.1, "s")
    f.key_up(1.2, "ctrl")
    f.key(2.0, "shift")
    f.key(2.1, "tab")
    f.key_up(2.2, "shift")
    f.key(3.0, "shift")
    f.key(3.1, "a", "A")              # Shift + huruf = teks biasa
    f.key_up(3.2, "shift")
    f.key(4.0, "enter")
    f.key(4.3, "enter")
    steps = f.steps
    assert [(s.type, s.params.get("keys") or s.params.get("key") or s.params.get("text"))
            for s in steps] == [("hotkey", "ctrl+s"), ("hotkey", "shift+tab"),
                                ("type_text", "A"), ("press_key", "enter")]
    assert steps[-1].params["count"] == 2


def test_win_r_and_lone_alt():
    f = Feeder()
    f.key(1.0, "win")
    f.key(1.1, "r")
    f.key_up(1.2, "win")
    f.key(2.0, "alt")
    f.key_up(2.1, "alt")
    steps = f.steps
    assert [(s.type, s.params.get("keys") or s.params.get("key")) for s in steps] == \
        [("hotkey", "win+r"), ("press_key", "alt")]


def test_password_field_is_never_recorded():
    f = Feeder()
    secret = "Qz7xKw91"
    f.type(1.0, secret, password=True)
    f.key(3.0, "enter")
    steps = f.steps
    assert steps[0].type == "type_text"
    assert steps[0].params["text"] == ""
    assert steps[0].enabled is False and steps[0].label == PASSWORD_LABEL
    assert f.b.password_skipped == len(secret)
    dump = str([s.to_dict() for s in steps])
    assert not any(secret[i:i + 3] in dump for i in range(len(secret) - 2))
    assert steps[1].params["key"] == "enter"


def test_scroll_merges():
    f = Feeder()
    for i in range(3):
        f.b.feed(RecEvent("scroll", 1.0 + i * 0.1, x=500, y=400, dx=0, dy=-1, ctx=ctx()))
    f.b.feed(RecEvent("scroll", 5.0, x=500, y=400, dx=0, dy=2, ctx=ctx()))
    steps = f.steps
    assert [s.params["dy"] for s in steps] == [-3, 2]


def test_resume_excludes_paused_time():
    f = Feeder()
    f.click(1.0, 300, 200)                         # selesai 1.05
    f.b.feed(RecEvent("resume", 60.0))             # dijeda ±1 menit
    f.click(60.5, 300, 200)
    steps = f.steps
    assert steps[0].delay_after_ms == 500


def test_mouse_moves_only_when_enabled():
    f = Feeder()
    f.b.feed(RecEvent("move", 1.0, x=10, y=10))
    assert f.steps == []
    g = Feeder(record_moves=True)
    for i in range(5):
        g.b.feed(RecEvent("move", 1.0 + i * 0.1, x=10 + i * 30, y=10))
    g.b.feed(RecEvent("move", 1.45, x=13 + 4 * 30, y=10))  # terlalu dekat & cepat
    steps = g.steps
    assert len(steps) == 5 and all(s.type == "move" for s in steps)
    assert steps[0].params["locator_order"] == ["absolute"]


def test_finish_trims_trailing_taskbar_clicks():
    f = Feeder()
    f.click(1.0, 300, 200)
    tray = ctx(title="", process="explorer.exe")
    tray.window_class = "Shell_TrayWnd"
    f.click(2.0, 900, 1060, c=tray)
    steps = f.b.finish()
    assert len(steps) == 2 and steps[1].params["window_class"] == "Shell_TrayWnd"
    assert len(f.b.finish(trim_taskbar_clicks=True)) == 1


def test_click_records_uia_element_offset_and_display_scale():
    f = Feeder()
    c = ctx(image="assets/klik_2.png")
    c.uia["rect"] = (250, 180, 450, 230)
    c.scale = 1.25
    f.click(1.0, 300, 200, c=c)
    (s,) = f.steps
    assert s.params["uia_offset"] == {"x": 50, "y": 20}
    assert s.params["uia_size"] == {"x": 200, "y": 50}
    assert s.params["image_scale"] == 1.25


def test_click_outside_uia_rect_keeps_offset_unknown():
    f = Feeder()
    c = ctx()
    c.uia["rect"] = (0, 0, 10, 10)
    f.click(1.0, 300, 200, c=c)
    (s,) = f.steps
    assert s.params["uia_size"] == {"x": 0, "y": 0}
    assert s.params["image_scale"] == 0.0


def test_alt_tab_held_counts_presses_in_one_step():
    f = Feeder()
    f.key(1.0, "alt")
    f.key(1.1, "tab")
    f.key(1.3, "tab")
    f.key(1.5, "tab")
    f.key_up(1.7, "alt")
    f.key(2.0, "alt")
    f.key(2.1, "tab")
    f.key_up(2.2, "alt")
    f.key(3.0, "ctrl")
    f.key(3.1, "c")
    f.key(3.2, "c")
    f.key_up(3.3, "ctrl")
    steps = f.steps
    assert [(s.type, s.params.get("keys"), s.params.get("count")) for s in steps] == [
        ("hotkey", "alt+tab", 3), ("hotkey", "alt+tab", 1), ("hotkey", "ctrl+c", 2)]
