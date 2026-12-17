"""Fase 7: logika macro.

Step: ``set_variable``, ``if_else``, ``loop``, ``repeat_until``, ``run_macro``,
``message_box``, ``screenshot``.
"""
from __future__ import annotations

import ast
import operator
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from app.actions.base import LoopDriver, RunContext, StepError, action
from app.core.compare import compare, parse_number
from app.core.safety import StopRequested
from app.core.schema import Macro, MacroFormatError, Step

MAX_MACRO_DEPTH = 5
VAR_NAME_RE = re.compile(r"^[^\W\d][^{}\n]*$")


def player_of(ctx: RunContext) -> Any:
    return ctx.extra.get("_player")


def check_condition(ctx: RunContext, params: dict[str, Any]) -> tuple[bool, str]:
    """(hasil, keterangan) kondisi left/operator/right dari parameter step."""
    left = ctx.render(str(params.get("left", "")))
    right = ctx.render(str(params.get("right", "")))
    op = str(params.get("operator", "=="))
    try:
        ok = compare(left, op, right)
    except ValueError as exc:
        raise StepError(str(exc)) from exc
    if op in ("kosong", "tidak_kosong"):
        desc = f"“{left[:40]}” {op.replace('_', ' ')}"
    else:
        desc = f"“{left[:40]}” {op.replace('_', ' ')} “{right[:40]}”"
    secret = ctx.variables.uses_secret(str(params.get("left", ""))) or \
        ctx.variables.uses_secret(str(params.get("right", "")))
    return ok, "(kondisi berisi variabel rahasia)" if secret else desc


# ------------------------------------------------------------ hitung aman
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}


def calculate(expr: str) -> str:
    """Hitung ekspresi angka sederhana (+ - * / % //, kurung). Hasil sebagai teks."""
    text = expr.strip()
    # Angka format Indonesia (1.250.000 / 12,5) diubah ke format Python.
    text = re.sub(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d+",
                  lambda m: repr(parse_number(m.group(0))), text)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise StepError(f"Rumus '{expr}' tidak valid.") from exc

    def ev(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
                and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            try:
                return _OPS[type(node.op)](ev(node.left), ev(node.right))
            except ZeroDivisionError as exc:
                raise StepError(f"Rumus '{expr}' membagi dengan nol.") from exc
        raise StepError(f"Rumus '{expr}' hanya boleh berisi angka, + - * / % dan kurung.")

    value = ev(tree)
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.10g}"


# ------------------------------------------------------------------ step
@action("set_variable")
def run_set_variable(ctx: RunContext, step: Step) -> None:
    name = str(step.params.get("name", "")).strip()
    if not name or not VAR_NAME_RE.match(name):
        raise StepError("Nama variabel wajib diisi, diawali huruf, tanpa { } atau enter.")
    raw = str(step.params.get("value", ""))
    value = ctx.render(raw)
    if value.startswith("="):
        value = calculate(value[1:])
    ctx.variables.set(name, value)
    shown = "(rahasia)" if ctx.variables.uses_secret(raw) or name in ctx.variables.secret_names \
        else f"“{value[:80]}”"
    ctx.log.info("{{%s}} = %s", name, shown)


@action("if_else")
def run_if_else(ctx: RunContext, step: Step) -> bool:
    ok, desc = check_condition(ctx, step.params)
    ctx.log.info("Jika %s → %s", desc, "benar, isi blok dijalankan" if ok
                 else "salah, bagian 'Selain itu' dijalankan (jika ada)")
    return ok


class CountLoop(LoopDriver):
    def __init__(self, ctx: RunContext, count: int, var: str) -> None:
        self.ctx, self.count, self.var = ctx, count, var

    def __iter__(self) -> Iterator[str]:
        for i in range(1, self.count + 1):
            if self.var:
                self.ctx.variables.set(self.var, str(i))
            yield f"{i} dari {self.count}"


@action("loop")
def run_loop(ctx: RunContext, step: Step) -> CountLoop:
    count = int(step.params.get("count", 1))
    if count < 1:
        raise StepError("Jumlah ulang minimal 1.")
    var = str(step.params.get("index_variable", "")).strip()
    if var and not VAR_NAME_RE.match(var):
        raise StepError(f"Nama variabel putaran '{var}' tidak valid.")
    ctx.log.info("Ulangi %d kali%s.", count, f" (nomor putaran di {{{{{var}}}}})" if var else "")
    return CountLoop(ctx, count, var)


class UntilLoop(LoopDriver):
    """Jalankan isi blok, lalu cek kondisi; berhenti saat kondisi benar."""

    def __init__(self, ctx: RunContext, step: Step) -> None:
        self.ctx, self.step = ctx, step
        self.limit = max(1, int(step.params.get("max_iterations", 100)))

    def __iter__(self) -> Iterator[str]:
        for i in range(1, self.limit + 1):
            yield f"{i}"
            ok, desc = check_condition(self.ctx, self.step.params)
            if ok:
                self.ctx.log.info("Kondisi %s terpenuhi setelah %d putaran.", desc, i)
                return
            if self.ctx.dry_run:
                self.ctx.log.info("(dry run) Kondisi %s belum terpenuhi; dry run hanya "
                                  "menjalankan 1 putaran.", desc)
                return
        _ok, desc = check_condition(self.ctx, self.step.params)
        raise StepError(f"Kondisi {desc} belum terpenuhi setelah {self.limit} putaran "
                        "(batas putaran).")


