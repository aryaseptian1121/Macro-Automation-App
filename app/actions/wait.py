"""Step tunggu. Fase 2: wait_seconds. Step tunggu lain menyusul di Fase 4."""
from __future__ import annotations

from app.actions.base import RunContext, action
from app.core.schema import Step


@action("wait_seconds")
def run_wait_seconds(ctx: RunContext, step: Step) -> None:
    seconds = max(0.0, float(step.params.get("seconds", 0)))
    ctx.log.info("Tunggu %g detik", seconds)
    if not ctx.dry_run:
        # Tunggu eksplisit tidak dipengaruhi kecepatan: biasanya menunggu aplikasi.
        ctx.token.sleep(seconds)
