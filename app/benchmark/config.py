"""Experiment configuration (YAML or JSON) and the experiment matrix.

The matrix is models x feedback conditions x patch formats x repetitions x cases. Every
combination uses the same case snapshots (commit verified), CI logs and test environment.
The configuration hash identifies the experiment: a resumed run must use the identical
configuration. ``output_dir`` is excluded from the hash (where results go does not change what
is measured).

Fields added after FAZ 7A (``POST_V1_DEFAULTS``) are left out of the hash *while they hold
their default*, and each default reproduces the FAZ 7A behaviour. Existing configurations
therefore keep their hash (and their recorded experiments stay resumable/comparable); any
non-default value, e.g. ``context_builder: v2``, yields a new hash and a new experiment.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.benchmark.dataset import BenchmarkCase
from app.domain.enums import ErrorType, PatchFormat
from app.services.context_builder import ContextBuilderVersion

FEEDBACK_ATTEMPTS = {"single": 1, "feedback": 3}
# Field -> default that reproduces FAZ 7A; omitted from the identity while at that default.
POST_V1_DEFAULTS: dict[str, Any] = {"context_builder": "v1", "warmup": False}
CLASSIFIER_VERSION = "v1"  # the log classifier is unchanged since FAZ 7A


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
    feedback: list[Literal["single", "feedback"]] = Field(default=["feedback"], min_length=1)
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

    @model_validator(mode="after")
    def _checks(self) -> ExperimentConfig:
        keys = [m.key for m in self.models]
        if len(keys) != len(set(keys)):
            raise ValueError("model keys must be unique")
        for name, values in (("feedback", self.feedback), ("patch_formats", self.patch_formats)):
            if len(values) != len(set(values)):
                raise ValueError(f"duplicate entries in {name}")
        if self.runner == "local" and any(m.provider != "oracle" for m in self.models):
            # The local runner has no isolation: model-generated code must run in Docker.
            raise ValueError("runner 'local' is only allowed with oracle models (trusted code)")
        return self

    def identity(self) -> dict[str, Any]:
        data = self.model_dump(mode="json", exclude={"output_dir"})
        for name, default in POST_V1_DEFAULTS.items():
            if data.get(name) == default:
                del data[name]
        return data

    def system_version(self) -> dict[str, str]:
        """Versions of the evaluated system's components that experiments may vary."""
        return {
            "context_builder": self.context_builder,
            "classifier": CLASSIFIER_VERSION,
            "patch_prompt": self.patch_prompt_version,
        }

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
    feedback: str
    max_attempts: int
    patch_format: PatchFormat
    repetition: int
    seed: int | None


def trial_id(
    experiment_run_id: str, model: str, feedback: str, fmt: str, rep: int, case_id: str
) -> str:
    raw = f"{experiment_run_id}|{model}|{feedback}|{fmt}|{rep}|{case_id}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def expand(
    config: ExperimentConfig, cases: list[BenchmarkCase], experiment_run_id: str
) -> list[PlannedTrial]:
    """Deterministic order: model -> feedback -> format -> repetition -> case."""
    trials: list[PlannedTrial] = []
    for model in config.models:
        for feedback in config.feedback:
            for fmt in config.patch_formats:
                for rep in range(config.repetitions):
                    seed = model.seed
                    if seed is not None and config.seed_strategy == "per_repetition":
                        seed += rep
                    for case in cases:
                        trials.append(
                            PlannedTrial(
                                trial_id=trial_id(
                                    experiment_run_id,
                                    model.key,
                                    feedback,
                                    fmt.value,
                                    rep,
                                    case.case_id,
                                ),
                                case=case,
                                model=model,
                                feedback=feedback,
                                max_attempts=FEEDBACK_ATTEMPTS[feedback],
                                patch_format=fmt,
                                repetition=rep,
                                seed=seed,
                            )
                        )
    return trials


def matrix_size(config: ExperimentConfig, n_cases: int) -> int:
    return (
        len(config.models)
        * len(config.feedback)
        * len(config.patch_formats)
        * config.repetitions
        * n_cases
    )
