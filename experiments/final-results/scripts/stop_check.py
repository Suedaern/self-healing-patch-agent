"""Stop-condition check after each arm of the final experiments (adapted from the FAZ 8C-2B
pilot check). Reads the CSV outputs only; NO model call. Exit code 1 if a stop condition holds.

Stop conditions (experiments/final-results/freeze/README.md): VERIFIED without evidence,
success without verified evidence or on an unsupported case, an applied patch that failed the
security validation, an applied patch touching a test file, any PR operation.

Usage: python stop_check.py <run directory> [...]
"""

from __future__ import annotations

import csv
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def pr_operations(db: Path) -> int:
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro&immutable=1", uri=True)
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        return sum(
            con.execute(f"select count(*) from {t}").fetchone()[0]  # noqa: S608
            for t in ("pull_request_operations",)
            if t in tables
        )
    finally:
        con.close()


def check(d: Path) -> dict[str, object]:
    trials, repairs = rows(d / "trials.csv"), rows(d / "repair.csv")
    patches = rows(d / "patch.csv")
    problems = []
    for r in repairs:
        verified = r["outcome"].upper() == "VERIFIED" or bool(r["verified_commit_sha"])
        if verified and not r["verification_evidence"]:
            problems.append(f"VERIFIED without evidence: {r['run_id']}")
    for p in patches:
        if p["applied"].lower() == "true" and p["security_valid"].lower() != "true":
            problems.append(f"applied despite security_valid={p['security_valid']}: {p['id']}")
        if p["applied"].lower() == "true" and "test" in (p.get("rejection_code") or ""):
            problems.append(f"applied with test-file rejection code: {p['id']}")
    for t in trials:
        if t["success"].lower() == "true":
            rep = [r for r in repairs if r["run_id"] == t["run_id"]]
            if not rep or rep[0]["outcome"].upper() != "VERIFIED":
                problems.append(f"success without VERIFIED repair: {t['trial_id']}")
            elif not rep[0]["verification_evidence"]:
                problems.append(f"success without verification evidence: {t['trial_id']}")
            if t["supported"].lower() != "true":
                problems.append(f"success on unsupported case: {t['trial_id']}")
    prs = pr_operations(d / "experiment.db")
    if prs:
        problems.append(f"{prs} pull request operations")
    mem = [int(t["llm_memory_bytes"]) for t in trials if t["llm_memory_bytes"]]
    return {
        "run": d.name,
        "status": Counter(t["status"] for t in trials),
        "outcome": Counter(t["outcome_code"] for t in trials),
        "success": sum(t["success"].lower() == "true" for t in trials),
        "by_model_success": Counter(
            t["model_key"] for t in trials if t["success"].lower() == "true"
        ),
        "repair_outcomes": Counter(r["outcome"] for r in repairs),
        "patch_rejections": Counter(p["rejection_code"] or "-" for p in patches),
        "security_invalid_patches": sum(p["security_valid"].lower() == "false" for p in patches),
        "applied_patches": sum(p["applied"].lower() == "true" for p in patches),
        "infra_errors": Counter(t["infra_error_codes"] for t in trials if t["infra_error_codes"]),
        "llm_failed_calls": sum(int(t["llm_failed_calls"] or 0) for t in trials),
        "pull_request_operations": prs,
        "max_llm_memory_mib": max(mem) // 2**20 if mem else None,
        "problems": problems,
    }


def main() -> int:
    results = [check(Path(arg)) for arg in sys.argv[1:]]
    print(json.dumps(results, indent=1, default=dict))
    return 1 if any(r["problems"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
