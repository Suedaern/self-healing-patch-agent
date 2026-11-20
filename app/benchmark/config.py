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
``interleaved`` (FAZ 7C-1.5) and ``model_blocks`` (FAZ 7D-1, model comparison): see the
functions ``_interleaved`` and ``_model_blocks``.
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
from app.agents.prompts import PromptNotFoundError, load_prompts
from app.agents.analysis_agent import VALIDATION_POLICIES
from app.services.prompt_budget import PROMPT_BUDGET_VERSION
from app.services.verification import VERIFICATION_POLICY

PROMPT_DIAGNOSTICS_VERSION = "prompt-diag-v1"  # used by app/benchmark/llm_recording.py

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
    "model_isolation": False,
    "memory_guard": None,
    # FAZ 8C-1C (SHPA-v2-B/C); at these defaults earlier configurations keep their hash
    "context_max_tokens": 6000,
    "prompt_budget": None,
    "analysis_prompt_version": "analysis-v1",
    "patch_apply_policy": "exact-v1",
    # FAZ 8C-2D-1 (SHPA-v2 r3 components and measurements); defaults = earlier behaviour
    "patch_marker_escape": "zwsp-v1",
    "prompt_diagnostics": False,
    "analysis_validation": None,
}
# memory_guard sub-fields added in FAZ 8C-2D-1: omitted from the identity at their default, so
# configurations with a memory-guard-v1 guard keep their hash.
MEMORY_GUARD_V2_DEFAULTS: dict[str, Any] = {
    "version": "memory-guard-v1",
    "monitor_seconds": 2.0,
    "cancel_after_seconds": 15.0,
}
# Only meaningful together with another setting; omitted from the identity otherwise.
DEPENDENT_FIELDS: dict[str, Any] = {
    "order_seed": lambda c: c.order != "blocked",
    "min_case_gap": lambda c: c.order in ("interleaved", "model_blocks"),
    "retry_notice": lambda c: "retry_no_feedback" in c.feedback,
}
CLASSIFIER_VERSION = "v1"  # the log classifier is unchanged since FAZ 7A
# Algorithm label per order mode; bump if the corresponding function ever changes.
ORDER_ALGORITHMS = {
    "blocked": "blocked",
    "counterbalanced": "counterbalanced-v1",
    "interleaved": "interleaved-v1",
    "model_blocks": "model-blocks-v1",
}
ORDER_ALGORITHM = ORDER_ALGORITHMS["counterbalanced"]  # FAZ 7C-0 name, kept for imports
SEGMENTS = ("early", "middle", "late")
# model-blocks-v1: block k runs model MODEL_BLOCK_PATTERN[k] (index into ``models``):
# A B B A A B. Each model runs once early, once in the middle and once late (ABBA-style
# counterbalancing; NOT randomised, so time effects are reduced but not removed).
MODEL_BLOCK_PATTERN = (0, 1, 1, 0, 0, 1)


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
    # Expected Ollama digest (FAZ 7D-1). With ``model_isolation`` the executor refuses to start a
    # trial unless the installed and the loaded model have exactly this digest.
    digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class MemoryGuard(BaseModel):
    """Pre-registered stop rule against memory pressure (FAZ 7D-1).

    Before every trial the available physical memory is read. Below ``min_available_mib`` it is
    re-read every ``recheck_seconds`` up to ``rechecks`` times; if it never recovers, no further
    trial is started (the experiment stops cleanly and stays resumable). A running trial is
    never interrupted. Thresholds are part of the configuration hash: changing them during an
    experiment is refused on resume."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_available_mib: int = Field(ge=64, le=1_048_576)
    recheck_seconds: float = Field(default=15.0, ge=0, le=600)
    rechecks: int = Field(default=4, ge=0, le=100)
    # FAZ 8C-2D-1 memory-guard-v2 (``app/benchmark/memory_guard.py``): the same rule is also
    # applied after a model switch/load and before every LLM call and test run of a trial; a
    # background monitor samples every ``monitor_seconds`` during the trial and a running
    # Docker test is cancelled after ``cancel_after_seconds`` of continuous pressure. A stopped
    # trial is aborted (never recorded as a result) and stays resumable.
    version: Literal["memory-guard-v1", "memory-guard-v2"] = "memory-guard-v1"
    monitor_seconds: float = Field(default=2.0, gt=0, le=60)
    cancel_after_seconds: float = Field(default=15.0, ge=0, le=3600)


class PromptBudgetSpec(BaseModel):
    """Full-prompt token budget (prompt-budget-v1, FAZ 8C-1C).

    Every request must satisfy: exact prompt tokens <= num_ctx - reserve_output. The exact
    tokenizer is read (read-only) from each model's locally installed Ollama GGUF blob; if it
    cannot be found or verified against the model digest, the experiment does not start."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    num_ctx: int = Field(default=8192, ge=512, le=8192)
    reserve_output: int = Field(default=2048, ge=0, le=8192)
    tokenizer: Literal["ollama-model-gguf"] = "ollama-model-gguf"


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
    order: Literal["blocked", "counterbalanced", "interleaved", "model_blocks"] = "blocked"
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
    # FAZ 7D-1: at every model change (and at the start of each execution session) unload all
    # loaded Ollama models, verify, load the next model, verify name + digest; before every trial
    # check that no other model is loaded. A violation stops the experiment before the trial.
    model_isolation: bool = False
    memory_guard: MemoryGuard | None = None
    # FAZ 8C-1C: repository-context budget (ContextBuilder max_tokens), full-prompt budget,
    # analysis prompt (analysis-v2 also selects analysis-validation-v2) and block apply policy.
    context_max_tokens: int = Field(default=6000, ge=500, le=500_000)
    prompt_budget: PromptBudgetSpec | None = None
    analysis_prompt_version: str = "analysis-v1"
    patch_apply_policy: Literal["exact-v1", "safe-v2"] = "exact-v1"
    # FAZ 8C-2D-1: prompt-marker escaping of the patch prompt (zwsp-v1 = unchanged behaviour,
    # reversible-v2 = patching/marker_escape.py), exact prompt-size diagnostics per LLM call
    # (measurement only, prompt-diag-v1) and an explicit analysis validation version
    # (None = derived from the analysis prompt, as before; analysis-validation-v3 needs
    # analysis-v2).
    patch_marker_escape: Literal["zwsp-v1", "reversible-v2"] = "zwsp-v1"
    prompt_diagnostics: bool = False
    analysis_validation: Literal["analysis-validation-v3"] | None = None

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
        try:
            load_prompts(self.analysis_prompt_version)
        except PromptNotFoundError as exc:
            raise ValueError(str(exc)) from exc
        if self.prompt_budget is not None:
            budget = self.prompt_budget
            if budget.num_ctx <= budget.reserve_output:
                raise ValueError("prompt_budget.num_ctx must exceed reserve_output")
            for model in self.models:
                if model.provider != "ollama":
                    continue
                if model.num_ctx != budget.num_ctx:
                    raise ValueError(
                        f"model {model.key}: num_ctx must equal prompt_budget.num_ctx "
                        f"({budget.num_ctx})"
                    )
                if model.max_output_tokens > budget.reserve_output:
                    raise ValueError(
                        f"model {model.key}: max_output_tokens exceeds prompt_budget.reserve_output"
                    )
                if model.digest is None:
                    raise ValueError(
                        f"model {model.key}: prompt_budget needs the model digest (tokenizer check)"
                    )
        if self.analysis_validation is not None and self.analysis_prompt_version != "analysis-v2":
            raise ValueError(f"{self.analysis_validation} requires analysis_prompt_version analysis-v2")
        if self.prompt_diagnostics:
            for model in self.models:
                if model.provider == "ollama" and (model.digest is None or model.num_ctx is None):
                    raise ValueError(
                        f"model {model.key}: prompt_diagnostics needs the model digest "
                        "(tokenizer) and num_ctx"
                    )
        if self.runner == "local" and any(m.provider != "oracle" for m in self.models):
            # The local runner has no isolation: model-generated code must run in Docker.
            raise ValueError("runner 'local' is only allowed with oracle models (trusted code)")
        if self.order == "model_blocks":
            conditions = len(self.feedback) * len(self.patch_formats)
            per_model = MODEL_BLOCK_PATTERN.count(0)
            if len(self.models) != 2 or conditions != 1 or self.repetitions != per_model:
                raise ValueError(
                    "order 'model_blocks' needs exactly 2 models, 1 strategy x 1 patch format and "
                    f"{per_model} repetitions (one block per model and repetition)"
                )
        return self

    def identity(self) -> dict[str, Any]:
        data = self.model_dump(mode="json", exclude={"output_dir"})
        for model in data["models"]:
            if model.get("digest") is None:  # FAZ 7D-1 field; earlier configurations unchanged
                model.pop("digest", None)
        for name, default in POST_V1_DEFAULTS.items():
            if data.get(name) == default:
                del data[name]
        guard = data.get("memory_guard")
        if isinstance(guard, dict):
            for name, default in MEMORY_GUARD_V2_DEFAULTS.items():
                if guard.get(name) == default:
                    del guard[name]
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
        version["verification"] = VERIFICATION_POLICY  # FAZ 8C-1A fail-closed verification
        # FAZ 8C-1C components (recorded always; defaults reproduce the earlier behaviour)
        version["analysis_prompt"] = self.analysis_prompt_version
        version["analysis_validation"] = self.analysis_validation or VALIDATION_POLICIES.get(
            self.analysis_prompt_version, "analysis-validation-v1"
        )
        version["patch_apply"] = self.patch_apply_policy
        version["prompt_budget"] = PROMPT_BUDGET_VERSION if self.prompt_budget else "off"
        if self.context_max_tokens != 6000:
            version["context_max_tokens"] = str(self.context_max_tokens)
        if self.context_builder == "v3":  # FAZ 8C-1B: pin the v3 limits as well
            from app.services.context_builder_v3 import settings_digest

            version["context_builder_settings"] = settings_digest()
        if self.context_builder == "v4":  # FAZ 8C-2D-1: v3 limits + condensed views
            from app.services.context_builder_v3 import settings_digest_v4

            version["context_builder_settings"] = settings_digest_v4()
        # FAZ 8C-2D-1 entries appear only when used, so earlier system versions stay identical
        if self.patch_marker_escape != "zwsp-v1":
            version["patch_marker_escape"] = self.patch_marker_escape
        if self.prompt_diagnostics:
            version["prompt_diagnostics"] = PROMPT_DIAGNOSTICS_VERSION
        if self.memory_guard is not None and self.memory_guard.version != "memory-guard-v1":
            version["memory_guard"] = self.memory_guard.version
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
    block: int | None = None  # model-blocks-v1: 0-based block index (None for other orders)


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


