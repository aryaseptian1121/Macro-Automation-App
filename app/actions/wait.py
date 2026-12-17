"""Step tunggu: detik, jendela, warna piksel, layar diam, dan file.

Semua step tunggu memakai polling dengan batas waktu dan bisa dihentikan F12
(lewat ``RunToken.sleep``). Batas waktu 0 = tanpa batas. Pada dry run kondisi
hanya diperiksa sekali lalu dicatat ke log, tanpa menunggu dan tanpa gagal.

Fungsi akses layar/OCR/jendela bisa diganti untuk tes lewat ``ctx.extra``:
``grab(left, top, w, h)``, ``ocr(image, origin)``, ``pixel(x, y)``,
``foreground()``.
"""
from __future__ import annotations

import glob
import os
import re
import time
from pathlib import Path
from typing import Any, Callable

from app.actions.base import RunContext, StepError, action
from app.core.schema import Step

MAX_POLL_S = 60.0


# ------------------------------------------------------------- layanan
def grab_fn(ctx: RunContext) -> Callable[[int, int, int, int], Any]:
    fn = ctx.extra.get("grab")
    if fn is None:
        from app.core.screen import grab as fn
    return fn


def area_fn(ctx: RunContext) -> Callable[[Any], tuple[int, int, int, int]]:
    fn = ctx.extra.get("area_rect")
    if fn is None:
        from app.core.screen import area_rect as fn
    return fn


def ocr_fn(ctx: RunContext) -> Callable[[Any, tuple[int, int]], list]:
    fn = ctx.extra.get("ocr")
    if fn is None:
        from app.core.ocr import get_engine
        fn = get_engine().read
    return fn


def pixel_fn(ctx: RunContext) -> Callable[[int, int], tuple[int, int, int]]:
    fn = ctx.extra.get("pixel")
    if fn is None:
        from app.core.screen import pixel as fn
    return fn


def foreground_fn(ctx: RunContext) -> Callable[[], int]:
    fn = ctx.extra.get("foreground")
    if fn is None:
        from app.core.winapi import foreground_window as fn
    return fn


def grab_area(ctx: RunContext, area: Any) -> tuple[Any, tuple[int, int]]:
    left, top, w, h = area_fn(ctx)(area)
    if w <= 0 or h <= 0:
        raise StepError("Area tidak valid (lebar/tinggi harus lebih dari 0).")
    try:
        return grab_fn(ctx)(left, top, w, h), (left, top)
    except Exception as exc:
        raise StepError(f"Layar tidak bisa diambil: {exc}") from exc


# -------------------------------------------------------------- polling
def poll_interval(step: Step) -> float:
    return min(MAX_POLL_S, max(0.05, int(step.params.get("poll_ms", 300)) / 1000.0))


def poll_until(ctx: RunContext, step: Step, check: Callable[[], tuple[bool, str]],
               what: str) -> str:
    """Ulangi ``check`` sampai True atau batas waktu habis.

    ``check`` mengembalikan (terpenuhi, keterangan keadaan terakhir). Melempar
    StepError saat batas waktu habis. Batas waktu 0 = tanpa batas. Dry run:
    diperiksa sekali saja dan tidak pernah gagal.
    """
    if ctx.dry_run:
        ok, detail = check()
        ctx.log.info("(dry run) %s: %s sekarang%s. Tidak ditunggu.", what,
                     "sudah terpenuhi" if ok else "belum terpenuhi",
                     f" ({detail})" if detail else "")
        return detail
    timeout = max(0.0, float(step.timeout_s))
    deadline = time.monotonic() + timeout if timeout > 0 else None
    interval = poll_interval(step)
    ctx.log.info("Menunggu: %s (batas %s).", what,
                 f"{timeout:g} detik" if deadline else "tanpa batas")
    while True:
        ctx.token.check()
        ok, detail = check()
        if ok:
            return detail
        if deadline is not None and time.monotonic() >= deadline:
            extra = f" Keadaan terakhir: {detail}." if detail else ""
            raise StepError(f"Batas waktu {timeout:g} detik habis menunggu {what}.{extra}")
        ctx.token.sleep(interval)


# ------------------------------------------------------------ wait_seconds
@action("wait_seconds")
def run_wait_seconds(ctx: RunContext, step: Step) -> None:
    seconds = max(0.0, float(step.params.get("seconds", 0)))
    ctx.log.info("Tunggu %g detik", seconds)
    if not ctx.dry_run:
        # Tunggu eksplisit tidak dipengaruhi kecepatan: biasanya menunggu aplikasi.
        ctx.token.sleep(seconds)


# ---------------------------------------------------------- warna piksel
def parse_color(text: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"#?([0-9A-Fa-f]{6})", str(text).strip())
    if not m:
        raise StepError(f"Warna '{text}' tidak valid. Pakai format #RRGGBB.")
    v = m.group(1)
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def color_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


@action("wait_pixel_color")
def run_wait_pixel_color(ctx: RunContext, step: Step) -> None:
    p = step.params
    pos = p.get("pos") or {}
    x, y = int(pos.get("x", 0)), int(pos.get("y", 0))
    want = parse_color(str(p.get("color", "#FFFFFF")))
    tol = max(0, min(255, int(p.get("tolerance", 10))))
    read = pixel_fn(ctx)

    def check() -> tuple[bool, str]:
        try:
            got = read(x, y)
        except Exception as exc:
            raise StepError(f"Warna piksel ({x}, {y}) tidak bisa dibaca: {exc}") from exc
        ok = all(abs(a - b) <= tol for a, b in zip(got, want))
        return ok, f"warna sekarang {color_hex(got)}"

    poll_until(ctx, step, check, f"piksel ({x}, {y}) berwarna {color_hex(want)} "
                                 f"(toleransi {tol})")


