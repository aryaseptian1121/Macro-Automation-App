"""Perbandingan nilai untuk kondisi (Jika, Ulangi sampai, filter Excel).

Aturan:
- Jika kedua sisi bisa dibaca sebagai angka, dibandingkan sebagai angka
  (mendukung format Indonesia seperti ``1.250.000`` dan ``12,5``).
- Selain itu dibandingkan sebagai teks, tanpa membedakan huruf besar/kecil dan
  tanpa spasi di awal/akhir.
"""
from __future__ import annotations

import re

OPERATORS = ("==", "!=", ">", ">=", "<", "<=", "mengandung", "tidak_mengandung",
             "kosong", "tidak_kosong")

_ID_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(\.\d{3})+(,\d+)?$")
_EN_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_PLAIN = re.compile(r"^[+-]?(\d+([.,]\d+)?|[.,]\d+)$")


def parse_number(text: object) -> float | None:
    """Angka dari teks, atau None jika bukan angka."""
    if isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return float(text)
    t = str(text).strip().replace(" ", "").replace(" ", "")
    for prefix in ("Rp", "rp", "RP"):
        if t.startswith(prefix):
            t = t[len(prefix):].lstrip(".")
    if t.endswith("%"):
        t = t[:-1]
    if not t:
        return None
    if _ID_THOUSANDS.match(t):
        return float(t.replace(".", "").replace(",", "."))
    if _EN_THOUSANDS.match(t):
        return float(t.replace(",", ""))
    if _PLAIN.match(t):
        return float(t.replace(",", "."))
    return None


def _norm(text: object) -> str:
    return " ".join(str(text).split()).casefold()


def compare(left: object, op: str, right: object = "") -> bool:
    """Hasil ``left <op> right``. Melempar ValueError untuk operator tak dikenal."""
    if op == "kosong":
        return not str(left).strip()
    if op == "tidak_kosong":
        return bool(str(left).strip())
    if op == "mengandung":
        return _norm(right) in _norm(left)
    if op == "tidak_mengandung":
        return _norm(right) not in _norm(left)
    if op not in ("==", "!=", ">", ">=", "<", "<="):
        raise ValueError(f"Operator '{op}' tidak dikenal.")
    a, b = parse_number(left), parse_number(right)
    if a is not None and b is not None:
        x: object
        y: object
        x, y = a, b
    else:
        x, y = _norm(left), _norm(right)
    if op == "==":
        return x == y
    if op == "!=":
        return x != y
    if op == ">":
        return x > y  # type: ignore[operator]
    if op == ">=":
        return x >= y  # type: ignore[operator]
    if op == "<":
        return x < y  # type: ignore[operator]
    return x <= y  # type: ignore[operator]


__all__ = ["compare", "parse_number", "OPERATORS"]
