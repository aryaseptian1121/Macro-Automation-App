"""Lokasi folder aplikasi dan pengaturan global MacroFlow."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APP_NAME = "MacroFlow"


def app_base_dir() -> Path:
    """Folder dasar aplikasi: folder .exe saat sudah di-build, atau root proyek."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class AppPaths:
    base: Path
    macros: Path
    assets: Path
    logs: Path
    backups: Path
    settings_file: Path

    @classmethod
    def for_base(cls, base: Path) -> "AppPaths":
        base = Path(base)
        paths = cls(
            base=base,
            macros=base / "macros",
            assets=base / "assets",
            logs=base / "logs",
            backups=base / "backups",
            settings_file=base / "settings.json",
        )
        for folder in (paths.macros, paths.assets, paths.logs, paths.backups):
            folder.mkdir(parents=True, exist_ok=True)
        return paths


def atomic_write_text(path: Path, text: str) -> None:
    """Tulis file secara atomik: tulis ke file sementara lalu ganti.

    File lama tidak pernah setengah tertulis meskipun aplikasi crash.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        # Di Windows, antivirus/indexer kadang mengunci file sebentar.
        for attempt in range(10):
            try:
                os.replace(tmp_name, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.1)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


DEFAULT_SETTINGS: dict[str, Any] = {
    "hotkey_record": "f9",
    "hotkey_pause": "f10",
    "hotkey_stop": "f12",
    "hotkey_wait": "f8",
    "hotkey_loop": "f7",
    "last_macro": "",
    "window_geometry": "",
    "window_state": "",
    "splitter_main": "",
    "splitter_top": "",
    "splitter_body": "",
    "splitter_editor": "",
    "background_image": "",      # "" = latar bawaan (assets/background.jpg)
    "log_level": "INFO",
}


class AppSettings:
    """Pengaturan global yang disimpan di settings.json."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._data: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load_error = ""

    def load(self) -> None:
        self._data = dict(DEFAULT_SETTINGS)
        self.load_error = ""
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("isi bukan objek JSON")
        except (OSError, ValueError) as exc:
            self.load_error = (
                f"settings.json tidak bisa dibaca ({exc}). Pengaturan bawaan dipakai.")
            return
        for key, value in raw.items():
            if key in DEFAULT_SETTINGS and type(value) is type(DEFAULT_SETTINGS[key]):
                self._data[key] = value

    def save(self) -> None:
        atomic_write_text(self.path, json.dumps(self._data, ensure_ascii=False, indent=2))

    def get(self, key: str) -> Any:
        return self._data.get(key, DEFAULT_SETTINGS.get(key))

    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULT_SETTINGS:
            raise KeyError(f"Pengaturan '{key}' tidak dikenal.")
        self._data[key] = value