# -------------------------------------------------------------- jendela
def title_matches(title: str, pattern: str, mode: str) -> bool:
    if not pattern:
        return True
    if mode == "persis":
        return title.strip().casefold() == pattern.strip().casefold()
    if mode == "regex":
        try:
            return re.search(pattern, title, re.IGNORECASE) is not None
        except re.error as exc:
            raise StepError(f"Pola regex judul jendela tidak valid: {exc}") from exc
    return pattern.strip().casefold() in title.casefold()


def matching_windows(ctx: RunContext, params: dict[str, Any]) -> list[Any]:
    pattern = ctx.render(str(params.get("window_title", "")))
    process = str(params.get("window_process", "")).strip().casefold()
    mode = str(params.get("title_match", "mengandung"))
    own = ctx.locator.own_pid if ctx.locator.own_pid is not None else os.getpid()
    result = []
    for w in ctx.locator.list_windows():
        if w.pid == own:
            continue
        if process and w.process.casefold() != process:
            continue
        if not w.title and pattern:
            continue
        if title_matches(w.title, pattern, mode):
            result.append(w)
    return result


def window_label(params: dict[str, Any]) -> str:
    title = str(params.get("window_title", ""))
    proc = str(params.get("window_process", ""))
    label = f"'{title}'" if title else "jendela"
    return f"{label} ({proc})" if proc else label


@action("wait_window")
def run_wait_window(ctx: RunContext, step: Step) -> None:
    p = step.params
    if not str(p.get("window_title", "")).strip() and not str(p.get("window_process", "")).strip():
        raise StepError("Isi judul atau proses jendela yang ditunggu.")
    cond = str(p.get("condition", "muncul"))
    label = window_label(p)
    foreground = foreground_fn(ctx)

    def check() -> tuple[bool, str]:
        wins = matching_windows(ctx, p)
        if cond == "hilang":
            return not wins, f"masih ada {len(wins)} jendela cocok" if wins else ""
        if cond == "aktif":
            fg = foreground()
            ok = any(w.hwnd == fg for w in wins)
            return ok, "" if ok else ("jendela ada tapi tidak aktif" if wins
                                      else "jendela belum ada")
        return bool(wins), "" if wins else "belum ada jendela cocok"

    word = {"hilang": "tertutup", "aktif": "aktif"}.get(cond, "muncul")
    poll_until(ctx, step, check, f"jendela {label} {word}")


# ------------------------------------------------------------ layar diam
def changed_percent(a: Any, b: Any, pixel_threshold: int = 16) -> float:
    import cv2
    import numpy as np
    if a.shape != b.shape:
        return 100.0
    diff = cv2.absdiff(a, b)
    if diff.ndim == 3:
        diff = diff.max(axis=2)
    return float(np.count_nonzero(diff > pixel_threshold)) * 100.0 / max(1, diff.size)


@action("wait_screen_stable")
def run_wait_screen_stable(ctx: RunContext, step: Step) -> None:
    p = step.params
    stable_s = max(0.1, int(p.get("stable_ms", 1000)) / 1000.0)
    tol = max(0.0, float(p.get("tolerance", 0.5)))
    state: dict[str, Any] = {"prev": None, "since": None}

    def check() -> tuple[bool, str]:
        img, _ = grab_area(ctx, p.get("area"))
        now = time.monotonic()
        prev = state["prev"]
        state["prev"] = img
        if prev is None:
            state["since"] = now
            return False, "baru mulai mengamati"
        pct = changed_percent(prev, img)
        if pct > tol:
            state["since"] = now
            return False, f"berubah {pct:.1f}%"
        quiet = now - state["since"]
        return quiet >= stable_s, f"diam {quiet:.1f} detik"

    if ctx.dry_run:
        ctx.log.info("(dry run) Tunggu layar diam %g detik dilewati.", stable_s)
        return
    poll_until(ctx, step, check, f"layar diam {stable_s:g} detik (toleransi {tol:g}%)")


# ------------------------------------------------------------------ file
def matching_files(pattern: str) -> list[Path]:
    if any(c in pattern for c in "*?["):
        return [Path(f) for f in glob.glob(pattern) if Path(f).is_file()]
    path = Path(pattern)
    return [path] if path.is_file() else []


@action("wait_file")
def run_wait_file(ctx: RunContext, step: Step) -> None:
    p = step.params
    pattern = os.path.expandvars(os.path.expanduser(ctx.render(str(p.get("path", ""))).strip()))
    if not pattern:
        raise StepError("Isi path file yang ditunggu.")
    cond = str(p.get("condition", "ada"))
    min_size = max(0, int(p.get("min_size_bytes", 0)))
    sizes: dict[str, int] = {}

    def check() -> tuple[bool, str]:
        files = matching_files(pattern)
        if cond == "hilang":
            return not files, f"masih ada {files[0].name}" if files else ""
        ready = []
        for f in files:
            try:
                size = f.stat().st_size
            except OSError:
                continue
            # File yang masih ditulis (misalnya unduhan) ukurannya terus berubah:
            # dianggap siap setelah ukurannya sama di dua pengecekan berturut-turut.
            stable = sizes.get(str(f)) == size
            sizes[str(f)] = size
            if size >= min_size and stable:
                ready.append(f)
        if ready:
            ctx.extra["last_file"] = str(ready[0])
            return True, str(ready[0])
        if files:
            return False, f"{files[0].name} ada tapi masih berubah atau terlalu kecil"
        return False, "belum ada"

    if cond != "hilang":
        check()  # catat ukuran awal
    poll_until(ctx, step, check, f"file {pattern} {'hilang' if cond == 'hilang' else 'ada'}")
