"""Tes mandiri komponen penting: ``MacroFlow.exe --self-test``.

Berguna untuk memastikan hasil build (.exe) lengkap: OCR, UI Automation,
tangkap layar, pencocokan gambar, Excel, COM, input, dan mesin playback.
Hasil ditulis ke ``logs/selftest.txt``; exit code 0 jika semua lulus.
Tidak ada klik atau ketikan sungguhan yang dikirim.
"""
from __future__ import annotations

import tempfile
import time
import traceback
from pathlib import Path
from typing import Callable


def _ocr() -> str:
    import cv2
    import numpy as np

    from app.core.ocr import get_engine, joined_text
    img = np.full((90, 520, 3), 255, np.uint8)
    cv2.putText(img, "MacroFlow 2026", (12, 62), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 3)
    t = time.monotonic()
    text = joined_text(get_engine().read(img, (0, 0)))
    if "macroflow" not in text.casefold().replace(" ", ""):
        raise AssertionError(f"teks terbaca: {text!r}")
    return f"terbaca “{text}” ({time.monotonic() - t:.1f} detik termasuk memuat model)"


def _uia() -> str:
    from app.core import winapi
    from app.core.uia import UiaClient
    client = UiaClient()
    x, y = winapi.cursor_pos()
    info = client.element_at(x, y)
    return f"elemen di kursor: {info.get('control_type', '?')} “{info.get('name', '')[:30]}”"


def _screen_and_match() -> str:
    from app.core import image_match as im
    from app.core import screen
    left, top, w, h = screen.primary_rect()
    shot = screen.grab(left, top, w, h)
    gray = im.to_gray(shot)
    # Cari potongan berdetail dari screenshot itu sendiri.
    for y in range(h // 4, h - 80, 40):
        for x in range(w // 4, w - 80, 40):
            tpl = gray[y:y + 60, x:x + 60]
            if im.detail_level(tpl) >= im.MIN_DETAIL * 3:
                found = im.find_matches(gray, tpl, 0.95, max_results=5)
                if not any(abs(m.x - x) <= 2 and abs(m.y - y) <= 2 for m in found):
                    raise AssertionError("potongan layar tidak ditemukan kembali")
                return f"layar {w}x{h}, template ditemukan di ({x + 30}, {y + 30})"
    return f"layar {w}x{h} (tidak ada area berdetail untuk tes template)"


def _excel() -> str:
    import openpyxl

    from app.core.excel import OpenpyxlBook
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "uji.xlsx"
        wb = openpyxl.Workbook()
        wb.active.append(["No Resi", "Status"])
        wb.active.append(["JP0001", ""])
        wb.save(path)
        book = OpenpyxlBook(path, Path(tmp) / "backups")
        book.set("", 2, 2, "Berhasil")
        book.save()
        book.close()
        again = OpenpyxlBook(path, None)
        value = again.get_text("", 2, 2)
        again.close()
        if value != "Berhasil":
            raise AssertionError(f"nilai terbaca {value!r}")
    return "tulis/baca/backup .xlsx OK"


def _com() -> str:
    import pythoncom  # noqa: F401
    import win32com.client  # noqa: F401

    from app.core.excel import running_workbook
    running_workbook(Path(tempfile.gettempdir()) / "tidak_ada_macroflow.xlsx")
    import winreg
    try:
        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Excel.Application\CLSID")
        excel = "Microsoft Excel terpasang"
    except OSError:
        excel = "Microsoft Excel tidak terpasang (mode COM tidak tersedia)"
    return f"pywin32 OK; {excel}"


def _input_and_windows() -> str:
    from app.actions.input_backend import PynputBackend
    from app.core import winapi
    PynputBackend()
    wins = winapi.list_windows()
    return f"pynput OK; {len(wins)} jendela terlihat"


def _secrets() -> str:
    import win32cred  # noqa: F401
    return "Windows Credential Manager tersedia"


def _player() -> str:
    from app.actions.input_backend import DryRunBackend
    from app.core.player import Player, RunOptions
    from app.core.schema import Macro, new_step

    def step(t: str, **p: object):
        s = new_step(t)
        s.params.update(p)
        return s

    steps = [step("set_variable", name="n", value="0"),
             step("loop", count=3, index_variable="i"),
             step("set_variable", name="n", value="={{n}} + {{i}}"),
             step("end"),
             step("if_else", left="{{n}}", operator="==", right="6"),
             step("type_text", text="hasil {{n}}"),
             step("end")]
    with tempfile.TemporaryDirectory() as tmp:
        backend = DryRunBackend()
        player = Player(Macro(name="Tes", steps=steps), Path(tmp), Path(tmp),
                        RunOptions(countdown_s=0, dry_run=True), backend=backend)
        result = player.run()
        if player.report_thread is not None:
            player.report_thread.join(10)
        typed = [c[1] for c in backend.calls if c[0] == "type"]
        if not result.ok or typed != ["hasil 6"]:
            raise AssertionError(f"{result.status}: {result.message} {typed}")
    return "loop, kondisi, variabel, laporan OK"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("Playback (dry run)", _player),
    ("Tangkap layar + gambar", _screen_and_match),
    ("UI Automation", _uia),
    ("Input & jendela", _input_and_windows),
    ("Excel (openpyxl)", _excel),
    ("Excel (COM)", _com),
    ("Variabel rahasia", _secrets),
    ("OCR", _ocr),
]


def run_checks() -> list[tuple[str, bool, str]]:
    results = []
    for name, fn in CHECKS:
        try:
            results.append((name, True, fn()))
        except Exception as exc:
            detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            results.append((name, False, detail))
    return results


def run_cli(logs_dir: Path) -> int:
    from app import __version__
    from app.core import dpi
    lines = [f"MacroFlow {__version__} — tes mandiri {time.strftime('%d/%m/%Y %H:%M:%S')}",
             f"DPI awareness: {dpi.current_mode()}"]
    results = run_checks()
    for name, ok, detail in results:
        lines.append(f"[{'LULUS' if ok else 'GAGAL'}] {name}: {detail}")
    failed = sum(1 for _, ok, _ in results if not ok)
    lines.append("SEMUA LULUS" if not failed else f"{failed} tes GAGAL")
    text = "\n".join(lines)
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "selftest.txt").write_text(text + "\n", encoding="utf-8")
    try:
        print(text)
    except (OSError, ValueError, AttributeError):
        pass  # exe tanpa konsol
    return 0 if not failed else 1


__all__ = ["run_checks", "run_cli"]
