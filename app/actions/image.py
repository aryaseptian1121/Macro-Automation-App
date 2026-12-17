"""Step tunggu gambar muncul/hilang (template matching OpenCV)."""
from __future__ import annotations

from typing import Any

from app.actions.base import RunContext, StepError, action
from app.actions.wait import grab_area, poll_until
from app.core import image_match as im
from app.core.schema import Step


def load_template(ctx: RunContext, rel: str) -> Any:
    rel = rel.strip()
    if not rel:
        raise StepError("Pilih gambar template dulu (tombol ✂ Ambil dari layar).")
    try:
        gray = im.to_gray(im.read_image(ctx.macro_dir / rel))
    except im.ImageError as exc:
        raise StepError(f"Gambar template tidak bisa dipakai: {exc}.") from exc
    if im.detail_level(gray) < im.MIN_DETAIL:
        raise StepError(f"Gambar template '{rel}' terlalu polos (hampir satu warna) sehingga "
                        "bisa cocok di mana saja. Ambil ulang gambar yang punya detail.")
    return gray


def _wait_image(ctx: RunContext, step: Step, gone: bool) -> None:
    p = step.params
    rel = str(p.get("image", ""))
    tpl = load_template(ctx, rel)
    threshold = float(p.get("threshold", 0.85))

    def check() -> tuple[bool, str]:
        img, (left, top) = grab_area(ctx, p.get("area"))
        found = im.find_matches(im.to_gray(img), tpl, threshold, max_results=1)
        if found:
            m = found[0]
            where = f"terlihat di ({left + m.x}, {top + m.y}), skor {m.score:.2f}"
            return not gone, where
        best = im.find_matches(im.to_gray(img), tpl, -1.0, max_results=1)
        score = f"kecocokan terbaik {best[0].score:.2f}" if best else "area lebih kecil dari gambar"
        return gone, f"tidak terlihat ({score})"

    poll_until(ctx, step, check, f"gambar {rel} {'hilang' if gone else 'muncul'} "
                                 f"(ambang {threshold:.2f})")


@action("wait_image")
def run_wait_image(ctx: RunContext, step: Step) -> None:
    _wait_image(ctx, step, gone=False)


@action("wait_image_gone")
def run_wait_image_gone(ctx: RunContext, step: Step) -> None:
    _wait_image(ctx, step, gone=True)
