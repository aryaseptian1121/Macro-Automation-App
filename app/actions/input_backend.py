"""Pengirim input mouse/keyboard ke Windows.

``PynputBackend`` mengirim input sungguhan dan mencatat tombol yang sedang
ditahan, supaya ``release_all`` bisa melepas semuanya saat macro berhenti
(termasuk lewat F12). ``DryRunBackend`` hanya mencatat ke log.

Semua koordinat dalam piksel fisik layar (DPI awareness Per-Monitor V2).
"""
from __future__ import annotations

import time
from typing import Any

from app.core.keys import parse_combo, pynput_key
from app.core.safety import RunToken
from app.storage.logger import get_logger

log = get_logger("input")

BUTTON_NAMES = ("left", "right", "middle")
MODIFIER_NAMES = ("ctrl", "shift", "alt", "win")
# Kode virtual kiri/kanan tiap modifier (untuk mengecek apakah sedang tertahan).
_MODIFIER_VKS = {"ctrl": (0xA2, 0xA3), "shift": (0xA0, 0xA1), "alt": (0xA4, 0xA5),
                 "win": (0x5B, 0x5C)}


def type_settle_s(length: int) -> float:
    """Jeda setelah mengetik: 0,15 detik + 3 ms per huruf, maksimal 0,5 detik."""
    return min(0.5, 0.15 + 0.003 * max(0, length))


