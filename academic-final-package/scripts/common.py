"""Shared helpers of the FAZ 9 academic package scripts (stdlib only, NO model call).

Every input is opened read-only: archive SQLite files with ``mode=ro&immutable=1``, all other
files through ``open(..., "r")``. Nothing under ``experiments/`` or ``benchmark/`` is written.
"""

from __future__ import annotations

import csv
import json
import math
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

PKG = Path(__file__).resolve().parents[1]
ROOT = PKG.parent
ARCHIVE = ROOT / "experiments" / "archive"
FINAL = ROOT / "experiments" / "final-results"
DATA = PKG / "data"
FIG_DATA = DATA / "figure_data"
TABLES = PKG / "tables"


def rel(path: Path) -> str:
    """Repository-relative POSIX path (used in every provenance field)."""
    return path.resolve().relative_to(ROOT).as_posix()


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(
    path: Path, rows: Sequence[dict[str, Any]], fields: Sequence[str] | None = None
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(fields or (rows[0].keys() if rows else []))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fields})


def connect_ro(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db.as_posix()}?mode=ro&immutable=1", uri=True)


def wilson(k: float, n: int, z: float = 1.959964) -> tuple[float, float]:
    """Wilson score interval (95 %)."""
    if n <= 0:
        return (math.nan, math.nan)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def quantile(values: Sequence[float], q: float) -> float:
    """Linear-interpolation quantile (same definition as numpy's default)."""
    xs = sorted(values)
    if not xs:
        return math.nan
    pos = (len(xs) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def five_numbers(values: Iterable[float]) -> dict[str, float]:
    xs = sorted(values)
    return {
        "n": len(xs),
        "min": xs[0],
        "q1": quantile(xs, 0.25),
        "median": quantile(xs, 0.5),
        "q3": quantile(xs, 0.75),
        "max": xs[-1],
    }


def true(value: str | None) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes"}


def fmt(x: float, digits: int = 3) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    return f"{x:.{digits}f}"
