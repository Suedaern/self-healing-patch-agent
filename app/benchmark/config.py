"""Experiment configuration (YAML or JSON) and the experiment matrix.

The matrix is models x repair strategies x patch formats x repetitions x cases. Every
combination uses the same case snapshots (commit verified), CI logs and test environment.
The configuration hash identifies the experiment: a resumed run must use the identical
configuration. ``output_dir`` is excluded from the hash (where results go does not change what
is measured).

Fields added after FAZ 7A (``POST_V1_DEFAULTS``) are left out of the hash *while they hold
their default*, and each default reproduces the FAZ 7A behaviour. Existing configurations
therefore keep their hash (and their recorded experiments stay resumable/comparable); any
non-default value, e.g. ``context_builder: v2``, yields a new hash and a new experiment.

Repair strategies (field ``feedback`` for compatibility; see ``STRATEGIES``):

* ``single`` - one patch attempt;
* ``retry_no_feedback`` - up to 3 attempts; from attempt 2 the model only gets the fixed,
  versioned neutral notice (``retry_notice``), never the earlier patch, outcome or test output;
* ``retry_with_feedback`` - up to 3 attempts with the ``patch-v2`` test feedback;
* ``feedback`` - the FAZ 7A/7B name of ``retry_with_feedback`` (identical behaviour, kept so
  recorded configurations keep their hash). Both names in one experiment are rejected.

Order (``order``): ``blocked`` (FAZ 7A: model -> strategy -> format -> repetition -> case) or
``counterbalanced``: per model and repetition, the (case) blocks are shuffled with
``order_seed`` and inside every block all conditions run back to back in a permutation drawn
from an equally balanced pool, so each condition is equally often first, second, ...
"""

from __future__ import annotations

import hashlib
import itertools
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agents.retry_notice import (
    DEFAULT_RETRY_NOTICE,
    RetryNoticeNotFoundError,
    load_retry_notice,
)
from app.benchmark.dataset import BenchmarkCase
from app.domain.enums import ErrorType, PatchFormat
from app.services.context_builder import ContextBuilderVersion
from app.services.patch_diagnostics import DIAGNOSTICS_VERSION
from app.services.repair_controller import RetryFeedback
from app.services.repair_feedback import FEEDBACK_RENDER_VERSION

Strategy = Literal["single", "feedback", "retry_no_feedback", "retry_with_feedback"]
# strategy -> (patch attempt budget, what the model receives about earlier attempts)
STRATEGIES: dict[str, tuple[int, RetryFeedback]] = {
    "single": (1, "none"),
    "feedback": (3, "test_feedback"),
    "retry_no_feedback": (3, "neutral_notice"),
    "retry_with_feedback": (3, "test_feedback"),
}
FEEDBACK_ATTEMPTS = {name: budget for name, (budget, _) in STRATEGIES.items()}
# Field -> default that reproduces FAZ 7A; omitted from the identity while at that default.
POST_V1_DEFAULTS: dict[str, Any] = {
    "context_builder": "v1",
    "warmup": False,
    "order": "blocked",
    "llm_connection": "per_request",
    "connection_probe": False,
    "llm_reset": "none",
}
# Only meaningful together with another setting; omitted from the identity otherwise.
DEPENDENT_FIELDS: dict[str, Any] = {
    "order_seed": lambda c: c.order != "blocked",
    "min_case_gap": lambda c: c.order == "interleaved",
    "retry_notice": lambda c: "retry_no_feedback" in c.feedback,
}
CLASSIFIER_VERSION = "v1"  # the log classifier is unchanged since FAZ 7A
# Algorithm label per order mode; bump if the corresponding function ever changes.
ORDER_ALGORITHMS = {
    "blocked": "blocked",
    "counterbalanced": "counterbalanced-v1",
    "interleaved": "interleaved-v1",
}
ORDER_ALGORITHM = ORDER_ALGORITHMS["counterbalanced"]  # FAZ 7C-0 name, kept for imports
SEGMENTS = ("early", "middle", "late")


class ModelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    # "oracle" replays the reference fix: validates the harness, never a research condition.
    provider: Literal["ollama", "oracle"]
    model: str = Field(min_length=1, max_length=200)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    seed: int | None = 42
    num_ctx: int | None = Field(default=None, ge=512, le=1_048_576)
    max_output_tokens: int = Field(default=2048, ge=128, le=65_536)
    timeout_seconds: float = Field(default=600, gt=0, le=7200)


class CaseSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ids: list[str] | None = None
    categories: list[ErrorType] | None = None
    include_unsupported: bool = True
    limit: int | None = Field(default=None, ge=1)

    def select(self, cases: list[BenchmarkCase]) -> list[BenchmarkCase]:
        chosen = sorted(cases, key=lambda c: c.case_id)
        if self.ids is not None:
            known = {c.case_id for c in chosen}
            if missing := sorted(set(self.ids) - known):
                raise ValueError(f"unknown case ids: {', '.join(missing)}")
            chosen = [c for c in chosen if c.case_id in set(self.ids)]
        if self.categories is not None:
            chosen = [c for c in chosen if c.meta.category in self.categories]
        if not self.include_unsupported:
            chosen = [c for c in chosen if c.meta.supported]
        return chosen[: self.limit] if self.limit else chosen


class ExperimentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    description: str = ""
    benchmark: str = "benchmark/v1"
    cases: CaseSelection = Field(default_factory=CaseSelection)
    models: list[ModelSpec] = Field(min_length=1)
    feedback: list[Strategy] = Field(default=["feedback"], min_length=1)
    patch_formats: list[PatchFormat] = Field(default=[PatchFormat.BLOCK_REPLACEMENT], min_length=1)
    repetitions: int = Field(default=1, ge=1, le=20)
    # per_repetition: seed + repetition index, so repetitions sample the model's variance.
    seed_strategy: Literal["fixed", "per_repetition"] = "per_repetition"
    runner: Literal["docker", "local"] = "docker"
    docker_image: str = "self-healing-test-runner:py3.13"
    test_timeout_seconds: int = Field(default=120, ge=5, le=3600)
    ollama_url: str = "http://localhost:11434"
    patch_prompt_version: str = "patch-v2"
    output_dir: str = "data/benchmarks"
    # System version of the repository context selection (see app/services/context_builder.py).
    context_builder: ContextBuilderVersion = "v1"
    # One unmeasured request per Ollama model before its first trial (cold load recorded).
    warmup: bool = False
    # Execution order of the trials (see module docstring) and the seed of counterbalancing.
    order: Literal["blocked", "counterbalanced", "interleaved"] = "blocked"
    order_seed: int = Field(default=20261116, ge=0)
    # interleaved: at least this many other trials between two trials of the same case, so a
    # case's analysis prompt is never sent again right after itself (prompt-cache state).
    min_case_gap: int = Field(default=3, ge=1, le=20)
    # Pre-registered neutral notice of retry_no_feedback (app/agents/retry_notices/).
    retry_notice: str = DEFAULT_RETRY_NOTICE
    # per_request: a new HTTP connection per LLM call (FAZ 7A/7B); persistent: one reused
    # connection per model for the whole execution session.
    llm_connection: Literal["per_request", "persistent"] = "per_request"
    # Measure HTTP connection set-up to the LLM endpoint (GET /api/version, no generation)
    # at the start of every execution session; recorded in the run environment.
    connection_probe: bool = False
    # unload_before_trial: unload the Ollama model (keep_alive=0) before every trial, so each
    # trial starts from the same cold model state (no prompt cache carried between trials).
    llm_reset: Literal["none", "unload_before_trial"] = "none"

    @model_validator(mode="after")
    def _checks(self) -> ExperimentConfig:
        keys = [m.key for m in self.models]
        if len(keys) != len(set(keys)):
            raise ValueError("model keys must be unique")
        for name, values in (("feedback", self.feedback), ("patch_formats", self.patch_formats)):
            if len(values) != len(set(values)):
                raise ValueError(f"duplicate entries in {name}")
        if {"feedback", "retry_with_feedback"} <= set(self.feedback):
            raise ValueError("'feedback' and 'retry_with_feedback' are the same strategy")
        if "retry_no_feedback" in self.feedback:
            try:
                load_retry_notice(self.retry_notice)  # unknown versions fail at load time
            except RetryNoticeNotFoundError as exc:
                raise ValueError(str(exc)) from exc
        if self.runner == "local" and any(m.provider != "oracle" for m in self.models):
            # The local runner has no isolation: model-generated code must run in Docker.
            raise ValueError("runner 'local' is only allowed with oracle models (trusted code)")
        return self

    def identity(self) -> dict[str, Any]:
        data = self.model_dump(mode="json", exclude={"output_dir"})
        for name, default in POST_V1_DEFAULTS.items():
            if data.get(name) == default:
                del data[name]
        for name, relevant in DEPENDENT_FIELDS.items():
            if not relevant(self):
                del data[name]
        return data

    def system_version(self) -> dict[str, str]:
        """Versions of the evaluated system's components that experiments may vary."""
        version = {
            "context_builder": self.context_builder,
            "classifier": CLASSIFIER_VERSION,
            "patch_prompt": self.patch_prompt_version,
        }
        if any(STRATEGIES[s][1] == "test_feedback" for s in self.feedback):
            version["attempt_feedback"] = FEEDBACK_RENDER_VERSION
        if "retry_no_feedback" in self.feedback:
            notice = load_retry_notice(self.retry_notice)
            version["retry_notice"] = notice.version
            version["retry_notice_sha256"] = notice.sha256
        version["patch_diagnostics"] = DIAGNOSTICS_VERSION
        return version

    def sha256(self) -> str:
        payload = json.dumps(self.identity(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()


def load_config(path: str | Path) -> ExperimentConfig:
    path = Path(path)
    text = path.read_bytes().decode("utf-8")
    data = json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
    return ExperimentConfig.model_validate(data)


@dataclass(frozen=True, slots=True)
class PlannedTrial:
    trial_id: str
    case: BenchmarkCase
    model: ModelSpec
    feedback: str  # repair strategy (see STRATEGIES)
    max_attempts: int
    patch_format: PatchFormat
    repetition: int
    seed: int | None
    retry_feedback: RetryFeedback = "test_feedback"
    position: int = 0  # 0-based position in the planned execution order


def trial_id(
    experiment_run_id: str, model: str, feedback: str, fmt: str, rep: int, case_id: str
) -> str:
    raw = f"{experiment_run_id}|{model}|{feedback}|{fmt}|{rep}|{case_id}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _matrix(
    config: ExperimentConfig, cases: list[BenchmarkCase], experiment_run_id: str
) -> list[PlannedTrial]:
    """All trials in the FAZ 7A order: model -> strategy -> format -> repetition -> case."""
    trials: list[PlannedTrial] = []
    for model in config.models:
        for strategy in config.feedback:
            budget, retry_feedback = STRATEGIES[strategy]
            for fmt in config.patch_formats:
                for rep in range(config.repetitions):
                    seed = model.seed
                    if seed is not None and config.seed_strategy == "per_repetition":
                        seed += rep  # the same seed for every strategy: paired conditions
                    for case in cases:
                        trials.append(
                            PlannedTrial(
                                trial_id=trial_id(
                                    experiment_run_id,
                                    model.key,
                                    strategy,
                                    fmt.value,
                                    rep,
                                    case.case_id,
                                ),
                                case=case,
                                model=model,
                                feedback=strategy,
                                max_attempts=budget,
                                patch_format=fmt,
                                repetition=rep,
                                seed=seed,
                                retry_feedback=retry_feedback,
                            )
                        )
    return trials


def _counterbalanced(config: ExperimentConfig, trials: list[PlannedTrial]) -> list[PlannedTrial]:
    """Shuffle (case) blocks per model and repetition; balanced condition order per block.

    Repetitions stay sequential (repetition 0 of every case before repetition 1), so a partial
    run still has complete, balanced repetitions. The permutation pool holds every ordering of
    the conditions equally often (+-1), shuffled with the same seeded generator.
    """
    rng = random.Random(config.order_seed)  # noqa: S311 - experimental design, not security
    conditions = [(s, f) for s in config.feedback for f in config.patch_formats]
    k = len(conditions)
    perms = list(itertools.permutations(range(k)))
    # Leftover blocks (len(blocks) % k!) get rotating cyclic orders (Latin-square rows), so
    # positions balance exactly once the leftovers of all repetitions add up to k.
    cyclic = [tuple((i + s) % k for i in range(k)) for s in range(k)]
    by_block: dict[tuple[str, int, str], dict[tuple[str, PatchFormat], PlannedTrial]] = {}
    for t in trials:
        key = (t.model.key, t.repetition, t.case.case_id)
        by_block.setdefault(key, {})[(t.feedback, t.patch_format)] = t
    ordered: list[PlannedTrial] = []
    for model in config.models:
        shift = 0
        for rep in range(config.repetitions):
            blocks = [b for b in by_block if b[0] == model.key and b[1] == rep]
            rng.shuffle(blocks)
            full, rest = divmod(len(blocks), len(perms))
            pool = perms * full + [cyclic[(shift + j) % k] for j in range(rest)]
            shift += rest
            rng.shuffle(pool)
            for block, perm in zip(blocks, pool, strict=True):
                ordered += [by_block[block][conditions[i]] for i in perm]
    return ordered


def _interleaved(config: ExperimentConfig, trials: list[PlannedTrial]) -> list[PlannedTrial]:
    """``interleaved-v1``: strategies and repetitions mixed over the whole run, no case twice in
    a row (at least ``min_case_gap`` other trials in between), each strategy balanced over the
    early / middle / late third.

    1. Per model, every case gets a segment offset from a balanced, shuffled pool; the trial of
       condition ``c`` and repetition ``r`` goes to segment ``(c + r + offset) % 3``. With 3
       conditions x 3 repetitions this is a Latin square per case: each segment holds every
       condition and every repetition of a case exactly once, so each strategy has exactly
       n_cases trials per segment.
    2. Each segment is ordered by seeded random choice under the gap constraint (also across
       segment boundaries); a dead end restarts the segment with the next random draw.
    Deterministic for (configuration, order_seed); ``ValueError`` if the gap is infeasible.
    """
    rng = random.Random(config.order_seed)  # noqa: S311 - experimental design, not security
    conditions = [(s, f) for s in config.feedback for f in config.patch_formats]
    index: dict[tuple[str, PatchFormat], int] = {c: i for i, c in enumerate(conditions)}
    n_segments = len(SEGMENTS)
    gap = config.min_case_gap
    ordered: list[PlannedTrial] = []
    for model in config.models:
        members = [t for t in trials if t.model.key == model.key]
        cases = sorted({t.case.case_id for t in members})
        offsets = [i % n_segments for i in range(len(cases))]
        rng.shuffle(offsets)
        offset = dict(zip(cases, offsets, strict=True))
        segments: list[list[PlannedTrial]] = [[] for _ in range(n_segments)]
        for t in members:
            c = index[(t.feedback, t.patch_format)]
            segments[(c + t.repetition + offset[t.case.case_id]) % n_segments].append(t)
        for segment in segments:
            segment.sort(key=lambda t: (t.case.case_id, t.feedback, t.repetition))
            for _attempt in range(1000):
                pool = list(segment)
                rng.shuffle(pool)
                placed: list[PlannedTrial] = []
                recent = [t.case.case_id for t in ordered[-gap:]]
                while pool:
                    choice = next((t for t in pool if t.case.case_id not in recent), None)
                    if choice is None:
                        break
                    pool.remove(choice)
                    placed.append(choice)
                    recent = [*recent, choice.case.case_id][-gap:]
                if not pool:
                    ordered += placed
                    break
            else:
                raise ValueError(f"min_case_gap={gap} is infeasible for this matrix")
    return ordered


def expand(
    config: ExperimentConfig, cases: list[BenchmarkCase], experiment_run_id: str
) -> list[PlannedTrial]:
    """The planned trials in execution order (deterministic for a configuration)."""
    trials = _matrix(config, cases, experiment_run_id)
    if config.order == "counterbalanced":
        trials = _counterbalanced(config, trials)
    elif config.order == "interleaved":
        trials = _interleaved(config, trials)
    return [
        PlannedTrial(
            trial_id=t.trial_id,
            case=t.case,
            model=t.model,
            feedback=t.feedback,
            max_attempts=t.max_attempts,
            patch_format=t.patch_format,
            repetition=t.repetition,
            seed=t.seed,
            retry_feedback=t.retry_feedback,
            position=i,
        )
        for i, t in enumerate(trials)
    ]


def order_balance(plan: list[PlannedTrial]) -> dict[str, dict[str, int]]:
    """How often each strategy holds each position within its (model, repetition, case) block
    (counterbalancing check; with ``blocked`` order every block has a single condition)."""
    blocks: dict[tuple[str, int, str], list[PlannedTrial]] = {}
    for t in plan:
        blocks.setdefault((t.model.key, t.repetition, t.case.case_id), []).append(t)
    counts: dict[str, dict[str, int]] = {}
    for members in blocks.values():
        members.sort(key=lambda t: t.position)
        positions = {t.trial_id: i for i, t in enumerate(members)}
        for t in members:
            slot = counts.setdefault(f"{t.feedback}/{t.patch_format.value}", {})
            key = str(positions[t.trial_id])
            slot[key] = slot.get(key, 0) + 1
    return {k: dict(sorted(v.items())) for k, v in sorted(counts.items())}


def segment_of(position: int, total: int) -> str:
    """early / middle / late third of the planned order."""
    return SEGMENTS[min(len(SEGMENTS) - 1, len(SEGMENTS) * position // max(1, total))]


def position_balance(plan: list[PlannedTrial]) -> dict[str, dict[str, int]]:
    """Trials per strategy in the early / middle / late third of the whole planned order."""
    counts: dict[str, dict[str, int]] = {}
    for t in plan:
        slot = counts.setdefault(f"{t.feedback}/{t.patch_format.value}", dict.fromkeys(SEGMENTS, 0))
        slot[segment_of(t.position, len(plan))] += 1
    return dict(sorted(counts.items()))


def case_gaps(plan: list[PlannedTrial]) -> list[int | None]:
    """Per trial: other trials since the previous trial of the same case (None = first)."""
    last: dict[str, int] = {}
    gaps: list[int | None] = []
    for t in plan:
        previous = last.get(t.case.case_id)
        gaps.append(None if previous is None else t.position - previous - 1)
        last[t.case.case_id] = t.position
    return gaps


def plan_check(plan: list[PlannedTrial], config: ExperimentConfig, n_cases: int) -> dict[str, Any]:
    """Completeness checks of a plan: every (model, strategy, format, repetition, case) exactly
    once, positions 0..n-1, smallest same-case gap."""
    keys = [
        (t.model.key, t.feedback, t.patch_format.value, t.repetition, t.case.case_id) for t in plan
    ]
    gaps = [g for g in case_gaps(plan) if g is not None]
    return {
        "planned": len(plan),
        "expected": matrix_size(config, n_cases),
        "unique_combinations": len(set(keys)),
        "unique_trial_ids": len({t.trial_id for t in plan}),
        "positions_contiguous": [t.position for t in plan] == list(range(len(plan))),
        "min_case_gap": min(gaps) if gaps else None,
        "adjacent_same_case": sum(1 for g in gaps if g == 0),
    }


def schedule(plan: list[PlannedTrial]) -> list[dict[str, Any]]:
    """The planned order as plain rows (archived as ``schedule.json``)."""
    gaps = case_gaps(plan)
    return [
        {
            "position": t.position,
            "trial_id": t.trial_id,
            "model_key": t.model.key,
            "strategy": t.feedback,
            "patch_format": t.patch_format.value,
            "repetition": t.repetition,
            "case_id": t.case.case_id,
            "seed": t.seed,
            "max_attempts": t.max_attempts,
            "retry_feedback": t.retry_feedback,
            "segment": segment_of(t.position, len(plan)),
            "case_gap": gaps[i],
        }
        for i, t in enumerate(plan)
    ]


def schedule_sha256(rows: list[dict[str, Any]]) -> str:
    """Identity of a planned order (frozen before a main experiment, checked at start)."""
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def matrix_size(config: ExperimentConfig, n_cases: int) -> int:
    return (
        len(config.models)
        * len(config.feedback)
        * len(config.patch_formats)
        * config.repetitions
        * n_cases
    )
