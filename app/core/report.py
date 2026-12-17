"""Laporan hasil run: CSV dan HTML per run di ``logs/laporan``.

CSV memakai pemisah titik koma dan BOM UTF-8 supaya langsung terbuka rapi di
Excel berbahasa Indonesia. HTML bisa dibuka di browser mana pun.
"""
from __future__ import annotations

import csv
import html
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

REPORT_DIR = "laporan"
MAX_REPORTS = 200
STATUS_TEXT = {"berhasil": "Berhasil", "gagal": "Gagal", "dilewati": "Dilewati",
               "dihentikan": "Dihentikan"}
STATUS_COLOR = {"berhasil": "#2e9e5b", "gagal": "#d64545", "dilewati": "#8a8a8a",
                "dihentikan": "#d9a400"}


@dataclass
class StepRecord:
    index: int
    name: str
    status: str             # berhasil | gagal | dilewati
    started: datetime
    duration_s: float
    message: str = ""
    context: str = ""       # misalnya "baris 5" di dalam loop Excel


def safe_name(text: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", text).strip(" ._")
    return cleaned[:60] or "macro"


def report_dir(logs_dir: Path) -> Path:
    return Path(logs_dir) / REPORT_DIR


def latest_report(logs_dir: Path) -> Path | None:
    folder = report_dir(logs_dir)
    if not folder.is_dir():
        return None
    files = sorted(folder.glob("*.html"), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def report_paths(logs_dir: Path, macro_name: str, started: datetime) -> tuple[Path, Path]:
    """Path (HTML, CSV) yang belum dipakai untuk laporan run ini."""
    folder = report_dir(logs_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{started:%Y%m%d_%H%M%S}_{safe_name(macro_name)}"
    html_path, csv_path = folder / f"{stem}.html", folder / f"{stem}.csv"
    n = 1
    while html_path.exists() or csv_path.exists():
        html_path, csv_path = folder / f"{stem}_{n}.html", folder / f"{stem}_{n}.csv"
        n += 1
    return html_path, csv_path


def write_report(logs_dir: Path, macro_name: str, started: datetime, status: str,
                 message: str, duration_s: float, records: list[StepRecord],
                 dropped: int = 0, dry_run: bool = False,
                 paths: tuple[Path, Path] | None = None) -> tuple[Path, Path]:
    """Tulis laporan. Mengembalikan (path HTML, path CSV)."""
    html_path, csv_path = paths or report_paths(logs_dir, macro_name, started)
    folder = html_path.parent

    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["No", "Step", "Konteks", "Status", "Mulai", "Durasi (detik)", "Keterangan"])
        for r in records:
            w.writerow([r.index + 1, r.name, r.context, STATUS_TEXT.get(r.status, r.status),
                        f"{r.started:%d/%m/%Y %H:%M:%S}", f"{r.duration_s:.2f}".replace(".", ","),
                        r.message])

    counts = {k: sum(1 for r in records if r.status == k) for k in STATUS_TEXT}
    rows = "\n".join(
        f"<tr><td>{r.index + 1}</td><td>{html.escape(r.name)}</td>"
        f"<td>{html.escape(r.context)}</td>"
        f'<td><span class="st" style="background:{STATUS_COLOR.get(r.status, "#888")}">'
        f"{STATUS_TEXT.get(r.status, r.status)}</span></td>"
        f"<td>{r.started:%H:%M:%S}</td><td>{r.duration_s:.2f}</td>"
        f"<td>{html.escape(r.message)}</td></tr>" for r in records)
    more = (f"<p class='note'>{dropped} catatan step berikutnya tidak ditampilkan agar "
            "laporan tidak terlalu besar.</p>" if dropped else "")
    color = STATUS_COLOR.get(status, "#888")
    page = f"""<!DOCTYPE html>
<html lang="id"><head><meta charset="utf-8">
<title>Laporan {html.escape(macro_name)} {started:%d/%m/%Y %H:%M}</title>
<style>
body{{font-family:"Segoe UI",Arial,sans-serif;margin:24px;color:#222;background:#fafafa}}
h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#666;margin-bottom:16px}}
.badge{{display:inline-block;padding:4px 12px;border-radius:12px;color:#fff;
background:{color};font-weight:600}}
.cards{{display:flex;gap:12px;margin:16px 0}}
.card{{background:#fff;border:1px solid #e3e3e3;border-radius:8px;padding:10px 16px;min-width:110px}}
.card b{{display:block;font-size:20px}}
table{{border-collapse:collapse;width:100%;background:#fff}}
th,td{{border-bottom:1px solid #eee;padding:6px 8px;text-align:left;font-size:13px;vertical-align:top}}
th{{background:#f0f0f0;position:sticky;top:0}}
.st{{color:#fff;border-radius:10px;padding:1px 8px;font-size:12px}}
.note{{color:#666}}
</style></head><body>
<h1>Laporan run: {html.escape(macro_name)}</h1>
<div class="sub">{started:%d/%m/%Y %H:%M:%S} · durasi {duration_s:.1f} detik
{" · DRY RUN (tanpa input sungguhan)" if dry_run else ""}</div>
<span class="badge">{STATUS_TEXT.get(status, status)}</span>
<p>{html.escape(message)}</p>
<div class="cards">
<div class="card">Berhasil<b>{counts['berhasil']}</b></div>
<div class="card">Gagal<b>{counts['gagal']}</b></div>
<div class="card">Dilewati<b>{counts['dilewati']}</b></div>
</div>
<table><thead><tr><th>No</th><th>Step</th><th>Konteks</th><th>Status</th><th>Mulai</th>
<th>Durasi (s)</th><th>Keterangan</th></tr></thead>
<tbody>
{rows}
</tbody></table>
{more}
</body></html>
"""
    html_path.write_text(page, encoding="utf-8")
    _prune(folder)
    return html_path, csv_path


def _prune(folder: Path) -> None:
    for ext in ("*.html", "*.csv"):
        files = sorted(folder.glob(ext), key=lambda p: p.stat().st_mtime)
        for old in files[:-MAX_REPORTS]:
            try:
                old.unlink()
            except OSError:
                pass


__all__ = ["StepRecord", "write_report", "report_paths", "latest_report", "report_dir"]
