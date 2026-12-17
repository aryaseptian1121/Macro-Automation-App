import pytest

from app.core.keys import (KeyNameError, combo_text, key_from_pynput, normalize, parse_combo,
                           pynput_key)


@pytest.mark.parametrize("raw, expected", [
    ("Enter", "enter"), ("RETURN", "enter"), ("Esc", "esc"), ("escape", "esc"),
    ("F5", "f5"), ("A", "a"), ("control", "ctrl"), ("cmd", "win"), ("Page Up", "page_up"),
    ("+", "+"), ("vk65", "vk65"), ("num_1", "num_1"),
])
def test_normalize(raw, expected):
    assert normalize(raw) == expected


def test_normalize_rejects_unknown():
    with pytest.raises(KeyNameError, match="tidak dikenal"):
        normalize("tombolajaib")


def test_parse_combo():
    assert parse_combo("Ctrl + Shift + S") == ["ctrl", "shift", "s"]
    assert parse_combo("ctrl++") == ["ctrl", "+"]
    assert parse_combo("win+r") == ["win", "r"]
    with pytest.raises(KeyNameError):
        parse_combo("   ")


def test_combo_text_orders_modifiers():
    assert combo_text(["s", "shift", "ctrl"]) == "ctrl+shift+s"
    assert combo_text(["r", "win"]) == "win+r"


def test_key_from_pynput():
    from pynput.keyboard import Key, KeyCode

    assert key_from_pynput(Key.ctrl_l) == ("ctrl", "")
    assert key_from_pynput(Key.cmd) == ("win", "")
    assert key_from_pynput(Key.space) == ("space", " ")
    assert key_from_pynput(Key.enter) == ("enter", "")
    # Saat Ctrl ditahan, pynput memberi karakter kontrol; nama tetap dari virtual-key.
    assert key_from_pynput(KeyCode(vk=0x53, char="\x13")) == ("s", "")
    assert key_from_pynput(KeyCode(vk=0x41, char="A")) == ("a", "A")
    assert key_from_pynput(KeyCode(vk=0x31, char="!")) == ("1", "!")
    assert key_from_pynput(KeyCode(vk=0x61, char="1")) == ("num_1", "1")
    assert key_from_pynput(None) == ("", "")


def test_pynput_key_roundtrip():
    from pynput.keyboard import Key, KeyCode

    assert pynput_key("win") == Key.cmd
    assert pynput_key("Enter") == Key.enter
    assert pynput_key("f12") == Key.f12
    assert pynput_key("a") == KeyCode.from_char("a")
    assert pynput_key("num_1") == KeyCode.from_vk(0x61)
