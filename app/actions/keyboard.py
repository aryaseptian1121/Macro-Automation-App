"""Step keyboard: type_text, press_key, hotkey."""
from __future__ import annotations

from app.actions.base import RunContext, StepError, action
from app.core.keys import KeyNameError, combo_text, normalize, parse_combo
from app.core.schema import Step


def _preview(text: str, limit: int = 40) -> str:
    text = text.replace("\n", "⏎")
    return text if len(text) <= limit else text[:limit - 1] + "…"


@action("type_text")
def run_type_text(ctx: RunContext, step: Step) -> None:
    raw = str(step.params.get("text", ""))
    text = ctx.render(raw)
    secret = ctx.variables.uses_secret(raw)
    shown = "(berisi variabel rahasia, tidak ditampilkan)" if secret else f"“{_preview(text)}”"
    if not text:
        ctx.log.info("Ketik teks: teks kosong, tidak ada yang diketik.")
        return
    if step.params.get("use_clipboard"):
        ctx.log.info("Tempel teks lewat clipboard: %s", shown)
        ctx.backend.paste_text(text, ctx.token)
    else:
        interval = max(0, int(step.params.get("interval_ms", 0))) / 1000.0
        ctx.log.info("Ketik teks: %s", shown)
        ctx.backend.type_text(text, interval, ctx.token)


@action("press_key")
def run_press_key(ctx: RunContext, step: Step) -> None:
    try:
        name = normalize(str(step.params.get("key", "")))
    except KeyNameError as exc:
        raise StepError(str(exc)) from exc
    count = max(1, int(step.params.get("count", 1)))
    ctx.log.info("Tekan tombol %s%s", name, f" ×{count}" if count > 1 else "")
    ctx.backend.press_key(name, count, ctx.token)


@action("hotkey")
def run_hotkey(ctx: RunContext, step: Step) -> None:
    try:
        names = parse_combo(str(step.params.get("keys", "")))
    except KeyNameError as exc:
        raise StepError(str(exc)) from exc
    count = max(1, int(step.params.get("count", 1)))
    ctx.log.info("Tekan kombinasi %s%s", combo_text(names), f" ×{count}" if count > 1 else "")
    ctx.backend.hotkey(names, count)
