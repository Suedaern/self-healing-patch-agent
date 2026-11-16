"""Versioned re-analysis of an archived experiment, WITHOUT touching the archive.

    python scripts/reanalyze_archive.py \
        --archive experiments/archive/feedback-ablation-v2-1 \
        --output experiments/reanalysis/feedback-ablation-v2-1/strategy-analysis-v1

1. verifies every file of the archive against its ``SHA256SUMS`` (refuses on a mismatch);
2. copies ``experiment.db`` to a temporary directory and migrates only that copy;
3. applies ``outcome-taxonomy-v1`` and ``strategy-analysis-v1`` to the recorded trials;
4. writes the results and a provenance file to ``--output`` (a new directory; never inside
   ``experiments/archive``). The archived metrics, comparisons and CSV files stay the record
   of what the experiment originally reported.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.benchmark.metrics import load_records, trial_rows
from app.benchmark.strategy_analysis import analyse_strategies
from app.benchmark.taxonomy import TAXONOMY_VERSION
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import current_revision, upgrade_database


def verify_archive(archive: Path) -> dict[str, str]:
    sums = archive / "SHA256SUMS"
    expected: dict[str, str] = {}
    for line in sums.read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, name = line.split(maxsplit=1)
            expected[name.lstrip("*")] = digest
    for name, digest in expected.items():
        actual = hashlib.sha256((archive / name).read_bytes()).hexdigest()
        if actual != digest:
            raise SystemExit(f"archive file changed: {name}")
    return expected


def reanalyze(archive: Path, output: Path, experiment_run_id: str | None) -> dict[str, Any]:
    if output.resolve().is_relative_to((Path("experiments") / "archive").resolve()):
        raise SystemExit("refusing to write inside experiments/archive")
    sums = verify_archive(archive)
    run_id = experiment_run_id or archive.name
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "experiment.db"
        shutil.copyfile(archive / "experiment.db", copy)
        database = Database(f"sqlite:///{copy.as_posix()}")
        try:
            source_revision = current_revision(database.engine)
            upgrade_database(database.engine)
            records = load_records(database, run_id)
        finally:
            database.dispose()
    if not records.trials:
        raise SystemExit(f"no trials for experiment {run_id}")
    rows = trial_rows(records)
    per_call = {t.id: list((t.llm_metrics or {}).get("per_call") or []) for t in records.trials}
    analysis = analyse_strategies(rows, per_call)
    output.mkdir(parents=True, exist_ok=True)
    (output / "strategy_analysis.json").write_bytes(
        (json.dumps(analysis, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )
    codes = [
        {
            "case_id": r.case_id,
            "strategy": r.feedback,
            "repetition": r.repetition,
            "outcome_class": r.outcome_class,
            "outcome_code": r.outcome_code,
            "outcome_family": r.outcome_family,
            "attempt_codes": r.attempt_codes,
            "strict_eligible": r.strict_eligible,
            "success": r.success,
        }
        for r in rows
    ]
    (output / "outcome_codes.json").write_bytes(
        (json.dumps(codes, indent=2) + "\n").encode("utf-8")
    )
    provenance = {
        "created_at": datetime.now(UTC).isoformat(),
        "source_archive": archive.as_posix(),
        "experiment_run_id": run_id,
        "source_experiment_db_sha256": sums.get("experiment.db"),
        "source_schema_revision": source_revision,
        "analysed_copy_schema_revision": "head (temporary copy only)",
        "taxonomy_version": TAXONOMY_VERSION,
        "analysis_version": analysis["analysis_version"],
        "trials": len(rows),
        "outcome_codes": dict(
            sorted(Counter(r.outcome_code for r in rows if r.outcome_code).items())
        ),
        "note": "Re-analysis of recorded data with later analysis code; the archived reports "
        "remain the original results of the experiment.",
    }
    (output / "provenance.json").write_bytes(
        (json.dumps(provenance, indent=2) + "\n").encode("utf-8")
    )
    return provenance


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Re-analyse an archived experiment.")
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--experiment-run-id", default=None)
    args = parser.parse_args(argv)
    result = reanalyze(args.archive, args.output, args.experiment_run_id)
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
