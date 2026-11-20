"""Benchmark executor: runs the experiment matrix through the REAL pipeline, resumably.

Each trial is one ``run_scenario`` call (log ingestion -> analysis -> baseline -> repair loop)
on a freshly created repository whose commit must equal the recorded snapshot commit. The agent
receives exactly what a CI failure provides: the repository snapshot (``repo/``) and the CI log.
Case metadata (description, expected behaviour, target tests, difficulty) and the reference fix
are never passed to the model; only the ``oracle`` provider (harness validation, excluded from
research results) replays the reference.

Persistence: one SQLite database per experiment run (same schema as the service). Trial state
is written before and after every trial, so an interrupted experiment resumes where it stopped;
trials left RUNNING by a crash are executed again (``executions`` counts how often).
"""

from __future__ import annotations

import json
import logging
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.benchmark.config import (
    ORDER_ALGORITHMS,
    ExperimentConfig,
    ModelSpec,
    PlannedTrial,
    expand,
    model_block_check,
    plan_check,
    schedule,
    schedule_sha256,
)
from app.benchmark.model_isolation import (
    MemorySnapshot,
    ModelIsolationError,
    ModelManager,
    OllamaModelManager,
    check_memory,
    memory_snapshot,
    switch_model,
    verify_before_trial,
)
from app.benchmark.connection_probe import probe_connection, unload_model
from app.benchmark.dataset import Benchmark, BenchmarkCase, load_benchmark
from app.benchmark.environment import (
    capture_environment,
    git_state,
    gpu_reading,
    ollama_loaded_memory,
    ollama_models,
)
from app.benchmark.llm_recording import (
    CallLog,
    CallSequence,
    PromptDiagnostics,
    RecordingProvider,
    warm_up,
)
from app.benchmark.memory_guard import GatedTestRunner, MemoryPressureAbort, TrialMemoryMonitor
from app.benchmark.local_runner import LocalPytestRunner
from app.domain.enums import ErrorType, PatchFormat, TrialStatus
from app.domain.models import BenchmarkTrial, ExperimentRun, TrialExecution
from app.domain.testing import ProjectTestRunner, check_runner_health
from app.experiments.runner import run_scenario
from app.experiments.scenarios import Scenario
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    BenchmarkTrialRepository,
    ExperimentRunRepository,
    TrialExecutionRepository,
)
from app.infrastructure.docker.test_runner import DockerRunnerConfig, DockerTestRunner
from app.llm.base import GenerationConfig, LLMProvider
from app.llm.http_provider import build_http_client
from app.llm.ollama_provider import OllamaProvider
from app.services.patching.canonical import render_file_diff
from app.services.patching.models import FileEdit
from app.services.prompt_budget import PromptBudget
from app.services.token_counter import (
    BpeTokenizer,
    TokenCounter,
    TokenizerLoadError,
    resolve_ollama_gguf,
)

logger = logging.getLogger(__name__)

ProviderFactory = Callable[[ModelSpec, int | None], Callable[[], LLMProvider] | None]
DB_NAME = "experiment.db"


class PromptBudgetUnavailableError(RuntimeError):
    """prompt_budget is configured but a model's exact tokenizer is unavailable."""


class ExperimentConfigMismatchError(RuntimeError):
    """Resuming with a different configuration or benchmark than the original run."""


# ------------------------------------------------------------------ scenarios
def oracle_analysis(case: BenchmarkCase) -> dict[str, Any]:
    """Behaves like a confident model: claims support whenever the category is supported.

    The text is deliberately neutral (no case metadata), so nothing from ``case.yaml`` can flow
    into later prompts even in oracle runs."""
    supported = case.meta.category is not ErrorType.UNKNOWN
    neutral = f"Oracle replay ({case.meta.category.value}); see the CI log."
    return {
        "error_category": case.meta.category.value
        if case.meta.category is not ErrorType.UNKNOWN
        else "UNKNOWN",
        "root_cause": neutral,
        "explanation": neutral,
        "affected_files": sorted(case.reference_files) or sorted(case.repo_files)[:1],
        "evidence": [line for line in (case.ci_log or "").splitlines() if line.startswith("E ")][:5]
        or ["see CI log"],
        "proposed_fix": "Fix the failure reported in the CI log.",
        "confidence": 1.0,
        "is_supported": supported,
        "requires_human_review": False,
        "limitations": [],
    }


