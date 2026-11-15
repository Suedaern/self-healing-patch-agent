"""Run local repair experiments (no GitHub). Results go to a SQLite DB plus CSV/JSON exports.

Examples::

    python scripts/run_experiment.py                    # all scenarios, mock LLM, fake runner
    python scripts/run_experiment.py --runner docker    # real tests in Docker
    python scripts/run_experiment.py --llm ollama --model qwen2.5-coder:7b --runner docker \
        --scenario name_error --scenario syntax_error --repetitions 3 --experiment-id qwen7b
    python scripts/run_experiment.py --list

With ``--llm ollama`` the scenario's scripted patches are ignored: the real model analyses the
log and writes the patches; outcomes are whatever the model achieves (nothing is assumed).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

from app.domain.enums import PatchFormat
from app.domain.models import (
    AnalysisRecord,
    PatchRecord,
    PullRequestOperation,
    RepairOutcome,
    Run,
    TestRecord,
)
from app.domain.testing import ProjectTestRunner
from app.experiments.runner import run_scenario
from app.experiments.scenarios import SCENARIOS, Scenario
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    PatchRecordRepository,
    PullRequestOperationRepository,
    RepairOutcomeRepository,
    RunRepository,
    TestRecordRepository,
)
from app.infrastructure.docker.test_runner import DockerRunnerConfig, DockerTestRunner
from app.llm.base import GenerationConfig, LLMProvider
from app.llm.ollama_provider import OllamaProvider
from app.services.metrics_export import write_csv
from app.services.metrics_summary import (
    summarize_operations,
    summarize_patches,
    summarize_repairs,
)


def _provider(args: argparse.Namespace) -> Callable[[], LLMProvider] | None:
    if args.llm == "mock":
        return None
    config = GenerationConfig(
        temperature=args.temperature,
        seed=args.seed,
        max_output_tokens=args.max_output_tokens,
        timeout_seconds=args.llm_timeout,
    )
    return lambda: OllamaProvider(base_url=args.ollama_url, model=args.model, config=config)


def _runner(args: argparse.Namespace, scenario: Scenario) -> ProjectTestRunner | None:
    if args.runner == "fake":
        return None
    return DockerTestRunner(
        DockerRunnerConfig(image=args.image, test_timeout_seconds=scenario.test_timeout_seconds)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run local self-healing experiments.")
    parser.add_argument(
        "--scenario", action="append", help="scenario name (repeatable); default all"
    )
    parser.add_argument("--list", action="store_true", help="list scenarios and exit")
    parser.add_argument("--llm", choices=("mock", "ollama"), default="mock")
    parser.add_argument("--model", default="qwen2.5-coder:7b")
    parser.add_argument("--ollama-url", default="http://localhost:11434")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-output-tokens", type=int, default=2048)
    parser.add_argument("--llm-timeout", type=float, default=600)
    parser.add_argument("--runner", choices=("fake", "docker"), default="fake")
    parser.add_argument("--image", default="self-healing-test-runner:py3.13")
    parser.add_argument(
        "--patch-format", choices=[f.value for f in PatchFormat], default="block_replacement"
    )
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument(
        "--pull-requests",
        choices=("off", "fake", "git"),
        default="off",
        help="PR stage against an in-memory GitHub double (fake) or a local bare repo (git); "
        "never a real GitHub",
    )
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--experiment-id", default=None)
    parser.add_argument("--workdir", type=Path, default=Path("data/experiments"))
    args = parser.parse_args(argv)

    if args.list:
        for scenario in SCENARIOS.values():
            print(
                f"{scenario.name:28} expected={scenario.expected_outcome.value:20} "
                f"{scenario.description}"
            )
        return 0
    names = args.scenario or list(SCENARIOS)
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        parser.error(f"unknown scenario(s): {', '.join(unknown)}")
    experiment = args.experiment_id or f"{args.llm}-{args.runner}-{int(time.time())}"
    workdir = args.workdir / experiment
    database = Database(f"sqlite:///{(workdir / 'experiments.db').as_posix()}")
    workdir.mkdir(parents=True, exist_ok=True)
    upgrade_database(database.engine)

    rows = []
    for repetition in range(args.repetitions):
        for name in names:
            scenario = SCENARIOS[name]
            started = time.monotonic()
            result = run_scenario(
                scenario,
                workdir=workdir / "runs",
                database=database,
                test_runner=_runner(args, scenario),
                provider_factory=_provider(args),
                experiment_id=experiment,
                max_attempts=args.max_attempts,
                patch_format=PatchFormat(args.patch_format),
                pull_requests=args.pull_requests,
            )
            kind = result.outcome_kind.value if result.outcome_kind else None
            rows.append(
                {
                    "scenario": name,
                    "repetition": repetition,
                    "status": result.status.value,
                    "outcome": kind,
                    "pull_request": result.pull_request.state.value
                    if result.pull_request
                    else None,
                }
            )
            print(
                f"[{repetition}] {name:28} {result.status.value:11} {kind or '-':24} "
                f"attempts={[a.value for a in result.attempt_outcomes]} "
                f"{time.monotonic() - started:.1f}s",
                flush=True,
            )

    with database.session() as session:
        tables: dict[str, tuple[list[object], type[object]]] = {
            "analysis": (
                list(AnalysisRecordRepository(session).list_records(experiment_id=experiment)),
                AnalysisRecord,
            ),
            "patch": (
                list(PatchRecordRepository(session).list_records(experiment_id=experiment)),
                PatchRecord,
            ),
            "test": (
                list(TestRecordRepository(session).list_records(experiment_id=experiment)),
                TestRecord,
            ),
            "repair": (
                list(RepairOutcomeRepository(session).list_records(experiment_id=experiment)),
                RepairOutcome,
            ),
            "pr": (
                list(
                    PullRequestOperationRepository(session).list_records(experiment_id=experiment)
                ),
                PullRequestOperation,
            ),
            "run": (list(RunRepository(session).list_all()), Run),
        }
    database.dispose()
    for table, (records, model) in tables.items():
        with (workdir / f"{table}.csv").open("w", encoding="utf-8", newline="") as handle:
            write_csv(records, handle, model=model)  # type: ignore[arg-type]
    summary = {
        "experiment_id": experiment,
        "settings": {k: str(v) for k, v in vars(args).items()},
        "runs": rows,
        "repair": summarize_repairs(tables["repair"][0], tables["analysis"][0]),  # type: ignore[arg-type]
        "patch": summarize_patches(tables["patch"][0]),  # type: ignore[arg-type]
        "operations": summarize_operations(
            tables["repair"][0],  # type: ignore[arg-type]
            tables["pr"][0],  # type: ignore[arg-type]
            tables["run"][0],  # type: ignore[arg-type]
        ),
    }
    (workdir / "summary.json").write_bytes(json.dumps(summary, indent=2).encode("utf-8"))
    print(f"\nresults: {workdir}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