@action("repeat_until")
def run_repeat_until(ctx: RunContext, step: Step) -> UntilLoop:
    return UntilLoop(ctx, step)


# ------------------------------------------------------------ run_macro
def find_macro(macros_dir: Path, name: str) -> tuple[Path, Macro]:
    import json
    wanted = name.strip().casefold()
    by_folder: tuple[Path, Macro] | None = None
    for child in sorted(Path(macros_dir).iterdir()) if Path(macros_dir).is_dir() else []:
        mf = child / "macro.json"
        if not mf.is_file():
            continue
        try:
            macro = Macro.from_dict(json.loads(mf.read_text(encoding="utf-8")))
        except (OSError, ValueError, MacroFormatError):
            continue
        if macro.name.strip().casefold() == wanted:
            return child, macro
        if child.name.casefold() == wanted:
            by_folder = (child, macro)
    if by_folder is not None:
        return by_folder
    raise StepError(f"Macro '{name}' tidak ditemukan. Periksa nama macro di daftar kiri.")


@action("run_macro")
def run_run_macro(ctx: RunContext, step: Step) -> None:
    name = ctx.render(str(step.params.get("macro_name", ""))).strip()
    if not name:
        raise StepError("Isi nama macro yang akan dijalankan.")
    player = player_of(ctx)
    if player is None:
        raise StepError("Macro lain hanya bisa dijalankan dari playback.")
    if player.depth >= MAX_MACRO_DEPTH:
        raise StepError(f"Terlalu banyak macro bersarang (maksimal {MAX_MACRO_DEPTH}). "
                        "Periksa apakah ada macro yang saling memanggil.")
    folder, macro = find_macro(Path(ctx.macro_dir).parent, name)
    if macro.id == ctx.macro.id:
        raise StepError("Macro tidak boleh menjalankan dirinya sendiri.")
    ctx.log.info("→ Menjalankan macro '%s'", macro.name)
    sub = player.spawn(macro, folder)
    result = sub.run()
    # Variabel hasil macro anak dibawa kembali (kecuali rahasia).
    for key, value in sub.ctx.variables.values.items():
        if key not in sub.ctx.variables.secret_names:
            ctx.variables.set(key, value)
    if result.status == "dihentikan":
        raise StopRequested(result.message)
    if result.status == "gagal":
        where = f" di step {result.failed_index + 1}" if result.failed_index >= 0 else ""
        raise StepError(f"Macro '{macro.name}' gagal{where}: {result.message}")
    ctx.log.info("← Macro '%s' selesai.", macro.name)


# ---------------------------------------------------------- message_box
@action("message_box")
def run_message_box(ctx: RunContext, step: Step) -> None:
    p = step.params
    title = ctx.render(str(p.get("title", ""))) or "MacroFlow"
    message = ctx.render(str(p.get("message", "")))
    kind = str(p.get("kind", "info"))
    var = str(p.get("variable", "")).strip()
    player = player_of(ctx)
    ask = getattr(getattr(player, "cb", None), "ask", None)
    default = "ya" if kind == "tanya" else "ok"
    if ctx.dry_run or ask is None:
        ctx.log.info("%sPesan “%s”: %s → jawaban otomatis '%s'.",
                     "(dry run) " if ctx.dry_run else "", title, message[:120], default)
        answer = default
    else:
        ctx.log.info("Menampilkan pesan “%s”. Macro menunggu jawaban…", title)
        answer = str(ask(title, message, kind))
        ctx.log.info("Jawaban: %s", answer)
    if var:
        ctx.variables.set(var, answer)


# ------------------------------------------------------------ screenshot
@action("screenshot")
def run_screenshot(ctx: RunContext, step: Step) -> None:
    from app.actions.wait import area_fn, grab_fn
    from app.core.image_match import write_png
    p = step.params
    left, top, w, h = area_fn(ctx)(p.get("area"))
    raw = ctx.render(str(p.get("path", ""))).strip().strip('"')
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    if not raw:
        player = player_of(ctx)
        base = Path(player.logs_dir) if player is not None else Path(ctx.macro_dir)
        path = base / "screenshot" / f"screenshot_{stamp}.png"
    else:
        path = Path(raw)
        if not path.is_absolute():
            path = Path(ctx.macro_dir) / path
        if path.suffix.lower() != ".png":
            path = path / f"screenshot_{stamp}.png" if not path.suffix else path.with_suffix(".png")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        image = grab_fn(ctx)(left, top, w, h)
        write_png(path, image[:, :, :3])
    except StepError:
        raise
    except Exception as exc:
        raise StepError(f"Screenshot gagal disimpan ke {path}: {exc}") from exc
    var = str(p.get("variable", "")).strip()
    if var:
        ctx.variables.set(var, str(path))
    ctx.log.info("Screenshot disimpan: %s", path)


__all__ = ["calculate", "check_condition", "find_macro", "CountLoop", "UntilLoop",
           "MAX_MACRO_DEPTH"]
