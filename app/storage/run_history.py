"""Riwayat run per macro, disimpan di ``macros/<folder>/runs.json``.

Dipakai untuk statistik di UI: success rate, terakhir dijalankan, estimasi
durasi, dan penanda step yang gagal di run terakhir. Run dry run dan run satu
step tetap dicatat, tapi tidak dihitung dalam statistik.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.storage.logger import get_logger
from app.storage.settings import atomic_write_text

log = get_logger("storage")

HISTORY_FILE = "runs.json"
MAX_RECORDS = 200


@dataclass
class RunStats:
    total: int = 0
    success: int = 0
    last_status: str = ""          # berhasil / gagal / dihentikan / "" (belum pernah)
    last_time: str = ""            # ISO 8601
    last_duration_s: float = 0.0
    last_failed_step_id: str = ""
    last_failed_message: str = ""
    avg_success_duration_s: float = 0.0

    @property
    def success_rate(self) -> float | None:
        return self.success / self.total if self.total else None

    @property
    def last_datetime(self) -> datetime | None:
        try:
            return datetime.fromisoformat(self.last_time) if self.last_time else None
        except ValueError:
            return None


def history_path(macro_dir: Path) -> Path:
    return Path(macro_dir) / HISTORY_FILE


def load(macro_dir: Path) -> list[dict[str, Any]]:
    path = history_path(macro_dir)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("Riwayat run %s tidak bisa dibaca: %s", path, exc)
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def append(macro_dir: Path, record: dict[str, Any]) -> None:
    records = load(macro_dir)
    records.append(record)
    records = records[-MAX_RECORDS:]
    try:
        atomic_write_text(history_path(macro_dir),
                          json.dumps(records, ensure_ascii=False, indent=1))
    except OSError as exc:
        log.warning("Riwayat run tidak tersimpan: %s", exc)


def make_record(result: Any, failed_step_id: str, dry_run: bool, single_step: bool,
                partial: bool, when: datetime | None = None) -> dict[str, Any]:
    return {
        "time": (when or datetime.now()).isoformat(timespec="seconds"),
        "status": result.status,
        "duration_s": round(float(result.duration_s), 2),
        "executed": int(result.executed),
        "failed_index": int(result.failed_index),
        "failed_step_id": failed_step_id,
        "message": str(result.message)[:300],
        "dry_run": bool(dry_run),
        "single_step": bool(single_step),
        "partial": bool(partial),
    }


def counts(record: dict[str, Any]) -> bool:
    """Run penuh sungguhan (bukan dry run, satu step, atau mulai dari tengah)."""
    return not (record.get("dry_run") or record.get("single_step") or record.get("partial"))


def stats(records: list[dict[str, Any]]) -> RunStats:
    s = RunStats()
    full = [r for r in records if counts(r)]
    s.total = len(full)
    s.success = sum(1 for r in full if r.get("status") == "berhasil")
    ok_durations = [float(r.get("duration_s", 0)) for r in full if r.get("status") == "berhasil"]
    if ok_durations:
        recent = ok_durations[-5:]
        s.avg_success_duration_s = sum(recent) / len(recent)
    if records:
        last = records[-1]
        s.last_status = str(last.get("status", ""))
        s.last_time = str(last.get("time", ""))
        s.last_duration_s = float(last.get("duration_s", 0) or 0)
        if s.last_status == "gagal":
            s.last_failed_step_id = str(last.get("failed_step_id", ""))
            s.last_failed_message = str(last.get("message", ""))
    return s


def load_stats(macro_dir: Path) -> RunStats:
    return stats(load(macro_dir))
