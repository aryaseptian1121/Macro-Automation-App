import threading
import time

import pytest

from app.core.safety import GlobalHotkeys, RunToken, StopRequested


def test_sleep_stops_quickly_from_other_thread():
    token = RunToken()
    threading.Timer(0.1, token.stop, args=("F12",)).start()
    start = time.monotonic()
    with pytest.raises(StopRequested, match="F12"):
        token.sleep(10)
    assert time.monotonic() - start < 0.3


def test_pause_blocks_then_resumes_and_stop_wakes_paused():
    token = RunToken()
    token.pause()
    assert token.is_paused
    threading.Timer(0.15, token.resume).start()
    start = time.monotonic()
    token.check()
    assert time.monotonic() - start >= 0.1

    token.pause()
    threading.Timer(0.1, token.stop).start()
    with pytest.raises(StopRequested):
        token.check()
    assert not token.is_paused


def test_sleep_does_not_count_paused_time():
    token = RunToken()
    token.pause()
    threading.Timer(0.2, token.resume).start()
    start = time.monotonic()
    token.sleep(0.1)
    assert time.monotonic() - start >= 0.25


def test_global_hotkeys_dispatch_ignores_repeat_and_injected():
    from pynput.keyboard import Key

    calls = []
    hk = GlobalHotkeys(on_record=lambda: calls.append("record"),
                       on_pause=lambda: calls.append("pause"),
                       on_stop=lambda: calls.append("stop"))
    hk._on_press(Key.f12)
    hk._on_press(Key.f12)           # auto-repeat saat ditahan
    hk._on_release(Key.f12)
    hk._on_press(Key.f12)
    hk._on_press(Key.f9, injected=True)   # dari playback sendiri
    hk._on_press(Key.f10)
    hk._on_press(Key.f5)
    assert calls == ["stop", "stop", "pause"]
    assert hk.hotkey_names == {"f7", "f8", "f9", "f10", "f12"}
    hk._on_press(Key.f8)
    assert calls[-1] == "pause"  # tanpa callback F8 tidak terjadi apa-apa


def test_hotkey_callback_error_does_not_propagate():
    from pynput.keyboard import Key

    def boom():
        raise RuntimeError("x")

    hk = GlobalHotkeys(on_stop=boom)
    hk._on_press(Key.f12)  # tidak boleh melempar
