"""Step OCR: tunggu teks, klik teks, baca teks ke variabel, dan Jika teks ada."""
from __future__ import annotations

import re
import time
from typing import Any

from app.actions.base import RunContext, StepError, action
from app.actions.wait import grab_area, ocr_fn, poll_interval, poll_until
from app.core.ocr import OcrError, OcrLine, TextMatch, find_text, joined_text
from app.core.schema import Step


def _short(text: str, limit: int = 80) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def read_area(ctx: RunContext, area: Any) -> list[OcrLine]:
    img, origin = grab_area(ctx, area)
    try:
        return ocr_fn(ctx)(img, origin)
    except OcrError as exc:
        raise StepError(str(exc)) from exc


def search_text(ctx: RunContext, step: Step) -> tuple[list[TextMatch], list[OcrLine], str]:
    p = step.params
    text = ctx.render(str(p.get("text", "")))
    if not text.strip():
        raise StepError("Isi teks yang dicari.")
    lines = read_area(ctx, p.get("area"))
    matches = find_text(lines, text, mode=str(p.get("match_mode", "mengandung")),
                        ignore_case=bool(p.get("ignore_case", True)),
                        min_confidence=float(p.get("min_confidence", 0.5)),
                        similarity=float(p.get("similarity", 0.8)))
    return matches, lines, text


def _seen(lines: list[OcrLine]) -> str:
    seen = joined_text(lines)
    return f"terbaca: “{_short(seen)}”" if seen.strip() else "tidak ada teks terbaca"


def _wait_text(ctx: RunContext, step: Step, gone: bool) -> None:
    def check() -> tuple[bool, str]:
        matches, lines, _text = search_text(ctx, step)
        if matches:
            return not gone, f"terlihat di {matches[0].center}"
        return gone, _seen(lines)

    text = ctx.render(str(step.params.get("text", "")))
    poll_until(ctx, step, check, f"teks “{_short(text, 40)}” {'hilang' if gone else 'muncul'}")


@action("ocr_wait_text", "wait_text")
def run_wait_text(ctx: RunContext, step: Step) -> None:
    _wait_text(ctx, step, gone=False)


@action("wait_text_gone")
def run_wait_text_gone(ctx: RunContext, step: Step) -> None:
    _wait_text(ctx, step, gone=True)


@action("ocr_click_text")
def run_ocr_click_text(ctx: RunContext, step: Step) -> None:
    from app.actions.mouse import BUTTON_LABEL, _send

    p = step.params
    occurrence = max(1, int(p.get("occurrence", 1)))
    found: dict[str, Any] = {}

    def check() -> tuple[bool, str]:
        matches, lines, _text = search_text(ctx, step)
        if len(matches) >= occurrence:
            found["match"] = matches[occurrence - 1]
            return True, ""
        if matches:
            return False, f"hanya terlihat {len(matches)} kali"
        return False, _seen(lines)

    text = ctx.render(str(p.get("text", "")))
    what = f"teks “{_short(text, 40)}”" + (f" kemunculan ke-{occurrence}" if occurrence > 1 else "")
    poll_until(ctx, step, check, what)
    match: TextMatch | None = found.get("match")
    if match is None:  # hanya bisa terjadi di dry run
        ctx.log.warning("(dry run) %s tidak terlihat sekarang; tidak ada klik.", what)
        return
    x, y = match.center
    button = str(p.get("button", "left"))
    ctx.log.info("Klik %s pada %s di (%d, %d) [teks OCR “%s”]", BUTTON_LABEL.get(button, button),
                 what, x, y, _short(match.line.text, 40))
    _send(ctx.backend.click, x, y, button, 1)


def extract(text: str, pattern: str) -> str | None:
    if not pattern:
        return text
    try:
        m = re.search(pattern, text, re.MULTILINE)
    except re.error as exc:
        raise StepError(f"Pola regex tidak valid: {exc}") from exc
    if m is None:
        return None
    return m.group(1) if m.groups() else m.group(0)


@action("ocr_read_to_variable")
def run_ocr_read_to_variable(ctx: RunContext, step: Step) -> None:
    p = step.params
    name = str(p.get("variable", "")).strip()
    if not name:
        raise StepError("Isi nama variabel tujuan.")
    pattern = str(p.get("pattern", ""))
    min_conf = float(p.get("min_confidence", 0.5))
    result: dict[str, str] = {}

    def check() -> tuple[bool, str]:
        lines = read_area(ctx, p.get("area"))
        text = joined_text(lines, min_conf).strip()
        value = extract(text, pattern) if text else None
        if value is not None and value.strip():
            result["value"] = value.strip()
            return True, ""
        if not text:
            return False, "tidak ada teks terbaca"
        return False, f"pola tidak cocok, {_seen(lines)}"

    what = "teks terbaca di area" + (f" yang cocok dengan pola {pattern}" if pattern else "")
    poll_until(ctx, step, check, what)
    if "value" not in result:
        ctx.log.warning("(dry run) Belum ada teks untuk variabel '%s'.", name)
        return
    ctx.variables.set(name, result["value"])
    ctx.log.info("Variabel '%s' = “%s”", name, _short(result["value"], 60))


@action("if_text_exists")
def run_if_text_exists(ctx: RunContext, step: Step) -> bool:
    """Kondisi blok: True jika teks terlihat sebelum batas waktu habis."""
    text = ctx.render(str(step.params.get("text", "")))
    timeout = max(0.0, float(step.timeout_s))
    deadline = time.monotonic() + timeout
    interval = poll_interval(step) if "poll_ms" in step.params else 0.3
    while True:
        ctx.token.check()
        matches, lines, _ = search_text(ctx, step)
        if matches:
            ctx.log.info("Teks “%s” terlihat: isi blok Jika dijalankan.", _short(text, 40))
            return True
        if ctx.dry_run or time.monotonic() >= deadline:
            ctx.log.info("Teks “%s” tidak terlihat (%s): isi blok dilewati.",
                         _short(text, 40), _seen(lines))
            return False
        ctx.token.sleep(interval)
