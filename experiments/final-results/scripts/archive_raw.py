"""Copy the raw final-experiment data into experiments/final-results/raw and write SHA256SUMS.

NO model call. Layout keeps the run directory names, so ``final_analysis.py <out> raw
raw/host/host_samples.jsonl`` reproduces the results from the archive alone.

Usage (project root)::

    python experiments/final-results/scripts/archive_raw.py           # copy + SHA256SUMS
    python experiments/final-results/scripts/archive_raw.py --verify  # re-hash only
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "data" / "benchmarks"
HOST = SRC / "shpa-final-host"
OUT = ROOT / "experiments" / "final-results" / "raw"
PHASES = ("pilot", "eval")
ARMS = ("a", "b", "c")
# Runtime clutter that is not result data: cloned repos and per-trial workspaces.
SKIP_DIRS = {"repos", "workspaces"}
SKIP_SUFFIXES = {"-wal", "-shm"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_run(name: str) -> None:
    src, dst = SRC / name, OUT / name
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if not p.is_file() or SKIP_DIRS & set(rel.parts):
            continue
        if any(p.name.endswith(s) for s in SKIP_SUFFIXES):
            continue
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
    cfg = ROOT / "experiments" / "configs" / f"{name.removesuffix('-1')}.yaml"
    shutil.copy2(cfg, dst / "config.yaml")


def copy_host() -> None:
    dst = OUT / "host"
    dst.mkdir(parents=True, exist_ok=True)
    for p in sorted(HOST.iterdir()):
        if p.is_file() and p.name != "stop":
            shutil.copy2(p, dst / p.name)


def files() -> list[Path]:
    return sorted(p for p in OUT.rglob("*") if p.is_file() and p.name != "SHA256SUMS")


def write_sums() -> None:
    lines = [f"{sha256(p)} *{p.relative_to(OUT).as_posix()}" for p in files()]
    (OUT / "SHA256SUMS").write_text("\n".join(lines) + "\n", "utf-8", newline="\n")
    print(f"{len(lines)} files hashed")


def verify() -> int:
    bad = 0
    listed = set()
    for line in (OUT / "SHA256SUMS").read_text("utf-8").splitlines():
        digest, rel = line.split(" *", 1)
        listed.add(rel)
        p = OUT / rel
        if not p.is_file() or sha256(p) != digest:
            print(f"MISMATCH {rel}")
            bad += 1
    extra = {p.relative_to(OUT).as_posix() for p in files()} - listed
    for rel in sorted(extra):
        print(f"UNLISTED {rel}")
    print(f"{len(listed)} listed, {bad} mismatched, {len(extra)} unlisted")
    return 1 if bad or extra else 0


def main() -> int:
    if "--verify" in sys.argv:
        return verify()
    if OUT.exists():
        raise SystemExit(f"{OUT} exists; refusing to overwrite an archive")
    for phase in PHASES:
        for arm in ARMS:
            copy_run(f"shpa-v2-{phase}-{arm}-r3-1")
    copy_host()
    write_sums()
    return verify()


if __name__ == "__main__":
    sys.exit(main())