def oracle_patch(case: BenchmarkCase, fmt: PatchFormat) -> dict[str, Any]:
    category = case.meta.category.value
    files = sorted(case.reference_files)
    if not files:  # no reference fix exists (e.g. defect in the tests): decline explicitly
        return {
            "patch_format": fmt.value,
            "target_files": [],
            "changes": [],
            "rationale": "No safe fix within the allowed files.",
            "related_error_category": category,
            "declined": True,
            "decline_reason": "no reference fix within the patch policy",
        }
    if fmt is PatchFormat.UNIFIED_DIFF:
        changes = [
            {
                "path": p,
                "diff": render_file_diff(FileEdit(p, case.repo_files[p], case.reference_files[p])),
            }
            for p in files
        ]
    else:
        changes = [
            {"path": p, "old_block": case.repo_files[p], "new_block": case.reference_files[p]}
            for p in files
        ]
    return {
        "patch_format": fmt.value,
        "target_files": files,
        "changes": changes,
        "rationale": "Oracle replay (harness validation).",
        "related_error_category": category,
    }


def scenario_for(case: BenchmarkCase, fmt: PatchFormat) -> Scenario:
    """Only ``repo/`` and ``ci.log`` reach the pipeline; analysis/patches are used solely by the
    oracle provider."""
    return Scenario(
        name=case.case_id,
        description=f"benchmark case {case.case_id}",
        files=dict(case.repo_files),
        ci_log=case.ci_log or "",
        analysis=oracle_analysis(case),
        patches=[oracle_patch(case, fmt)],
        rules=[],
        expected_outcome=None,  # type: ignore[arg-type]  # judged by real tests
        expected_attempts=0,
    )


def default_provider_factory(
    base_url: str,
    *,
    connection: str = "per_request",
    clients: dict[str, httpx.Client] | None = None,
) -> ProviderFactory:
    """``connection='persistent'``: providers of one model share one HTTP client from
    ``clients`` (created on first use, closed by the caller), so the TCP connection is set up
    once per execution session instead of once per LLM call."""
    shared = clients if clients is not None else {}

    def factory(spec: ModelSpec, seed: int | None) -> Callable[[], LLMProvider] | None:
        if spec.provider == "oracle":
            return None  # run_scenario's scripted provider replays the scenario (reference)
        config = GenerationConfig(
            temperature=spec.temperature,
            seed=seed,
            max_output_tokens=spec.max_output_tokens,
            timeout_seconds=spec.timeout_seconds,
            num_ctx=spec.num_ctx,
        )
        if connection == "persistent":
            if spec.key not in shared:
                shared[spec.key] = build_http_client(base_url, spec.timeout_seconds)
            client = shared[spec.key]
            return lambda: OllamaProvider(
                base_url=base_url, model=spec.model, config=config, client=client
            )
        return lambda: OllamaProvider(base_url=base_url, model=spec.model, config=config)

    return factory


# ------------------------------------------------------------------ executor
@dataclass(slots=True)
class ExecutionSummary:
    experiment_run_id: str
    directory: Path
    planned: int
    executed_now: int = 0
    status_counts: dict[str, int] = field(default_factory=dict)
    interrupted: bool = False
    # FAZ 7D-1: why the run stopped before the end ("memory_guard" / "model_isolation";
    # FAZ 8C-1A adds "infra_guard")
    stop_reason: str | None = None