def _model_blocks(config: ExperimentConfig, trials: list[PlannedTrial]) -> list[PlannedTrial]:
    """``model-blocks-v1`` (FAZ 7D-1): six blocks A B B A A B (``MODEL_BLOCK_PATTERN``).

    * Block k runs model ``models[MODEL_BLOCK_PATTERN[k]]``; the j-th block of a model holds that
      model's repetition j, i.e. all cases exactly once. So every (model, case, repetition) is in
      exactly one block and each model has one early, one middle and one late block.
    * Inside a block the case order is drawn with the seeded generator (``order_seed``) under the
      ``min_case_gap`` constraint, which also holds across block boundaries.
    * Two blocks of the same model never have the identical case order (redrawn if so; the
      previous block of the same model is compared, also when another model's block lies in
      between).

    The block pattern itself is fixed, not randomised. Deterministic for (configuration, seed);
    ``ValueError`` if the gap is infeasible.
    """
    rng = random.Random(config.order_seed)  # noqa: S311 - experimental design, not security
    gap = config.min_case_gap
    by_model_rep: dict[tuple[str, int], list[PlannedTrial]] = {}
    for t in trials:
        by_model_rep.setdefault((t.model.key, t.repetition), []).append(t)
    seen: dict[str, int] = {}
    last_order: dict[str, list[str]] = {}
    ordered: list[PlannedTrial] = []
    for block, model_index in enumerate(MODEL_BLOCK_PATTERN):
        model = config.models[model_index]
        rep = seen.get(model.key, 0)
        seen[model.key] = rep + 1
        members = sorted(by_model_rep[(model.key, rep)], key=lambda t: t.case.case_id)
        for _attempt in range(1000):
            pool = list(members)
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
            order = [t.case.case_id for t in placed]
            if pool or (len(order) > 1 and order == last_order.get(model.key)):
                continue
            last_order[model.key] = order
            ordered += [_with_block(t, block) for t in placed]
            break
        else:
            raise ValueError(f"min_case_gap={gap} is infeasible for this matrix")
    return ordered