def modifier_is_down(name: str) -> bool:
    """True jika modifier (kiri atau kanan) sedang tertahan menurut Windows."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
    except (ImportError, AttributeError, OSError):
        return True   # bukan Windows: lepas saja demi aman
    return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in _MODIFIER_VKS.get(name, ()))
TYPE_CHUNK = 16  # cek Stop setiap sekian huruf
HOTKEY_HOLD_S = 0.05


class InputError(Exception):
    """Input tidak bisa dikirim."""


class PynputBackend:
    def __init__(self) -> None:
        from pynput import keyboard, mouse

        self._mouse = mouse.Controller()
        self._keyboard = keyboard.Controller()
        self._Button = mouse.Button
        self._held_keys: list[Any] = []
        self._held_buttons: list[Any] = []

    # ----------------------------------------------------------- mouse
    def _button(self, name: str) -> Any:
        if name not in BUTTON_NAMES:
            raise InputError(f"Tombol mouse '{name}' tidak dikenal.")
        return getattr(self._Button, name)

    def move(self, x: int, y: int) -> None:
        self._mouse.position = (int(x), int(y))
        actual = tuple(int(v) for v in self._mouse.position)
        if actual != (int(x), int(y)):
            raise InputError(
                f"Kursor tidak bisa dipindah ke ({x}, {y}); posisi sekarang {actual}. "
                "Mungkin layar terkunci atau ada jendela admin (UAC) yang aktif.")

    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        self.move(x, y)
        btn = self._button(button)
        for i in range(count):
            self._mouse.press(btn)
            self._held_buttons.append(btn)
            self._mouse.release(btn)
            self._held_buttons.remove(btn)
            if i + 1 < count:
                time.sleep(0.03)

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_s: float,
             token: RunToken) -> None:
        btn = self._button(button)
        self.move(x1, y1)
        self._mouse.press(btn)
        self._held_buttons.append(btn)
        try:
            steps = max(5, int(duration_s / 0.015))
            for i in range(1, steps + 1):
                token.check()
                self._mouse.position = (int(x1 + (x2 - x1) * i / steps),
                                        int(y1 + (y2 - y1) * i / steps))
                time.sleep(duration_s / steps)
        finally:
            self._mouse.release(btn)
            if btn in self._held_buttons:
                self._held_buttons.remove(btn)

    def scroll(self, x: int, y: int, dx: int, dy: int) -> None:
        self.move(x, y)
        self._mouse.scroll(int(dx), int(dy))

    # -------------------------------------------------------- keyboard
    def _press(self, key: Any) -> None:
        self._keyboard.press(key)
        self._held_keys.append(key)

    def _release(self, key: Any) -> None:
        self._keyboard.release(key)
        if key in self._held_keys:
            self._held_keys.remove(key)

    def type_text(self, text: str, interval_s: float, token: RunToken) -> None:
        if interval_s > 0:
            for ch in text:
                token.check()
                self._keyboard.type(ch)
                token.sleep(interval_s)
        else:
            for i in range(0, len(text), TYPE_CHUNK):
                token.check()
                self._keyboard.type(text[i:i + TYPE_CHUNK])
        # Aplikasi memproses ketikan secara bertahap. Tanpa jeda ini, shortcut
        # yang langsung menyusul (misalnya Ctrl+S) bisa diabaikan aplikasi
        # (terbukti di Notepad Windows 11).
        token.sleep(type_settle_s(len(text)))

    def paste_text(self, text: str, token: RunToken) -> None:
        import pyperclip

        try:
            old = pyperclip.paste()
        except pyperclip.PyperclipException:
            old = None
        pyperclip.copy(text)
        try:
            token.sleep(0.05)
            self.hotkey(["ctrl", "v"])
            token.sleep(0.2)  # beri waktu aplikasi membaca clipboard
        finally:
            if isinstance(old, str):
                try:
                    pyperclip.copy(old)
                except pyperclip.PyperclipException:
                    pass

    def press_key(self, name: str, count: int, token: RunToken) -> None:
        key = pynput_key(name)
        for i in range(count):
            token.check()
            self._press(key)
            self._release(key)
            if i + 1 < count:
                time.sleep(0.02)

    def hotkey(self, names: list[str], count: int = 1) -> None:
        """Tahan semua tombol kecuali yang terakhir, tekan tombol terakhir ``count`` kali.

        Contoh alt+tab ×3: Alt ditahan, Tab ditekan 3 kali, lalu Alt dilepas,
        sehingga Windows berpindah ke jendela ketiga seperti saat dilakukan manual.
        """
        keys = [pynput_key(n) for n in names]
        if not keys:
            return
        mods, last = keys[:-1], keys[-1]
        count = max(1, int(count))
        pressed: list[Any] = []
        try:
            # Jeda tahan ±50 ms seperti tangan manusia: aplikasi modern (WinUI)
            # membaca status Ctrl/Alt secara terpisah dan bisa melewatkan
            # kombinasi yang ditekan-lepas terlalu cepat.
            for key in mods:
                self._press(key)
                pressed.append(key)
                time.sleep(HOTKEY_HOLD_S)
            for i in range(count):
                self._press(last)
                time.sleep(HOTKEY_HOLD_S)
                self._release(last)
                if i + 1 < count:
                    time.sleep(0.12)  # beri waktu pengalih jendela/menu bereaksi
            if mods:
                time.sleep(0.15 if count > 1 else HOTKEY_HOLD_S)
        finally:
            for key in reversed(pressed):
                self._release(key)

    # ---------------------------------------------------------- lain
    def focus_window(self, hwnd: int) -> bool:
        from app.core.winapi import focus_window
        return focus_window(hwnd)

    def window_at(self, x: int, y: int) -> tuple[int, int, str] | None:
        """(hwnd, pid, judul) jendela tingkat atas yang terlihat di titik layar."""
        from app.core import winapi
        hwnd = winapi.window_from_point(x, y)
        if not hwnd:
            return None
        return hwnd, winapi.window_pid(hwnd), winapi.window_title(hwnd)

    def window_pid(self, hwnd: int) -> int:
        from app.core.winapi import window_pid
        return window_pid(hwnd)

    def release_all(self) -> None:
        """Lepas semua tombol keyboard/mouse yang mungkin masih tertahan."""
        for btn in list(self._held_buttons):
            try:
                self._mouse.release(btn)
            except Exception:
                pass
        self._held_buttons.clear()
        # Lepas hanya tombol yang memang tertahan. Key-up Alt/Win tanpa key-down
        # TIDAK boleh dikirim: Alt membuka mode menu di aplikasi (ketikan
        # berikutnya jadi perintah menu) dan Win bisa membuka Start menu.
        keys = list(self._held_keys)
        for name in MODIFIER_NAMES:
            if modifier_is_down(name):
                key = pynput_key(name)
                if key not in keys:
                    keys.append(key)
        for key in reversed(keys):
            try:
                self._keyboard.release(key)
            except Exception:
                pass
        self._held_keys.clear()


class DryRunBackend:
    """Tidak mengirim input apa pun, hanya mencatat apa yang akan dilakukan."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def _note(self, *call: Any) -> None:
        self.calls.append(call)

    def move(self, x, y):
        self._note("move", x, y)

    def click(self, x, y, button="left", count=1):
        self._note("click", x, y, button, count)

    def drag(self, x1, y1, x2, y2, button, duration_s, token):
        self._note("drag", x1, y1, x2, y2, button)

    def scroll(self, x, y, dx, dy):
        self._note("scroll", x, y, dx, dy)

    def type_text(self, text, interval_s, token):
        self._note("type", text)

    def paste_text(self, text, token):
        self._note("paste", text)

    def press_key(self, name, count, token):
        parse_combo(name)  # validasi nama tombol
        self._note("key", name, count)

    def hotkey(self, names, count=1):
        if count == 1:
            self._note("hotkey", tuple(names))
        else:
            self._note("hotkey", tuple(names), count)

    def focus_window(self, hwnd):
        self._note("focus", hwnd)
        return True

    def window_at(self, x, y):
        return None  # dry run tidak memeriksa jendela di titik target

    def window_pid(self, hwnd):
        return 0

    def release_all(self):
        self._note("release_all")
