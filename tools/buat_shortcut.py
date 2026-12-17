"""Buat shortcut MacroFlow di Desktop dan Start Menu.

Jika hasil build ada (``dist\\MacroFlow\\MacroFlow.exe``), shortcut menjalankan
exe itu. Jika belum, shortcut menjalankan ``pythonw.exe main.py`` dari virtual
environment proyek. Keduanya terbuka dengan sekali klik tanpa jendela terminal.

Jalankan ulang skrip ini jika folder dipindah:

    .venv\\Scripts\\python tools\\buat_shortcut.py          (otomatis)
    .venv\\Scripts\\python tools\\buat_shortcut.py --source (paksa kode sumber)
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


EXE = ROOT / "dist" / NAME / f"{NAME}.exe"


def create_shortcut(target_dir: Path, use_exe: bool) -> Path:
    import win32com.client

    icon = ROOT / "assets" / "MacroFlow.ico"
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{NAME}.lnk"
    shell = win32com.client.Dispatch("WScript.Shell")
    link = shell.CreateShortcut(str(path))
    if use_exe:
        link.TargetPath = str(EXE)
        link.Arguments = ""
        link.WorkingDirectory = str(EXE.parent)
    else:
        pythonw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
        if not pythonw.is_file():
            raise SystemExit(f"Tidak menemukan {pythonw}. Buat virtual environment dulu "
                             "(lihat README) atau build exe dengan tools\\build_exe.py.")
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
    use_exe = EXE.is_file() and "--source" not in sys.argv
    made = []
    for folder in ("Desktop", "Programs"):
        made.append(create_shortcut(special_folder(folder), use_exe))
    for path in made:
        print(f"Shortcut dibuat: {path}")
    print("Menjalankan:", EXE if use_exe else "kode sumber (pythonw main.py)")
    print("Klik dua kali ikon MacroFlow di Desktop, atau cari 'MacroFlow' di Start Menu.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
