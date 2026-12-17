"""Nama tombol keyboard yang dipakai di file macro.

Nama selalu huruf kecil, contoh: ``enter``, ``tab``, ``f5``, ``a``, ``ctrl``,
``win``. Kombinasi ditulis dengan ``+``: ``ctrl+shift+s``.

Modul ini tidak bergantung pada pynput supaya bisa dites; konversi ke/dari
objek pynput ada di ``key_from_pynput`` dan ``pynput_key``.
"""
from __future__ import annotations

from typing import Any

MODIFIERS = ("ctrl", "alt", "shift", "win")

# Nama alternatif yang diterima saat mengetik di editor step.
ALIASES = {
    "control": "ctrl", "ctl": "ctrl",
    "menu": "alt", "option": "alt",
    "cmd": "win", "super": "win", "windows": "win", "meta": "win",
    "return": "enter", "escape": "esc", "del": "delete", "ins": "insert",
    "pgup": "page_up", "pageup": "page_up", "pgdn": "page_down", "pagedown": "page_down",
    "spasi": "space", "bksp": "backspace", "capslock": "caps_lock",
    "up_arrow": "up", "down_arrow": "down", "left_arrow": "left", "right_arrow": "right",
    "plus": "+",
}

# Nama Key pynput (setelah dinormalkan) yang boleh dipakai.
SPECIAL_KEYS = {
    "alt", "backspace", "caps_lock", "ctrl", "delete", "down", "end", "enter", "esc",
    "home", "insert", "left", "menu", "num_lock", "page_down", "page_up", "pause",
    "print_screen", "right", "scroll_lock", "shift", "space", "tab", "up", "win",
    "media_play_pause", "media_volume_mute", "media_volume_down", "media_volume_up",
    "media_previous", "media_next",
} | {f"f{i}" for i in range(1, 25)}

# Normalisasi nama pynput Key -> nama MacroFlow
_PYNPUT_RENAME = {
    "ctrl_l": "ctrl", "ctrl_r": "ctrl",
    "alt_l": "alt", "alt_r": "alt", "alt_gr": "alt",
    "shift_l": "shift", "shift_r": "shift",
    "cmd": "win", "cmd_l": "win", "cmd_r": "win",
}
# Nama MacroFlow -> nama atribut pynput Key
_TO_PYNPUT = {"win": "cmd", "menu": "menu"}

# Virtual-key code Windows untuk numpad dan beberapa tanda baca, supaya hotkey
# seperti ctrl+1 atau ctrl+. tetap punya nama yang benar walau Ctrl ditahan.
_VK_NAMES = {
    0x60: "num_0", 0x61: "num_1", 0x62: "num_2", 0x63: "num_3", 0x64: "num_4",
    0x65: "num_5", 0x66: "num_6", 0x67: "num_7", 0x68: "num_8", 0x69: "num_9",
    0x6A: "num_*", 0x6B: "num_+", 0x6D: "num_-", 0x6E: "num_.", 0x6F: "num_/",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`",
    0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}


class KeyNameError(ValueError):
    """Nama tombol tidak dikenal."""


def normalize(name: str) -> str:
    """Normalkan satu nama tombol. Melempar KeyNameError jika tidak dikenal."""
    raw = str(name).strip()
    if len(raw) == 1:
        return raw.lower() if raw.isalpha() else raw
    key = raw.lower().replace(" ", "_").replace("-", "_")
    key = ALIASES.get(key, key)
    if key in SPECIAL_KEYS or key in _VK_NAMES.values() or len(key) == 1:
        return key
    if key.startswith("vk") and key[2:].isdigit():
        return key
    raise KeyNameError(
        f"Nama tombol '{name}' tidak dikenal. Contoh yang benar: enter, tab, esc, f5, a, ctrl.")


def parse_combo(text: str) -> list[str]:
    """``"Ctrl + Shift + S"`` -> ``["ctrl", "shift", "s"]``."""
    raw = str(text).strip()
    if not raw:
        raise KeyNameError("Kombinasi tombol kosong.")
    # "ctrl++" berarti Ctrl dan tombol +
    parts: list[str] = []
    token = ""
    for ch in raw:
        if ch == "+" and token.strip():
            parts.append(token)
            token = ""
        else:
            token += ch
    if token:
        parts.append(token)
    names = [normalize(p) for p in parts if p.strip()]
    if not names:
        raise KeyNameError(f"Kombinasi tombol '{text}' tidak valid.")
    return names


def combo_text(names: list[str]) -> str:
    """Susun kombinasi dengan urutan modifier yang konsisten."""
    mods = [m for m in MODIFIERS if m in names]
    rest = [n for n in names if n not in MODIFIERS]
    return "+".join(mods + rest)


# ------------------------------------------------------------------ pynput
def key_from_pynput(key: Any) -> tuple[str, str]:
    """Ubah objek tombol pynput menjadi (nama, karakter).

    ``karakter`` berisi huruf yang benar-benar diketik (sudah memperhitungkan
    Shift dan layout keyboard), atau "" untuk tombol non-karakter.
    """
    from pynput.keyboard import Key, KeyCode

    if key is None:
        return "", ""
    if isinstance(key, Key):
        name = _PYNPUT_RENAME.get(key.name, key.name)
        return name, (" " if name == "space" else "")
    if isinstance(key, KeyCode):
        char = key.char or ""
        vk = key.vk
        if vk is not None and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A):
            name = chr(vk).lower()
        elif vk is not None and vk in _VK_NAMES:
            name = _VK_NAMES[vk]
        elif char and len(char) == 1 and char.isprintable():
            name = char.lower()
        elif vk is not None:
            name = f"vk{vk}"
        else:
            name = ""
        if char and not char.isprintable():
            char = ""  # karakter kontrol, misalnya saat Ctrl ditahan
        return name, char
    return "", ""


def pynput_key(name: str) -> Any:
    """Nama MacroFlow -> objek tombol pynput untuk Controller.press/release."""
    from pynput.keyboard import Key, KeyCode

    name = normalize(name)
    if name in SPECIAL_KEYS:
        return getattr(Key, _TO_PYNPUT.get(name, name))
    for vk, vk_name in _VK_NAMES.items():
        if vk_name == name and name.startswith("num_"):
            return KeyCode.from_vk(vk)
    if name.startswith("vk") and name[2:].isdigit():
        return KeyCode.from_vk(int(name[2:]))
    return KeyCode.from_char(name)
