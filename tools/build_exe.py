"""Build MacroFlow menjadi aplikasi Windows (.exe) dengan PyInstaller.

Hasil: ``dist\\MacroFlow\\MacroFlow.exe`` (mode onedir: exe + folder ``_internal``).
Model OCR (RapidOCR), onnxruntime, PySide6, OpenCV, dan pywin32 ikut dibundel,
jadi komputer tujuan tidak perlu Python.

Data pengguna (``macros``, ``logs``, ``backups``, ``settings.json``) disimpan di
samping exe dan TIDAK dihapus saat build ulang. Pada build pertama, macro dan
pengaturan dari folder proyek disalin ke sana.

Cara pakai:

    .venv\\Scripts\\python tools\\build_exe.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "MacroFlow"
WORK = ROOT / "build" / "pyinstaller"
STAGE = WORK / "dist"
DIST = ROOT / "dist" / NAME
USER_DATA = ("macros", "logs", "backups", "settings.json")
PROGRAM_ITEMS = (f"{NAME}.exe", "_internal", "assets", "docs")

HIDDEN_IMPORTS = (
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "win32timezone",
)
EXCLUDES = ("tkinter", "torch", "paddle", "tensorflow", "matplotlib", "IPython", "pytest")


def pyinstaller_args() -> list[str]:
    args = [
        sys.executable, "-m", "PyInstaller", str(ROOT / "main.py"),
        "--name", NAME,
        "--onedir",
        "--windowed",
        "--noconfirm",
        "--clean",
        "--icon", str(ROOT / "assets" / "MacroFlow.ico"),
        "--distpath", str(STAGE),
        "--workpath", str(WORK / "work"),
        "--specpath", str(WORK),
        # RapidOCR memuat mesin inferensi secara dinamis dan membaca model/config
        # dari folder paketnya sendiri.
        "--collect-all", "rapidocr",
        # Wrapper COM UI Automation yang sudah dibuat comtypes.
        "--collect-submodules", "comtypes.gen",
    ]
    for name in HIDDEN_IMPORTS:
        args += ["--hidden-import", name]
    for name in EXCLUDES:
        args += ["--exclude-module", name]
    return args


def ensure_comtypes_wrappers() -> None:
    """Buat wrapper UIAutomationClient supaya ikut dibundel."""
    import comtypes.client
    comtypes.client.GetModule("UIAutomationCore.dll")


def install_program(stage_dir: Path) -> None:
    """Ganti file program di dist\\MacroFlow tanpa menyentuh data pengguna."""
    DIST.mkdir(parents=True, exist_ok=True)
    for item in PROGRAM_ITEMS:
        target = DIST / item
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    shutil.copy2(stage_dir / f"{NAME}.exe", DIST / f"{NAME}.exe")
    shutil.copytree(stage_dir / "_internal", DIST / "_internal")
    shutil.copytree(ROOT / "assets", DIST / "assets")
    # Panduan pengguna (menu Bantuan > Panduan pengguna).
    (DIST / "docs").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "docs" / "PANDUAN.md", DIST / "docs" / "PANDUAN.md")


def copy_user_data_first_time() -> list[str]:
    copied = []
    for item in ("macros", "settings.json"):
        src, dst = ROOT / item, DIST / item
        if src.exists() and not dst.exists():
            if src.is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
            copied.append(item)
    return copied


def folder_size_mb(path: Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1024 / 1024


def main() -> int:
    if sys.platform != "win32":
        print("Build hanya untuk Windows.")
        return 1
    start = time.monotonic()
    print("1/3 Menyiapkan wrapper UI Automation…")
    ensure_comtypes_wrappers()
    print("2/3 Menjalankan PyInstaller (beberapa menit)…")
    if STAGE.exists():
        shutil.rmtree(STAGE)
    proc = subprocess.run(pyinstaller_args(), cwd=ROOT)
    if proc.returncode != 0:
        print("Build GAGAL. Lihat pesan PyInstaller di atas.")
        return proc.returncode
    print("3/3 Memasang hasil build ke dist\\MacroFlow…")
    install_program(STAGE / NAME)
    copied = copy_user_data_first_time()
    shutil.rmtree(STAGE, ignore_errors=True)
    print()
    print(f"Selesai dalam {time.monotonic() - start:.0f} detik.")
    print(f"Aplikasi: {DIST / (NAME + '.exe')}  ({folder_size_mb(DIST):.0f} MB)")
    if copied:
        print(f"Disalin dari folder proyek (build pertama): {', '.join(copied)}")
    print("Data macro/log/backup disimpan di folder yang sama dengan exe.")
    print("Buat shortcut Desktop: .venv\\Scripts\\python tools\\buat_shortcut.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
