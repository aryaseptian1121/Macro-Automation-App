"""Fase 5: buka aplikasi dan kontrol jendela.

Step: ``open_app``, ``focus_window``, ``maximize_window``, ``close_window``.

Jendela dicari lewat judul (mengandung / persis / regex) dan/atau nama proses,
dengan helper yang sama seperti step ``wait_window``. Semua tunggu memakai
batas waktu step dan bisa dihentikan F12.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from app.actions.base import RunContext, StepError, action
from app.actions.wait import matching_windows, poll_until, window_label
from app.core.schema import Step

# Ekstensi yang dijalankan langsung sebagai proses (bisa dilacak PID-nya).
EXECUTABLE_EXT = {".exe", ".com"}
SETTLE_S = 0.3              # jeda kecil setelah jendela muncul sebelum difokuskan
READY_MAX_S = 3.0           # batas menunggu aplikasi baru siap menerima input
READY_POLL_S = 0.25
CLOSE_POLL_S = 0.2
FOCUS_TRIES = 3


# ------------------------------------------------------------ layanan
def _winapi() -> Any:
    from app.core import winapi
    return winapi


def win_ops(ctx: RunContext) -> Any:
    """Operasi jendela (bisa diganti lewat ``ctx.extra['winops']`` untuk tes)."""
    return ctx.extra.get("winops") or _winapi()


def launcher(ctx: RunContext) -> Callable[..., Any]:
    return ctx.extra.get("launch") or launch


def has_window_criteria(params: dict[str, Any]) -> bool:
    return bool(str(params.get("window_title", "")).strip()
                or str(params.get("window_process", "")).strip())


def pick_window(ctx: RunContext, wins: list[Any]) -> Any:
    """Pilih jendela: yang sedang aktif jika cocok, selain itu yang paling depan."""
    if not wins:
        return None
    try:
        fg = win_ops(ctx).foreground_window()
    except Exception:
        fg = 0
    for w in wins:
        if w.hwnd == fg:
            return w
    return wins[0]


def find_window(ctx: RunContext, step: Step, what: str) -> Any:
    """Tunggu sampai jendela yang cocok ada (batas waktu step), lalu kembalikan."""
    p = step.params
    if not has_window_criteria(p):
        raise StepError("Isi judul atau proses jendela.")
    found: list[Any] = []

    def check() -> tuple[bool, str]:
        wins = matching_windows(ctx, p)
        found[:] = wins
        return bool(wins), "" if wins else "belum ada jendela yang cocok"

    poll_until(ctx, step, check, what)
    win = pick_window(ctx, found)
    if win is None:
        # Hanya terjadi di dry run (tidak menunggu).
        if ctx.dry_run:
            return None
        raise StepError(f"Jendela {window_label(p)} tidak ditemukan.")
    return win


def focus(ctx: RunContext, win: Any) -> None:
    ops = win_ops(ctx)
    for _ in range(FOCUS_TRIES):
        ctx.token.check()
        if ops.focus_window(win.hwnd):
            return
        ctx.token.sleep(0.2)
    if not ops.is_window(win.hwnd):
        raise StepError(f"Jendela '{win.title}' sudah tertutup sebelum bisa difokuskan.")
    raise StepError(f"Jendela '{win.title}' tidak bisa dibawa ke depan. Windows kadang "
                    "menolak jika ada jendela lain yang sedang dipakai; coba klik "
                    "jendela tersebut sekali atau jalankan MacroFlow sebagai admin jika "
                    "aplikasinya berjalan sebagai admin.")


def describe(win: Any) -> str:
    title = win.title or "(tanpa judul)"
    return f"'{title}' ({win.process})" if win.process else f"'{title}'"


# ------------------------------------------------------------ open_app
def is_url(text: str) -> bool:
    head = text.split(":", 1)[0].lower()
    return "://" in text or head in ("mailto", "ms-settings", "shell")


def resolve_path(raw: str, macro_dir: Path | None = None) -> str:
    """Path lengkap file yang dibuka. URL dikembalikan apa adanya."""
    text = os.path.expandvars(raw.strip().strip('"'))
    if not text:
        raise StepError("Isi path aplikasi, dokumen, atau URL yang akan dibuka.")
    if is_url(text):
        return text
    path = Path(text)
    if path.is_absolute():
        if not path.exists():
            raise StepError(f"File tidak ditemukan: {path}")
        return str(path)
    if macro_dir is not None and (Path(macro_dir) / path).exists():
        return str((Path(macro_dir) / path).resolve())
    found = shutil.which(text)
    if found:
        return found
    if path.exists():
        return str(path.resolve())
    raise StepError(f"'{text}' tidak ditemukan. Pakai path lengkap, misalnya "
                    r"C:\Program Files\Aplikasi\app.exe.")


def launch(target: str, args: str, working_dir: str) -> int | None:
    """Jalankan aplikasi/dokumen/URL. Mengembalikan PID jika diketahui."""
    cwd = working_dir or None
    ext = Path(target).suffix.lower() if not is_url(target) else ""
    if ext in EXECUTABLE_EXT:
        if cwd is None:
            cwd = str(Path(target).parent)
        cmd = f'"{target}" {args}'.strip()
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, close_fds=True,
                                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        except OSError as exc:
            raise StepError(f"Aplikasi tidak bisa dijalankan: {exc}") from exc
        return proc.pid
    try:
        if args or cwd:
            os.startfile(target, "open", args, cwd)  # type: ignore[attr-defined]
        else:
            os.startfile(target)  # type: ignore[attr-defined]
    except OSError as exc:
        raise StepError(f"'{target}' tidak bisa dibuka: {exc}") from exc
    return None


def process_tree(pid: int | None) -> set[int]:
    if not pid:
        return set()
    try:
        import psutil
        proc = psutil.Process(pid)
        return {pid} | {c.pid for c in proc.children(recursive=True)}
    except Exception:
        return {pid}


def wait_until_ready(ctx: RunContext, win: Any) -> None:
    """Tunggu aplikasi yang baru dibuka siap menerima input.

    Jendela sering sudah muncul sebelum isinya selesai dimuat; ketikan yang
    datang terlalu cepat bisa hilang. Ditunggu: (1) thread UI proses itu idle
    (WaitForInputIdle) dan (2) tampilan jendela berhenti berubah. Maksimal
    ``READY_MAX_S`` detik; setelah itu tetap dilanjutkan.
    """
    ops = win_ops(ctx)
    deadline = time.monotonic() + READY_MAX_S
    idle = getattr(ops, "wait_input_idle", None)
    if idle is not None:
        idle(win.pid, int(READY_MAX_S * 1000))
    ctx.token.sleep(SETTLE_S)
    from app.actions.wait import changed_percent, grab_fn
    grab = grab_fn(ctx)
    info = getattr(ops, "window_info", None)
    prev = None
    while time.monotonic() < deadline:
        cur_win = info(win.hwnd) if info is not None else win
        if cur_win is None:
            return
        w, h = cur_win.right - cur_win.left, cur_win.bottom - cur_win.top
        if w <= 0 or h <= 0:
            return
        try:
            shot = grab(cur_win.left, cur_win.top, w, h)
        except Exception:
            return
        if prev is not None and changed_percent(prev, shot) < 0.5:
            return
        prev = shot
        ctx.token.sleep(READY_POLL_S)


@action("open_app")
def run_open_app(ctx: RunContext, step: Step) -> None:
    p = step.params
    target = resolve_path(ctx.render(str(p.get("path", ""))), ctx.macro_dir)
    args = ctx.render(str(p.get("args", "")))
    working_dir = ctx.render(str(p.get("working_dir", ""))).strip()
    if working_dir and not Path(working_dir).is_dir():
        raise StepError(f"Folder kerja tidak ditemukan: {working_dir}")
    criteria = has_window_criteria(p)
    label = window_label(p) if criteria else f"jendela {Path(target).name or target}"
    ops = win_ops(ctx)

    if bool(p.get("reuse_existing", True)) and criteria:
        wins = matching_windows(ctx, p)
        if wins:
            win = pick_window(ctx, wins)
            ctx.log.info("%s sudah terbuka, dipakai: %s", label, describe(win))
            if not ctx.dry_run:
                focus(ctx, win)
            ctx.extra["last_window"] = win.hwnd
            return

    if ctx.dry_run:
        ctx.log.info("(dry run) Buka %s%s. Tidak dijalankan.", target,
                     f" {args}" if args else "")
        return

    before = {w.hwnd for w in ctx.locator.list_windows()}
    ctx.log.info("Membuka %s%s", target, f" {args}" if args else "")
    pid = launcher(ctx)(target, args, working_dir)
    own = ctx.locator.own_pid if ctx.locator.own_pid is not None else os.getpid()
    found: list[Any] = []

    def check() -> tuple[bool, str]:
        if criteria:
            wins = matching_windows(ctx, p)
        else:
            tree = process_tree(pid)
            current = [w for w in ctx.locator.list_windows()
                       if w.pid != own and w.title and w.hwnd not in before]
            # Utamakan jendela milik proses yang dijalankan; aplikasi modern
            # (misalnya Notepad Windows 11) sering membuka jendela lewat proses
            # lain, jadi jendela baru apa pun juga diterima.
            wins = [w for w in current if w.pid in tree] or current
        wins = [w for w in wins if not ops.is_hung(w.hwnd)]
        found[:] = wins
        return bool(wins), "" if wins else "jendela belum muncul"

    poll_until(ctx, step, check, label)
    win = pick_window(ctx, found)
    wait_until_ready(ctx, win)
    focus(ctx, win)
    ctx.extra["last_window"] = win.hwnd
    ctx.log.info("Jendela siap: %s", describe(win))


# ------------------------------------------------------ kontrol jendela
@action("focus_window")
def run_focus_window(ctx: RunContext, step: Step) -> None:
    win = find_window(ctx, step, window_label(step.params))
    if win is None:
        return
    if ctx.dry_run:
        ctx.log.info("(dry run) Fokuskan %s.", describe(win))
        return
    focus(ctx, win)
    ctx.extra["last_window"] = win.hwnd
    ctx.log.info("Jendela aktif: %s", describe(win))


@action("maximize_window")
def run_maximize_window(ctx: RunContext, step: Step) -> None:
    win = find_window(ctx, step, window_label(step.params))
    if win is None:
        return
    if ctx.dry_run:
        ctx.log.info("(dry run) Maksimalkan %s.", describe(win))
        return
    ops = win_ops(ctx)
    if not ops.is_maximized(win.hwnd):
        ops.maximize_window(win.hwnd)
        deadline = time.monotonic() + 2.0
        while not ops.is_maximized(win.hwnd) and time.monotonic() < deadline:
            ctx.token.sleep(0.05)
        if not ops.is_maximized(win.hwnd):
            raise StepError(f"Jendela {describe(win)} tidak bisa dimaksimalkan "
                            "(mungkin ukurannya dikunci aplikasi).")
    focus(ctx, win)
    ctx.extra["last_window"] = win.hwnd
    ctx.log.info("Jendela dimaksimalkan: %s", describe(win))


@action("close_window")
def run_close_window(ctx: RunContext, step: Step) -> None:
    p = step.params
    win = find_window(ctx, step, window_label(p))
    if win is None:
        return
    if ctx.dry_run:
        ctx.log.info("(dry run) Tutup %s.", describe(win))
        return
    ops = win_ops(ctx)
    ops.close_window(win.hwnd)
    timeout = float(step.timeout_s) if step.timeout_s > 0 else 10.0
    deadline = time.monotonic() + timeout
    while ops.is_window(win.hwnd):
        if time.monotonic() >= deadline:
            raise StepError(f"Jendela {describe(win)} belum tertutup setelah {timeout:g} "
                            "detik. Biasanya ada dialog konfirmasi (misalnya \"Simpan "
                            "perubahan?\"); tambahkan klik untuk dialog itu sebelum step ini.")
        ctx.token.sleep(CLOSE_POLL_S)
    ctx.log.info("Jendela ditutup: %s", describe(win))


__all__ = ["run_open_app", "run_focus_window", "run_maximize_window", "run_close_window",
           "resolve_path", "launch", "is_url", "pick_window"]
