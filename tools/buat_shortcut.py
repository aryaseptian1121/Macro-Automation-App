"""Buat shortcut MacroFlow di Desktop dan Start Menu.

Shortcut menjalankan ``pythonw.exe main.py`` dari virtual environment proyek,
jadi aplikasi terbuka dengan sekali klik tanpa jendela terminal.

Jalankan ulang skrip ini jika folder proyek dipindah:

    .venv\\Scripts\\python tools\\buat_shortcut.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "MacroFlow"


def special_folder(name: str) -> Path:
    import win32com.client

    shell = win32com.client.Dispatch("WScript.Shell")
    return Path(shell.SpecialFolders(name))


def create_shortcut(target_dir: Path) -> Path:
    import win32com.client

    pythonw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.is_file():
        raise SystemExit(f"Tidak menemukan {pythonw}. Buat virtual environment dulu (lihat README).")
    icon = ROOT / "assets" / "MacroFlow.ico"
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{NAME}.lnk"
    shell = win32com.client.Dispatch("WScript.Shell")
    link = shell.CreateShortcut(str(path))
    link.TargetPath = str(pythonw)
    link.Arguments = f'"{ROOT / "main.py"}"'
    link.WorkingDirectory = str(ROOT)
    link.IconLocation = f"{icon},0"
    link.Description = "MacroFlow - perekam dan pemutar macro"
    link.Save()
    return path


def main() -> int:
    if sys.platform != "win32":
        print("Shortcut hanya bisa dibuat di Windows.")
        return 1
    made = []
    for folder in ("Desktop", "Programs"):
        made.append(create_shortcut(special_folder(folder)))
    for path in made:
        print(f"Shortcut dibuat: {path}")
    print("Klik dua kali ikon MacroFlow di Desktop, atau cari 'MacroFlow' di Start Menu.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