class BenchmarkExecutor:
    def __init__(
        self,
        config: ExperimentConfig,
        *,
        output_dir: Path | None = None,
        project_root: Path | None = None,
        runner_factory: Callable[[], ProjectTestRunner] | None = None,
        provider_factory: ProviderFactory | None = None,
        installed_models: Callable[[], dict[str, str]] | None = None,
        resource_probe: Callable[[ModelSpec], tuple[int | None, int | None]] | None = None,
        gpu_probe: Callable[[], tuple[int | None, str]] | None = None,
        connection_probe: Callable[[str], dict[str, Any]] | None = None,
        model_reset: Callable[[ModelSpec], dict[str, Any]] | None = None,
        model_manager: ModelManager | None = None,
        memory_probe: Callable[[], MemorySnapshot | None] = memory_snapshot,
        tokenizer_factory: Callable[[ModelSpec], TokenCounter] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.config = config
        self.output_dir = Path(output_dir or config.output_dir)
        self.project_root = project_root or Path(__file__).resolve().parents[2]
        self._runner_factory = runner_factory or self._default_runner
        self._http_clients: dict[str, httpx.Client] = {}
        self._provider_factory = provider_factory or default_provider_factory(
            config.ollama_url, connection=config.llm_connection, clients=self._http_clients
        )
        self._probe = connection_probe or (lambda url: probe_connection(url))
        self._reset = model_reset or (lambda spec: unload_model(config.ollama_url, spec.model))
        self._sequence = CallSequence()  # all LLM calls of this execution session, in order
        self._session = 1
        self._installed = installed_models or (lambda: ollama_models(config.ollama_url))
        self._resources = resource_probe or (
            lambda spec: (
                ollama_loaded_memory(config.ollama_url, spec.model)
                if spec.provider == "ollama"
                else (None, None)
            )
        )
        self._gpu = gpu_probe or (
            lambda: (r.used_bytes, r.status) if (r := gpu_reading()) else (None, "unavailable")
        )
        self._manager: ModelManager = model_manager or OllamaModelManager(config.ollama_url)
        self._memory_probe = memory_probe
        # prompt-budget-v1: exact tokenizer per model, loaded before the first trial
        self._tokenizer_factory = tokenizer_factory or _ollama_tokenizer
        self._budgets: dict[str, PromptBudget] = {}
        # prompt-diag-v1 (FAZ 8C-2D-1): exact prompt size per call, measurement only
        self._diagnostics: dict[str, PromptDiagnostics] = {}
        self._sleep = sleep
        self._now = now

    def _load_budgets(self) -> None:
        spec = self.config.prompt_budget
        if spec is None:
            return
        for model in self.config.models:
            if model.provider != "ollama" or model.key in self._budgets:
                continue
            try:
                counter = self._tokenizer_factory(model)
            except (TokenizerLoadError, OSError) as exc:
                raise PromptBudgetUnavailableError(
                    f"prompt_budget: no exact tokenizer for {model.key}: {exc}"
                ) from exc
            self._budgets[model.key] = PromptBudget(
                counter, num_ctx=spec.num_ctx, reserve_output=spec.reserve_output
            )

    def _load_diagnostics(self) -> None:
        if not self.config.prompt_diagnostics:
            return
        for model in self.config.models:
            if model.provider != "ollama" or model.key in self._diagnostics:
                continue
            try:
                counter = self._tokenizer_factory(model)
            except (TokenizerLoadError, OSError) as exc:
                raise PromptBudgetUnavailableError(
                    f"prompt_diagnostics: no exact tokenizer for {model.key}: {exc}"
                ) from exc
            assert model.num_ctx is not None  # noqa: S101 - checked by the configuration
            self._diagnostics[model.key] = PromptDiagnostics(
                counter, num_ctx=model.num_ctx, reserve_output=model.max_output_tokens
            )

    def _guard_v2(self) -> bool:
        guard = self.config.memory_guard
        return guard is not None and guard.version == "memory-guard-v2"

    def _default_runner(self) -> ProjectTestRunner:
        if self.config.runner == "local":
            return LocalPytestRunner(timeout_seconds=self.config.test_timeout_seconds)
        return DockerTestRunner(
            DockerRunnerConfig(
                image=self.config.docker_image,
                test_timeout_seconds=self.config.test_timeout_seconds,
            )
        )

    # ------------------------------------------------------------------ setup
    def load(self) -> tuple[Benchmark, list[BenchmarkCase]]:
        root = Path(self.config.benchmark)
        if not root.is_absolute():
            root = self.project_root / root
        benchmark = load_benchmark(root)  # verifies hashes: modified cases are refused
        return benchmark, self.config.cases.select(benchmark.cases)

    def _database(self, directory: Path) -> Database:
        directory.mkdir(parents=True, exist_ok=True)
        database = Database(f"sqlite:///{(directory / DB_NAME).as_posix()}")
        upgrade_database(database.engine)
        return database

    def _start(
        self, database: Database, benchmark: Benchmark, run_id: str, *, resume: bool, planned: int
    ) -> ExperimentRun:
        with database.session() as session:
            repo = ExperimentRunRepository(session)
            existing = repo.get(run_id)
            if existing is not None:
                if not resume:
                    raise ExperimentConfigMismatchError(f"experiment {run_id} exists; use --resume")
                if existing.config_sha256 != self.config.sha256():
                    raise ExperimentConfigMismatchError("configuration changed since the first run")
                if existing.benchmark_sha256 != benchmark.sha256:
                    raise ExperimentConfigMismatchError("benchmark changed since the first run")
                resumes = list((existing.environment or {}).get("resumed_at", []))
                env = dict(existing.environment or {})
                env["resumed_at"] = [*resumes, self._now().isoformat()]
                self._session = len(resumes) + 2  # session 1 = the first execution
                repo.update(run_id, status="running", environment=env, updated_at=self._now())
                current = repo.get(run_id)
                assert current is not None  # noqa: S101
                return current
            if resume:
                raise ExperimentConfigMismatchError(f"no experiment {run_id} to resume")
            commit, dirty = git_state(self.project_root)
            now = self._now()
            return repo.add(
                ExperimentRun(
                    id=run_id,
                    name=self.config.name,
                    config=self.config.identity(),
                    config_sha256=self.config.sha256(),
                    benchmark_name=benchmark.name,
                    benchmark_version=benchmark.version,
                    benchmark_sha256=benchmark.sha256,
                    git_commit=commit,
                    git_dirty=dirty,
                    environment=capture_environment(
                        root=self.project_root,
                        runner=self.config.runner,
                        image=self.config.docker_image,
                        ollama_url=self.config.ollama_url
                        if any(m.provider == "ollama" for m in self.config.models)
                        else None,
                        patch_prompt_version=self.config.patch_prompt_version,
                        system_version=self.config.system_version(),
                    ),
                    status="running",
                    trials_planned=planned,
                    created_at=now,
                    updated_at=now,
                )
            )

    def _record(self, trial: PlannedTrial, run_id: str, digests: dict[str, str]) -> BenchmarkTrial:
        model = trial.model
        installed = model.provider != "ollama" or model.model in digests
        return BenchmarkTrial(
            id=trial.trial_id,
            experiment_run_id=run_id,
            case_id=trial.case.case_id,
            category=trial.case.meta.category.value,
            supported=trial.case.meta.supported,
            model_key=model.key,
            provider=model.provider,
            model=model.model,
            model_digest=digests.get(model.model) or None,
            feedback=trial.feedback,
            max_attempts=trial.max_attempts,
            patch_format=trial.patch_format,
            repetition=trial.repetition,
            seed=trial.seed,
            temperature=model.temperature,
            status=TrialStatus.PENDING if installed else TrialStatus.SKIPPED,
            skip_reason=None if installed else "model_not_installed (never pulled automatically)",
            planned_position=trial.position,
        )

    # ------------------------------------------------------------------ run
    def run(
        self,
        *,
        experiment_run_id: str | None = None,
        resume: bool = False,
        max_trials: int | None = None,
        expected_schedule_sha256: str | None = None,
    ) -> ExecutionSummary:
        """``expected_schedule_sha256``: the frozen plan's identity; a different planned order
        (other configuration, cases, seed or run id) is refused before anything is written."""
        benchmark, cases = self.load()
        run_id = experiment_run_id or (
            f"{self.config.name}-{self._now():%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
        )
        plan = expand(self.config, cases, run_id)
        rows = schedule(plan)
        planned_sha = schedule_sha256(rows)
        if expected_schedule_sha256 is not None and planned_sha != expected_schedule_sha256:
            raise ExperimentConfigMismatchError(
                f"planned order {planned_sha[:12]} differs from the frozen plan "
                f"{expected_schedule_sha256[:12]}"
            )
        self._load_budgets()  # fail closed before anything is written
        self._load_diagnostics()
        directory = self.output_dir / run_id
        database = self._database(directory)
        summary = ExecutionSummary(run_id, directory, planned=len(plan))
        try:
            self._start(database, benchmark, run_id, resume=resume, planned=len(plan))
            (directory / "config.json").write_bytes(
                json.dumps(self.config.model_dump(mode="json"), indent=2).encode()
            )
            # Planned order (identical on every resume: the plan is deterministic).
            (directory / "schedule.json").write_bytes(
                json.dumps(
                    {
                        "order": self.config.order,
                        "algorithm": ORDER_ALGORITHMS[self.config.order],
                        "order_seed": self.config.order_seed,
                        "min_case_gap": self.config.min_case_gap
                        if self.config.order in ("interleaved", "model_blocks")
                        else None,
                        "schedule_sha256": planned_sha,
                        "plan_check": plan_check(plan, self.config, len(cases)),
                        **(
                            {"model_block_check": model_block_check(plan, self.config)}
                            if self.config.order == "model_blocks"
                            else {}
                        ),
                        "trials": rows,
                    },
                    indent=2,
                ).encode()
            )
            needs_ollama = any(m.provider == "ollama" for m in self.config.models)
            if needs_ollama and self.config.connection_probe:
                self._record_probe(database, run_id)
            digests = self._installed() if needs_ollama else {}
            with database.session() as session:
                trials_repo = BenchmarkTrialRepository(session)
                trials_repo.add_missing([self._record(t, run_id, digests) for t in plan])
                # A model installed after a skipped first attempt becomes runnable on resume.
                for t in plan:
                    stored = trials_repo.get(t.trial_id)
                    if stored and stored.status is TrialStatus.SKIPPED and t.model.model in digests:
                        trials_repo.update(
                            t.trial_id,
                            status=TrialStatus.PENDING,
                            skip_reason=None,
                            model_digest=digests[t.model.model],
                        )
            warmed: set[str] = set()
            current_model: str | None = None  # model isolation: the model loaded and verified
            for trial in plan:
                if max_trials is not None and summary.executed_now >= max_trials:
                    summary.interrupted = True
                    break
                with database.session() as session:
                    stored = BenchmarkTrialRepository(session).get(trial.trial_id)
                assert stored is not None  # noqa: S101
                if stored.status not in (TrialStatus.PENDING, TrialStatus.RUNNING):
                    continue
                pre_trial: dict[str, Any] = {}
                # FAZ 8C-1A infrastructure guard: like the memory guard, an unhealthy test
                # infrastructure stops the session before the trial starts (it stays PENDING
                # and --resume continues with the same configuration). No LLM call is made.
                try:
                    guard_runner: ProjectTestRunner | None = self._runner_factory()
                except Exception:  # recorded as a harness error by the trial itself (unchanged)
                    guard_runner = None
                health = check_runner_health(guard_runner) if guard_runner is not None else None
                if health is not None and not health.ok:
                    self._record_event(
                        database,
                        run_id,
                        "infra_guard_stops",
                        trial,
                        check=health.model_dump(mode="json"),
                    )
                    summary.interrupted = True
                    summary.stop_reason = "infra_guard"
                    break
                if self.config.memory_guard is not None:
                    check = check_memory(self.config.memory_guard, self._memory_probe, self._sleep)
                    pre_trial["memory_guard"] = check
                    if not check["ok"]:
                        self._record_event(
                            database, run_id, "memory_guard_stops", trial, check=check
                        )
                        summary.interrupted = True
                        summary.stop_reason = "memory_guard"
                        break
                loaded_now = False
                if self.config.model_isolation:
                    try:
                        if trial.model.key != current_model:
                            self._switch_model(database, run_id, trial)
                            current_model = trial.model.key
                            loaded_now = True
                        if trial.model.provider == "ollama":
                            pre_trial["model_check"] = verify_before_trial(
                                self._manager, trial.model
                            )
                    except ModelIsolationError as exc:
                        self._record_event(
                            database, run_id, "model_isolation_failures", trial, error=str(exc)
                        )
                        summary.interrupted = True
                        summary.stop_reason = "model_isolation"
                        break
                elif trial.model.key not in warmed:
                    warmed.add(trial.model.key)
                    self._warm_up(database, run_id, trial.model)
                    loaded_now = True
                if loaded_now and self._guard_v2():
                    # memory-guard-v2: the same rule again after the model switch / load
                    assert self.config.memory_guard is not None  # noqa: S101
                    check = check_memory(self.config.memory_guard, self._memory_probe, self._sleep)
                    pre_trial["memory_guard_after_model_load"] = check
                    if not check["ok"]:
                        self._record_event(
                            database,
                            run_id,
                            "memory_guard_stops",
                            trial,
                            check=check,
                            phase="after_model_load",
                        )
                        summary.interrupted = True
                        summary.stop_reason = "memory_guard"
                        break
                try:
                    self._execute(database, directory, trial, stored, run_id, pre_trial)
                except MemoryPressureAbort:
                    summary.interrupted = True  # recorded by _execute; trial is PENDING again
                    summary.stop_reason = "memory_guard"
                    break
                summary.executed_now += 1
        except KeyboardInterrupt:
            summary.interrupted = True
            raise
        finally:
            self._finish(database, run_id, summary)
            database.dispose()
            for client in self._http_clients.values():
                client.close()
            self._http_clients.clear()
        return summary

    def _record_probe(self, database: Database, run_id: str) -> None:
        """Connection set-up measurement for this session (no generation request)."""
        try:
            result: dict[str, Any] = self._probe(self.config.ollama_url)
        except Exception as exc:  # a failed probe must never stop the experiment
            result = {"error": f"{type(exc).__name__}: {exc}"[:300]}
        result = {
            "at": self._now().isoformat(),
            "session": self._session,
            "llm_connection": self.config.llm_connection,
            **result,
        }
        with database.session() as session:
            repo = ExperimentRunRepository(session)
            current = repo.get(run_id)
            assert current is not None  # noqa: S101
            env = dict(current.environment or {})
            env["connection_probe"] = [*env.get("connection_probe", []), result]
            repo.update(run_id, environment=env, updated_at=self._now())

    def _warm_up(self, database: Database, run_id: str, model: ModelSpec) -> None:
        """Cold-load the model once per execution session; recorded in the run environment."""
        if not self.config.warmup or model.provider != "ollama":
            return
        factory = self._provider_factory(model, model.seed)
        if factory is None:
            return
        record = warm_up(factory(), now_iso=self._now().isoformat(), sequence=self._sequence)
        self._store_warmup(database, run_id, model, record)

    def _store_warmup(
        self, database: Database, run_id: str, model: ModelSpec, record: dict[str, Any]
    ) -> None:
        with database.session() as session:
            repo = ExperimentRunRepository(session)
            current = repo.get(run_id)
            assert current is not None  # noqa: S101
            env = dict(current.environment or {})
            warmups = dict(env.get("warmup") or {})
            warmups[model.key] = [*warmups.get(model.key, []), record]
            env["warmup"] = warmups
            repo.update(run_id, environment=env, updated_at=self._now())

    def _append_env(self, database: Database, run_id: str, key: str, item: dict[str, Any]) -> None:
        with database.session() as session:
            repo = ExperimentRunRepository(session)
            current = repo.get(run_id)
            assert current is not None  # noqa: S101
            env = dict(current.environment or {})
            env[key] = [*env.get(key, []), item]
            repo.update(run_id, environment=env, updated_at=self._now())

    def _record_event(
        self, database: Database, run_id: str, key: str, trial: PlannedTrial, **details: Any
    ) -> None:
        self._append_env(
            database,
            run_id,
            key,
            {
                "at": self._now().isoformat(),
                "session": self._session,
                "position": trial.position,
                "block": trial.block,
                "model_key": trial.model.key,
                **details,
            },
        )

    def _switch_model(self, database: Database, run_id: str, trial: PlannedTrial) -> None:
        """Model isolation at a model change / session start (see ``model_isolation``)."""
        model = trial.model
        if model.provider != "ollama":
            event: dict[str, Any] = {
                "model_key": model.key,
                "provider": model.provider,
                "isolation": "not_applicable",
            }
        else:
            factory = self._provider_factory(model, model.seed)
            assert factory is not None  # noqa: S101 - ollama models always have a provider

            def warm() -> dict[str, Any]:
                record = warm_up(
                    factory(), now_iso=self._now().isoformat(), sequence=self._sequence
                )
                self._sequence.reset()  # a fresh load: no prompt cache from the previous model
                return record

            event = switch_model(
                self._manager,
                model,
                warm_up=warm,
                memory_probe=self._memory_probe,
                gpu_probe=self._gpu,
            )
            self._store_warmup(database, run_id, model, event["warmup"])
        self._record_event(database, run_id, "model_switches", trial, **event)

    def _execute(
        self,
        database: Database,
        directory: Path,
        trial: PlannedTrial,
        stored: BenchmarkTrial,
        run_id: str,
        pre_trial: dict[str, Any] | None = None,
    ) -> None:
        reset: dict[str, Any] | None = None
        if self.config.llm_reset == "unload_before_trial" and trial.model.provider == "ollama":
            reset = self._reset(trial.model)  # cold model: no prompt cache from earlier trials
            self._sequence.reset()
        started = time.monotonic()
        started_at = self._now()
        execution_id = uuid.uuid4().hex
        with database.session() as session:
            BenchmarkTrialRepository(session).update(
                trial.trial_id,
                status=TrialStatus.RUNNING,
                started_at=started_at,
                executions=stored.executions + 1,
            )
            executions = TrialExecutionRepository(session)
            executions.add(
                TrialExecution(
                    id=execution_id,
                    experiment_run_id=run_id,
                    trial_id=trial.trial_id,
                    sequence=executions.next_sequence(run_id),
                    planned_position=trial.position,
                    session=self._session,
                    status="RUNNING",
                    started_at=started_at,
                )
            )
        values: dict[str, Any]
        factory = self._provider_factory(trial.model, trial.seed)
        calls = CallLog()
        monitor: TrialMemoryMonitor | None = None
        if self._guard_v2():
            assert self.config.memory_guard is not None  # noqa: S101
            monitor = TrialMemoryMonitor(
                self.config.memory_guard, self._memory_probe, sleep=self._sleep
            )
            monitor.start()
        diagnostics = self._diagnostics.get(trial.model.key)
        gate = monitor.gate if monitor is not None else None
        recorded: Callable[[], LLMProvider] | None = None
        if factory is not None:
            inner = factory

            def recorded() -> LLMProvider:
                return RecordingProvider(
                    inner(), calls, self._sequence, diagnostics=diagnostics, gate=gate
                )

        try:
            runner = self._runner_factory()  # inside: a failing runner is a recorded harness error
            if monitor is not None:
                runner = GatedTestRunner(runner, monitor)
            result = run_scenario(
                scenario_for(trial.case, trial.patch_format),
                workdir=directory / "runs",
                database=database,
                test_runner=runner,
                provider_factory=recorded,
                experiment_id=run_id,
                max_attempts=trial.max_attempts,
                patch_format=trial.patch_format,
                repository=f"bench/{trial.case.case_id}",
                workflow_run_id=secrets.randbelow(2**40) + 1,
                expected_commit=trial.case.commit_sha,
                patch_prompt_version=self.config.patch_prompt_version,
                context_builder_version=self.config.context_builder,
                retry_feedback=trial.retry_feedback,
                retry_notice_version=self.config.retry_notice,
                context_max_tokens=self.config.context_max_tokens,
                prompt_budget=self._budgets.get(trial.model.key),
                analysis_prompt_version=self.config.analysis_prompt_version,
                patch_apply_policy=self.config.patch_apply_policy,
                patch_marker_escape=self.config.patch_marker_escape,
                analysis_validation=self.config.analysis_validation,
            )
            memory, vram = self._resources(trial.model)
            gpu_used, gpu_status = self._gpu()
            outcome = result.outcome
            values = {
                "status": TrialStatus.COMPLETED,
                "run_id": result.run_id,
                "run_status": result.status.value,
                "outcome": outcome.outcome.value if outcome else None,
                "failure_reason": (result.failure_reason or "")[:1000] or None,
                "attempts_used": outcome.attempts_used if outcome else len(result.attempt_outcomes),
                "llm_memory_bytes": memory,
                "llm_vram_bytes": vram,
                "gpu_memory_used_bytes": gpu_used,
                "gpu_status": gpu_status,
                "error": None,
            }
        except KeyboardInterrupt:
            if monitor is not None:
                monitor.stop()
            with database.session() as session:
                BenchmarkTrialRepository(session).update(trial.trial_id, status=TrialStatus.PENDING)
                TrialExecutionRepository(session).finish(
                    execution_id, status="INTERRUPTED", finished_at=self._now()
                )
            raise
        except MemoryPressureAbort as abort:
            # memory-guard-v2: the partial execution is never a result. The trial goes back to
            # PENDING (``--resume`` re-runs it from the start); what happened is recorded.
            assert monitor is not None  # noqa: S101 - only raised by the v2 gates
            monitor.stop()
            with database.session() as session:
                BenchmarkTrialRepository(session).update(trial.trial_id, status=TrialStatus.PENDING)
                TrialExecutionRepository(session).finish(
                    execution_id, status="ABORTED_MEMORY", finished_at=self._now()
                )
            self._record_event(
                database,
                run_id,
                "memory_guard_aborts",
                trial,
                phase=abort.phase,
                check=abort.check,
                execution_id=execution_id,
                memory_monitor=monitor.summary(),
                llm_calls_before_abort=calls.summary(),
            )
            raise
        except Exception as exc:
            logger.exception("benchmark trial failed", extra={"trial": trial.trial_id})
            values = {"status": TrialStatus.ERROR, "error": f"{type(exc).__name__}: {exc}"[:1000]}
        finally:
            if monitor is not None:
                monitor.stop()
        values.update(
            finished_at=self._now(),
            duration_ms=round((time.monotonic() - started) * 1000),
            llm_metrics=(
                {
                    **calls.summary(),
                    **({"reset": reset} if reset else {}),
                    **({"pre_trial": pre_trial} if pre_trial else {}),
                    **({"memory_monitor": monitor.summary()} if monitor is not None else {}),
                }
            )
            if factory is not None
            else None,
        )
        with database.session() as session:
            BenchmarkTrialRepository(session).update(trial.trial_id, **values)
            TrialExecutionRepository(session).finish(
                execution_id,
                status=values["status"].value,
                finished_at=values["finished_at"],
                run_id=values.get("run_id"),
            )

    def _finish(self, database: Database, run_id: str, summary: ExecutionSummary) -> None:
        with database.session() as session:
            trials = BenchmarkTrialRepository(session).list_for_experiment(run_id)
            counts: dict[str, int] = {}
            for t in trials:
                counts[t.status.value] = counts.get(t.status.value, 0) + 1
            summary.status_counts = counts
            open_trials = counts.get("PENDING", 0) + counts.get("RUNNING", 0)
            repo = ExperimentRunRepository(session)
            if repo.get(run_id) is not None:
                repo.update(
                    run_id,
                    status="completed" if open_trials == 0 else "interrupted",
                    updated_at=self._now(),
                    finished_at=self._now() if open_trials == 0 else None,
                )


_TOKENIZERS: dict[str, BpeTokenizer] = {}


def _ollama_tokenizer(model: ModelSpec) -> TokenCounter:
    """Exact tokenizer from the model's installed Ollama GGUF (read-only, never downloaded),
    verified against the configured model digest."""
    blob = resolve_ollama_gguf(model.model, expected_digest=model.digest)
    key = str(blob)
    if key not in _TOKENIZERS:
        _TOKENIZERS[key] = BpeTokenizer.from_gguf(blob)
    return _TOKENIZERS[key]