def _with_block(t: PlannedTrial, block: int) -> PlannedTrial:
    return PlannedTrial(
        trial_id=t.trial_id,
        case=t.case,
        model=t.model,
        feedback=t.feedback,
        max_attempts=t.max_attempts,
        patch_format=t.patch_format,
        repetition=t.repetition,
        seed=t.seed,
        retry_feedback=t.retry_feedback,
        position=t.position,
        block=block,
    )


def model_block_check(plan: list[PlannedTrial], config: ExperimentConfig) -> dict[str, Any]:
    """Checks of a model-blocks-v1 plan (empty dict for other orders)."""
    if config.order != "model_blocks":
        return {}
    blocks: dict[int, list[PlannedTrial]] = {}
    for t in plan:
        blocks.setdefault(t.block if t.block is not None else -1, []).append(t)
    keys = [m.key for m in config.models]
    sequence = [keys[i] for i in MODEL_BLOCK_PATTERN]
    runs = [t.block for t in plan]
    contiguous = all(a is not None and b is not None and a <= b for a, b in itertools.pairwise(runs))
    orders: dict[str, list[list[str]]] = {}
    for index in sorted(blocks):
        orders.setdefault(blocks[index][0].model.key, []).append(
            [t.case.case_id for t in blocks[index]]
        )
    return {
        "pattern": [sequence[i] for i in range(len(sequence))],
        "blocks": len(blocks),
        "block_models": [blocks[i][0].model.key for i in sorted(blocks)],
        "pattern_matches": [blocks[i][0].model.key for i in sorted(blocks)] == sequence,
        "single_model_per_block": all(len({t.model.key for t in b}) == 1 for b in blocks.values()),
        "single_repetition_per_block": all(len({t.repetition for t in b}) == 1 for b in blocks.values()),
        "cases_per_block": sorted({len({t.case.case_id for t in b}) for b in blocks.values()}),
        "blocks_contiguous": contiguous,
        "repeated_case_order_within_model": any(
            a == b for o in orders.values() for a, b in itertools.pairwise(o)
        ),
        "unique_case_repetitions_per_model": {
            k: len({(t.case.case_id, t.repetition) for t in plan if t.model.key == k})
            for k in keys
        },
    }


def expand(
    config: ExperimentConfig, cases: list[BenchmarkCase], experiment_run_id: str
) -> list[PlannedTrial]:
    """The planned trials in execution order (deterministic for a configuration)."""
    trials = _matrix(config, cases, experiment_run_id)
    if config.order == "counterbalanced":
        trials = _counterbalanced(config, trials)
    elif config.order == "interleaved":
        trials = _interleaved(config, trials)
    elif config.order == "model_blocks":
        trials = _model_blocks(config, trials)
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
            block=t.block,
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
            # model-blocks-v1 only, so the rows (and hashes) of earlier plans are unchanged
            **({"block": t.block} if t.block is not None else {}),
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
