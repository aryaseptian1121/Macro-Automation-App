"""Step mouse: click, double_click, right_click, drag, scroll, move."""
from __future__ import annotations

from app.actions.base import RunContext, StepError, action
from app.actions.input_backend import InputError
from app.core.locator import Target, TargetNotFound
from app.core.schema import Step

BUTTON_LABEL = {"left": "kiri", "right": "kanan", "middle": "tengah"}
METHOD_LABEL = {"relative": "relatif jendela", "absolute": "koordinat layar",
                "uia": "elemen UIA", "image": "gambar", "ocr": "teks OCR"}


def locate_and_focus(ctx: RunContext, step: Step, point_key: str = "pos",
                     rel_key: str = "rel_pos") -> Target:
    """Cari target lalu fokuskan jendelanya. Gagal = StepError, tanpa klik."""
    if not ctx.dry_run and ctx.locator.needs_visible_window(step.params):
        # Gambar dan elemen UIA hanya bisa ditemukan jika jendela terlihat:
        # bawa jendela ke depan dulu (jika sudah ada) sebelum mencari.
        win = ctx.locator.current_window(step.params, point_key)
        if win is not None:
            ctx.backend.focus_window(win.hwnd)
    try:
        target = ctx.locator.locate(step.params, step.timeout_s, point_key, rel_key)
    except TargetNotFound as exc:
        raise StepError(f"{exc} Tidak ada klik yang dilakukan.") from exc
    if not target.hwnd:
        return target
    name = target.window_title or step.params.get("window_class") or "jendela target"
    focused = ctx.backend.focus_window(target.hwnd)
    if focused and target.method == "relative":
        # Jendela bisa bergeser setelah dipulihkan dari minimize.
        try:
            target = ctx.locator.locate(step.params, 0, point_key, rel_key)
        except TargetNotFound as exc:
            raise StepError(f"{exc} Tidak ada klik yang dilakukan.") from exc
    at_point = ctx.backend.window_at(target.x, target.y)
    if at_point is not None:
        hwnd, pid, title = at_point
        same = hwnd == target.hwnd or (pid and pid == ctx.backend.window_pid(target.hwnd))
        if not same:
            raise StepError(f"Titik ({target.x}, {target.y}) tertutup jendela lain "
                            f"('{title or 'tanpa judul'}'), bukan '{name}'. "
                            "Tidak ada klik yang dilakukan.")
        if not focused:
            # Misalnya taskbar: tidak bisa difokuskan, tapi terlihat di titik target.
            ctx.log.debug("'%s' tidak bisa difokuskan, tapi terlihat di titik target.", name)
        return target
    if not focused:
        raise StepError(f"Jendela '{name}' tidak bisa dibawa ke depan. "
                        "Tidak ada klik yang dilakukan.")
    return target


def _where(target: Target) -> str:
    text = f"({target.x}, {target.y})"
    if target.window_title:
        text += f" di '{target.window_title}'"
    how = METHOD_LABEL.get(target.method, target.method)
    if target.detail:
        how += f", {target.detail}"
    return f"{text} [{how}]"


def _send(fn, *args) -> None:
    try:
        fn(*args)
    except InputError as exc:
        raise StepError(str(exc)) from exc


@action("click", "double_click", "right_click")
def run_click(ctx: RunContext, step: Step) -> None:
    if step.type == "right_click":
        button, count = "right", 1
    elif step.type == "double_click":
        button, count = "left", 2
    else:
        button, count = str(step.params.get("button", "left")), 1
    target = locate_and_focus(ctx, step)
    word = "Dobel klik" if count == 2 else f"Klik {BUTTON_LABEL.get(button, button)}"
    ctx.log.info("%s %s", word, _where(target))
    _send(ctx.backend.click, target.x, target.y, button, count)


@action("move")
def run_move(ctx: RunContext, step: Step) -> None:
    target = locate_and_focus(ctx, step)
    ctx.log.info("Gerakkan mouse ke %s", _where(target))
    _send(ctx.backend.move, target.x, target.y)


@action("scroll")
def run_scroll(ctx: RunContext, step: Step) -> None:
    target = locate_and_focus(ctx, step)
    dx, dy = int(step.params.get("dx", 0)), int(step.params.get("dy", 0))
    ctx.log.info("Scroll %+d (horizontal %+d) di %s", dy, dx, _where(target))
    _send(ctx.backend.scroll, target.x, target.y, dx, dy)


@action("drag")
def run_drag(ctx: RunContext, step: Step) -> None:
    p = step.params
    start = locate_and_focus(ctx, step)
    if start.method == "relative" and p.get("end_rel_pos"):
        try:
            end = ctx.locator.locate({**p, "locator_order": ["relative"]}, 0, "end_pos",
                                     "end_rel_pos")
        except TargetNotFound as exc:
            raise StepError(f"Posisi akhir drag tidak ditemukan: {exc}") from exc
        ex, ey = end.x, end.y
    else:
        # Geser posisi akhir sebesar pergeseran titik awal dari posisi rekaman.
        pos, end_pos = p.get("pos") or {}, p.get("end_pos") or {}
        ex = int(end_pos.get("x", 0)) + start.x - int(pos.get("x", 0))
        ey = int(end_pos.get("y", 0)) + start.y - int(pos.get("y", 0))
    button = str(p.get("button", "left"))
    duration_s = max(0.0, int(p.get("duration_ms", 300)) / 1000.0)
    ctx.log.info("Drag dari %s ke (%d, %d)", _where(start), ex, ey)
    _send(ctx.backend.drag, start.x, start.y, ex, ey, button, duration_s, ctx.token)
