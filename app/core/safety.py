"""Stop darurat, jeda, dan hotkey global.

``RunToken`` dipakai bersama oleh player (dan nanti semua step tunggu).
Semua penantian memakai ``token.sleep`` yang dicek tiap 20 ms, sehingga F12
menghentikan macro jauh di bawah 0,5 detik.

``GlobalHotkeys`` mendengarkan F9/F10/F12 di seluruh Windows lewat hook
keyboard pynput. Callback F12 dijalankan langsung di thread hook (tidak lewat
thread UI), jadi tetap bekerja walau UI sedang sibuk.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from app.core.keys import key_from_pynput
from app.storage.logger import get_logger

log = get_logger("safety")

POLL_S = 0.02


class StopRequested(Exception):
    """Macro dihentikan oleh pengguna (tombol Stop atau F12)."""


class RunToken:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self.stop_reason = ""

    # ------------------------------------------------------------ kontrol
    def stop(self, reason: str = "Dihentikan pengguna") -> None:
        if not self._stop.is_set():
            self.stop_reason = reason
            self._stop.set()
        self._resume.set()  # bangunkan thread yang sedang dijeda

    def pause(self) -> None:
        if not self._stop.is_set():
            self._resume.clear()

    def resume(self) -> None:
        self._resume.set()

    def toggle_pause(self) -> bool:
        """Mengembalikan True jika sekarang dalam keadaan dijeda."""
        if self.is_paused:
            self.resume()
            return False
        self.pause()
        return True

    # -------------------------------------------------------------- status
    @property
    def is_stopped(self) -> bool:
        return self._stop.is_set()

    @property
    def is_paused(self) -> bool:
        return not self._resume.is_set() and not self._stop.is_set()

    def check(self) -> None:
        """Lempar StopRequested jika sudah dihentikan; tunggu jika sedang dijeda."""
        if self._stop.is_set():
            raise StopRequested(self.stop_reason)
        if not self._resume.is_set():
            while not self._resume.wait(POLL_S):
                pass
            if self._stop.is_set():
                raise StopRequested(self.stop_reason)

    def sleep(self, seconds: float) -> None:
        """Tunggu sekian detik; berhenti seketika jika Stop. Waktu jeda tidak dihitung."""
        remaining = max(0.0, float(seconds))
        self.check()
        while remaining > 0:
            step = min(POLL_S, remaining)
            start = time.monotonic()
            if self._stop.wait(step):
                raise StopRequested(self.stop_reason)
            remaining -= time.monotonic() - start
            if not self._resume.is_set():
                self.check()


class GlobalHotkeys:
    """Hotkey global: rekam (F9), jeda (F10), stop darurat (F12), tunggu loading (F8),
    tanda pengulangan (F7).

    ``on_stop`` dipanggil dari thread hook, jadi harus cepat dan thread-safe.
    ``on_record``/``on_pause`` juga dari thread hook; bungkus dengan signal Qt
    di sisi UI.
    """

    def __init__(self, record_key: str = "f9", pause_key: str = "f10", stop_key: str = "f12",
                 on_record: Callable[[], None] | None = None,
                 on_pause: Callable[[], None] | None = None,
                 on_stop: Callable[[], None] | None = None,
                 wait_key: str = "f8",
                 on_wait: Callable[[], None] | None = None,
                 loop_key: str = "f7",
                 on_loop: Callable[[], None] | None = None) -> None:
        self.keys = {"record": record_key.lower(), "pause": pause_key.lower(),
                     "stop": stop_key.lower(), "wait": wait_key.lower(),
                     "loop": loop_key.lower()}
        self.callbacks = {"record": on_record, "pause": on_pause, "stop": on_stop,
                          "wait": on_wait, "loop": on_loop}
        self._listener = None
        self._down: set[str] = set()
        self.error = ""

    @property
    def hotkey_names(self) -> set[str]:
        return set(self.keys.values())

    @property
    def running(self) -> bool:
        return self._listener is not None and self._listener.running

    def start(self) -> bool:
        try:
            from pynput import keyboard
        except Exception as exc:  # pragma: no cover - pynput wajib terpasang
            self.error = f"pynput tidak bisa dimuat: {exc}"
            log.error("Hotkey global tidak aktif: %s", self.error)
            return False
        self._listener = keyboard.Listener(on_press=self._on_press,
                                           on_release=self._on_release)
        self._listener.daemon = True
        self._listener.start()
        self._listener.wait()
        self.error = ""
        return True

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def _action_for(self, key) -> str:
        name, _ = key_from_pynput(key)
        for action, hk in self.keys.items():
            if name == hk:
                return action
        return ""

    def _on_press(self, key, injected: bool = False) -> None:
        if injected:
            return
        action = self._action_for(key)
        if not action or action in self._down:  # abaikan auto-repeat
            return
        self._down.add(action)
        callback = self.callbacks.get(action)
        if callback is not None:
            try:
                callback()
            except Exception:  # jangan sampai hook mati karena error callback
                log.exception("Error di callback hotkey %s", action)

    def _on_release(self, key, injected: bool = False) -> None:
        action = self._action_for(key)
        self._down.discard(action)
