"""FAZ 7C-0: strategy configuration, counterbalanced order, taxonomy, statistics, recording."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.agents.retry_notice import RetryNoticeNotFoundError, load_retry_notice
from app.benchmark.config import (
    STRATEGIES,
    ExperimentConfig,
    expand,
    load_config,
    order_balance,
    schedule,
)
from app.benchmark.connection_probe import probe_connection, resolved_addresses
from app.benchmark.dataset import load_benchmark
from app.benchmark.executor import default_provider_factory
from app.benchmark.llm_recording import CallLog, CallRecord, RecordingProvider, request_sha256
from app.benchmark.metrics import TrialRow
from app.benchmark.stats import mcnemar_exact, sign_flip_test
from app.benchmark.strategy_analysis import analyse_strategies, nondeterminism, strategy_of
from app.benchmark.taxonomy import (
    STRICT_DENOMINATOR,
    attempt_code,
    attempt_codes,
    family,
    trial_code,
)
from app.domain.enums import (
    AnalysisOutcome,
    PatchFormat,
    PatchOutcome,
    RepairOutcomeKind,
    TrialStatus,
)
from app.domain.models import AnalysisRecord, BenchmarkTrial, PatchRecord, RepairOutcome, TestRecord
from app.domain.testing import RepairVerdict, TestKind, TestRunStatus
from app.llm.base import ChatMessage, GenerationConfig, LLMRequest, LLMResponse
from app.llm.ollama_provider import OllamaProvider

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "experiments" / "configs"
NOW = datetime(2026, 11, 16, tzinfo=UTC)
MODEL = {"key": "m", "provider": "ollama", "model": "qwen2.5:3b-instruct-q4_K_M"}


def _config(**overrides: Any) -> ExperimentConfig:
    data: dict[str, Any] = {
        "name": "s",
        "models": [MODEL],
        "feedback": ["single", "retry_no_feedback", "retry_with_feedback"],
        "cases": {"include_unsupported": False},
    }
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


@pytest.fixture(scope="module")
def cases() -> list[Any]:
    benchmark = load_benchmark(ROOT / "benchmark" / "v1")
    return [c for c in benchmark.cases if c.meta.supported]


# ------------------------------------------------------------------ configuration
def test_strategy_budgets_and_feedback_modes() -> None:
    assert STRATEGIES == {
        "single": (1, "none"),
        "feedback": (3, "test_feedback"),
        "retry_no_feedback": (3, "neutral_notice"),
        "retry_with_feedback": (3, "test_feedback"),
    }


def test_archived_configurations_keep_their_hash() -> None:
    # Recorded in experiments/archive/*/PROVENANCE.md
    assert load_config(CONFIGS / "feedback-ablation-v2.yaml").sha256() == (
        "1bdc58b327455b0134837e6ae903f56f4f92060921a736df03120c0bee9b842e"
    )
    assert load_config(CONFIGS / "smoke-llm.yaml").sha256().startswith("1d9c1c63")


def test_feedback_and_retry_with_feedback_are_the_same_strategy() -> None:
    with pytest.raises(ValidationError, match="same strategy"):
        _config(feedback=["feedback", "retry_with_feedback"])


def test_unknown_retry_notice_is_rejected() -> None:
    with pytest.raises(ValidationError, match="unknown retry notice"):
        _config(retry_notice="retry-neutral-v99")
    with pytest.raises(RetryNoticeNotFoundError, match="invalid"):
        load_retry_notice("../etc")


def test_dependent_fields_only_enter_the_identity_when_relevant() -> None:
    plain = _config(feedback=["single"])
    assert "order_seed" not in plain.identity()
    assert "retry_notice" not in plain.identity()
    assert "order" not in plain.identity()
    balanced = _config(order="counterbalanced")
    identity = balanced.identity()
    assert identity["order"] == "counterbalanced"
    assert identity["order_seed"] == 20261116
    assert identity["retry_notice"] == "retry-neutral-v1"
    assert balanced.sha256() != _config(order="counterbalanced", order_seed=1).sha256()
    assert _config(llm_connection="persistent").identity()["llm_connection"] == "persistent"


def test_system_version_names_notice_and_its_hash() -> None:
    version = _config().system_version()
    notice = load_retry_notice()
    assert version["retry_notice"] == "retry-neutral-v1"
    assert version["retry_notice_sha256"] == notice.sha256
    assert version["attempt_feedback"] == "attempt-feedback-v1"
    assert "retry_notice" not in _config(feedback=["single"]).system_version()


def test_retry_notice_depends_only_on_attempt_counters() -> None:
    notice = load_retry_notice()
    text = notice.render(attempt_number=2, max_attempts=3)
    assert "attempt 2 of 3; 1 remaining after this one" in text
    assert "$" not in text
    assert notice.render(attempt_number=3, max_attempts=3).count("0 remaining") == 1


# ------------------------------------------------------------------ order
def test_blocked_order_is_unchanged(cases: list[Any]) -> None:
    plan = expand(_config(), cases, "x")
    assert [t.position for t in plan] == list(range(len(plan)))
    assert [t.feedback for t in plan[:49]] == ["single"] * 49
    assert plan[49].feedback == "retry_no_feedback"
    assert plan[49].retry_feedback == "neutral_notice"
    assert plan[0].max_attempts == 1
    assert plan[49].max_attempts == 3


def test_counterbalanced_order_is_balanced_reproducible_and_complete(cases: list[Any]) -> None:
    config = _config(order="counterbalanced", repetitions=3)
    plan = expand(config, cases, "x")
    blocked = expand(_config(repetitions=3), cases, "x")
    assert len(plan) == 441
    assert {t.trial_id for t in plan} == {t.trial_id for t in blocked}
    assert [t.trial_id for t in expand(config, cases, "x")] == [t.trial_id for t in plan]
    other = expand(_config(order="counterbalanced", repetitions=3, order_seed=7), cases, "x")
    assert [t.trial_id for t in other] != [t.trial_id for t in plan]
    # repetitions run one after another; each (case) block is contiguous
    assert [t.repetition for t in plan] == sorted(t.repetition for t in plan)
    for start in range(0, len(plan), 3):
        block = plan[start : start + 3]
        assert len({(t.case.case_id, t.repetition) for t in block}) == 1
        assert {t.feedback for t in block} == set(config.feedback)
        assert len({t.seed for t in block}) == 1  # paired: same seed for every strategy
    balance = order_balance(plan)
    assert all(v == {"0": 49, "1": 49, "2": 49} for v in balance.values())
    rows = schedule(plan)
    assert rows[0]["position"] == 0
    assert rows[-1]["position"] == 440
    assert {r["seed"] for r in rows} == {42, 43, 44}


# ------------------------------------------------------------------ statistics
@pytest.mark.parametrize(("b", "c"), [(3, 0), (5, 2), (0, 0), (7, 7)])
def test_sign_flip_equals_exact_mcnemar_for_binary_single_repetition(b: int, c: int) -> None:
    p_value, method = sign_flip_test([1.0] * b + [-1.0] * c + [0.0] * 4)
    assert method == "exact"
    assert p_value == pytest.approx(mcnemar_exact(b, c))


def test_sign_flip_monte_carlo_above_the_exact_limit() -> None:
    p_value, method = sign_flip_test([1.0] * 25, exact_limit=20, iterations=2000)
    assert method == "monte_carlo"
    assert p_value < 0.01
    fractional, _ = sign_flip_test([1 / 3, -2 / 3, 1.0])
    assert 0 < fractional <= 1


# ------------------------------------------------------------------ taxonomy
def _patch(outcome: PatchOutcome, code: str | None = None, number: int = 1) -> PatchRecord:
    return PatchRecord(
        id=f"p{number}",
        run_id="r",
        created_at=NOW,
        patch_format=PatchFormat.BLOCK_REPLACEMENT,
        attempt_number=number,
        outcome=outcome,
        rejection_code=code,
    )


def _test(
    verdict: RepairVerdict, status: TestRunStatus = TestRunStatus.FAILED, patch: str = "p1"
) -> TestRecord:
    return TestRecord(
        id=f"t-{patch}",
        run_id="r",
        patch_record_id=patch,
        created_at=NOW,
        kind=TestKind.PATCHED,
        status=status,
        verdict=verdict,
    )


@pytest.mark.parametrize(
    ("patch", "test", "expected"),
    [
        (_patch(PatchOutcome.REJECTED, "model_declined"), None, "model_declined_patch"),
        (
            _patch(PatchOutcome.SCHEMA_INVALID, "llm_invalid_patch_output"),
            None,
            "schema_invalid_patch",
        ),
        (_patch(PatchOutcome.REJECTED, "test_file_forbidden"), None, "invalid_patch"),
        (_patch(PatchOutcome.REJECTED, "duplicate_patch"), None, "invalid_patch"),
        (_patch(PatchOutcome.REJECTED, "no_op_change"), None, "invalid_patch"),
        (_patch(PatchOutcome.POST_APPLY_REJECTED, "post_apply_violation"), None, "invalid_patch"),
        (_patch(PatchOutcome.REJECTED, "block_not_found"), None, "patch_apply_failed"),
        (_patch(PatchOutcome.REJECTED, "block_ambiguous"), None, "patch_apply_failed"),
        (_patch(PatchOutcome.APPLY_FAILED, "git_apply_failed"), None, "patch_apply_failed"),
        (_patch(PatchOutcome.PROVIDER_ERROR, "llm_output_truncated"), None, "output_truncated"),
        (_patch(PatchOutcome.PROVIDER_ERROR, "llm_timeout"), None, "llm_timeout"),
        (_patch(PatchOutcome.PROVIDER_ERROR, "llm_server_error"), None, "provider_error"),
        (_patch(PatchOutcome.WORKSPACE_ERROR, "git_failed"), None, "infra_error"),
        (_patch(PatchOutcome.CANCELLED), None, "cancelled"),
        (
            _patch(PatchOutcome.APPLIED),
            _test(RepairVerdict.VERIFIED, TestRunStatus.PASSED),
            "verified",
        ),
        (
            _patch(PatchOutcome.APPLIED),
            _test(RepairVerdict.PASSED_UNVERIFIED_BASELINE, TestRunStatus.PASSED),
            "passed_unverified_baseline",
        ),
        (_patch(PatchOutcome.APPLIED), _test(RepairVerdict.TESTS_FAILED), "test_failure"),
        (_patch(PatchOutcome.APPLIED), _test(RepairVerdict.REGRESSION), "test_failure"),
        (
            _patch(PatchOutcome.APPLIED),
            _test(RepairVerdict.TESTS_FAILED, TestRunStatus.INSTALL_FAILED),
            "patched_install_failed",
        ),
        (
            _patch(PatchOutcome.APPLIED),
            _test(RepairVerdict.TESTS_FAILED, TestRunStatus.TIMEOUT),
            "test_timeout",
        ),
        (
            _patch(PatchOutcome.APPLIED),
            _test(RepairVerdict.INFRA_ERROR, TestRunStatus.INFRA_ERROR),
            "infra_error",
        ),
        (_patch(PatchOutcome.APPLIED), None, "infra_error"),
    ],
)
def test_attempt_codes(patch: PatchRecord, test: TestRecord | None, expected: str) -> None:
    assert attempt_code(patch, test) == expected
    assert family(expected) != "other"


def _trial(status: TrialStatus = TrialStatus.COMPLETED) -> BenchmarkTrial:
    return BenchmarkTrial(
        id="t",
        experiment_run_id="e",
        case_id="c",
        category="NAME_ERROR",
        supported=True,
        model_key="m",
        provider="ollama",
        model="m",
        feedback="retry_no_feedback",
        max_attempts=3,
        patch_format=PatchFormat.BLOCK_REPLACEMENT,
        repetition=0,
        status=status,
    )


def _outcome(kind: RepairOutcomeKind) -> RepairOutcome:
    return RepairOutcome(id="o", run_id="r", created_at=NOW, outcome=kind, max_attempts=3)


def _analysis(outcome: AnalysisOutcome, code: str | None = None) -> AnalysisRecord:
    return AnalysisRecord.model_validate(
        {
            "id": "a",
            "run_id": "r",
            "created_at": NOW,
            "outcome": outcome,
            "error_code": code,
            "classifier_category": "NAME_ERROR",
        }
    )


def test_trial_codes_cover_every_stage() -> None:
    assert trial_code(_trial(TrialStatus.SKIPPED), None, [], []) == "skipped"
    assert trial_code(_trial(TrialStatus.ERROR), None, [], []) == "harness_error"
    assert trial_code(_trial(TrialStatus.PENDING), None, [], []) == "not_run"
    completed = _trial()
    assert trial_code(completed, None, [], []) == "infra_error"
    for outcome, expected in [
        (AnalysisOutcome.UNSUPPORTED_BY_MODEL, "model_declined_analysis"),
        (AnalysisOutcome.UNSUPPORTED_BY_CLASSIFIER, "unsupported_by_classifier"),
        (AnalysisOutcome.INVALID_OUTPUT, "schema_invalid_analysis"),
        (AnalysisOutcome.CANCELLED, "cancelled"),
        (AnalysisOutcome.SUCCESS, "infra_error"),
    ]:
        assert trial_code(completed, None, [_analysis(outcome)], []) == expected
    assert (
        trial_code(completed, None, [_analysis(AnalysisOutcome.PROVIDER_ERROR, "llm_timeout")], [])
        == "llm_timeout"
    )
    k = RepairOutcomeKind
    assert (
        trial_code(completed, _outcome(k.VERIFIED), [], ["invalid_patch", "verified"]) == "verified"
    )
    assert trial_code(completed, _outcome(k.PASSED_UNVERIFIED_BASELINE), [], []) == (
        "passed_unverified_baseline"
    )
    assert trial_code(completed, _outcome(k.MODEL_DECLINED), [], []) == "model_declined_patch"
    assert trial_code(completed, _outcome(k.NOT_REPRODUCED), [], []) == "not_reproduced"
    assert trial_code(completed, _outcome(k.CANCELLED), [], []) == "cancelled"
    assert trial_code(completed, _outcome(k.INFRA_ERROR), [], []) == "infra_error"
    failed = _outcome(k.FAILED_MAX_ATTEMPTS)
    assert trial_code(completed, failed, [], ["invalid_patch", "patch_apply_failed"]) == (
        "patch_apply_failed"
    )
    assert trial_code(completed, failed, [], []) == "infra_error"
    provider = _outcome(k.PROVIDER_ERROR)
    assert trial_code(completed, provider, [], ["test_failure", "output_truncated"]) == (
        "output_truncated"
    )
    assert trial_code(completed, provider, [], [], {"errors": {"llm_timeout": 1}}) == "llm_timeout"
    assert trial_code(completed, provider, [], []) == "provider_error"
    assert "verified" in STRICT_DENOMINATOR
    assert "provider_error" not in STRICT_DENOMINATOR


def test_attempt_codes_follow_attempt_order_and_link_tests() -> None:
    patches = [
        _patch(PatchOutcome.APPLIED, number=2),
        _patch(PatchOutcome.REJECTED, "block_not_found"),
    ]
    tests = [_test(RepairVerdict.TESTS_FAILED, patch="p2")]
    assert attempt_codes(patches, tests) == ["patch_apply_failed", "test_failure"]


# ------------------------------------------------------------------ strategy analysis
def _row(case: str, strategy: str, rep: int, success: bool, **extra: Any) -> TrialRow:
    values: dict[str, Any] = {
        "trial_id": f"{case}-{strategy}-{rep}",
        "case_id": case,
        "category": "NAME_ERROR" if case < "c3" else "SYNTAX_ERROR",
        "supported": True,
        "model_key": "m",
        "model": "m",
        "model_digest": None,
        "feedback": strategy,
        "max_attempts": 1 if strategy == "single" else 3,
        "patch_format": "block_replacement",
        "repetition": rep,
        "seed": 42 + rep,
        "status": "COMPLETED",
        "outcome_class": "VERIFIED" if success else "FAILED_MAX_ATTEMPTS",
        "success": success,
        "first_attempt_success": success and strategy == "single",
        "attempts_used": 1 if success else (1 if strategy == "single" else 3),
        "attempts_to_success": 1 if success else None,
        "run_id": "r",
        "trial_ms": 30_000 if strategy == "single" else 45_000,
        "total_repair_ms": None,
        "llm_calls": 2 if strategy == "single" else 4,
        "input_tokens": 3000,
        "output_tokens": 500,
        "outcome_code": "verified" if success else "patch_apply_failed",
        "attempt_codes": "verified" if success else "patch_apply_failed",
        "strict_eligible": True,
        "planned_position": None,
    }
    values.update(extra)
    return TrialRow(**values)


def test_analysis_uses_cases_as_units_and_preregistered_families() -> None:
    rows = []
    for case in ("c1", "c2", "c3", "c4"):
        for rep in (0, 1):
            rows.append(_row(case, "single", rep, case == "c1"))
            rows.append(_row(case, "retry_no_feedback", rep, case in ("c1", "c2") and rep == 0))
            rows.append(_row(case, "retry_with_feedback", rep, case in ("c1", "c2", "c3")))
    rows.append(_row("c5", "single", 0, False, status="SKIPPED"))
    result = analyse_strategies(rows)
    assert result["strategies"] == ["single", "retry_no_feedback", "retry_with_feedback"]
    assert result["repetitions"] == 2
    assert not result["single_repetition_warning"]
    assert [c["contrast"] for c in result["primary"]] == [
        "retry_no_feedback - single",
        "retry_with_feedback - retry_no_feedback",
    ]
    extra = result["primary"][0]["success"]
    assert extra["cases"] == 4  # cases, not 8 (case, repetition) units
    # c1: 1.0 -> 0.5 (worse), c2: 0.0 -> 0.5 (better), c3/c4 unchanged
    assert extra["difference"] == pytest.approx(0.0)
    assert extra["cases_b_better"] == ["c2"]
    assert extra["cases_a_better"] == ["c1"]
    assert extra["p_value"] == 1.0
    content = result["primary"][1]["success"]
    # c1 +0.5, c2 +0.5, c3 +1.0, c4 0
    assert content["difference"] == pytest.approx(0.5)
    assert content["p_value_holm"] >= content["p_value"]
    assert result["secondary"][0]["contrast"] == "retry_with_feedback - single"
    assert result["case_rates"]["retry_no_feedback"]["c2"]["rate"] == 0.5
    assert result["summary"]["single"]["trials"] == 8
    assert result["not_executed"] == [
        {"trial_id": "c5-single-0", "case_id": "c5", "strategy": "single", "status": "SKIPPED"}
    ]
    assert result["primary"][0]["trial_ms"]["difference"] == pytest.approx(15_000)
    assert {c["category"] for c in result["by_category"]} == {"NAME_ERROR", "SYNTAX_ERROR"}
    assert result["order_effects"] == {"available": False}


def test_legacy_feedback_name_is_analysed_as_retry_with_feedback() -> None:
    row = _row("c1", "feedback", 0, True)
    assert strategy_of(row) == "retry_with_feedback"
    result = analyse_strategies([row, _row("c1", "single", 0, False)])
    assert result["secondary"][0]["success"]["difference"] == 1.0
    assert result["primary"] == []  # retry_no_feedback absent: nothing invented


def test_order_effects_use_planned_positions() -> None:
    rows = [_row(f"c{i}", "single", 0, i % 2 == 0, planned_position=i) for i in range(6)]
    effects = analyse_strategies(rows)["order_effects"]
    assert effects["available"]
    assert set(effects["success_by_third"]["single"]) == {"early", "middle", "late"}


def test_nondeterminism_counts_identical_inputs_with_different_outputs() -> None:
    rows = [_row("c1", "single", 0, True), _row("c1", "retry_no_feedback", 0, True)]
    calls: dict[str, list[dict[str, Any]]] = {
        rows[0].trial_id: [
            {"input_sha256": "a", "output_sha256": "x"},
            {"input_sha256": "b", "output_sha256": "y"},
        ],
        rows[1].trial_id: [
            {"input_sha256": "a", "output_sha256": "z"},  # same input, different output
            {"input_sha256": "b", "output_sha256": "y"},
            {"latency_ms": 5},  # recorded before FAZ 7C-0: no hashes
        ],
    }
    result = nondeterminism(rows, calls)
    assert result["inputs_seen_more_than_once"] == 2
    assert result["inputs_with_differing_outputs"] == 1
    assert result["share_differing"] == 0.5
    assert result["calls_without_hashes"] == 1


# ------------------------------------------------------------------ recording / connection
class _Echo:
    name = "fake"
    model = "m"

    def __init__(self, config: GenerationConfig, total: int | None = 900) -> None:
        self.config = config
        self._total = total

    def generate(self, request: LLMRequest) -> LLMResponse:
        timings = {"total": self._total} if self._total is not None else None
        return LLMResponse(
            text='{"ok": 1}',
            provider="fake",
            model="m",
            latency_ms=1000,
            provider_timings_ms=timings,
        )

    def close(self) -> None:
        return None


def test_call_records_hash_inputs_and_split_client_overhead() -> None:
    request = LLMRequest(messages=[ChatMessage(role="user", content="hi")])
    seed42, seed43 = GenerationConfig(seed=42), GenerationConfig(seed=43)
    assert request_sha256(request, seed42, "m") == request_sha256(request, seed42, "m")
    assert request_sha256(request, seed42, "m") != request_sha256(request, seed43, "m")
    assert request_sha256(request, seed42, "m") == request_sha256(
        request, replace_timeout(seed42), "m"
    )
    log = CallLog()
    RecordingProvider(_Echo(seed42), log).generate(request)
    call = log.calls[0]
    assert call.input_sha256 == request_sha256(request, seed42, "m")
    assert call.output_sha256
    assert call.started_at
    assert call.client_overhead_ms == 100
    assert log.summary()["client_overhead_ms"] == 100
    RecordingProvider(_Echo(seed42, total=None), log).generate(request)
    assert log.summary()["client_overhead_ms"] is None  # no partial sums
    assert CallRecord(latency_ms=None).client_overhead_ms is None


def replace_timeout(config: GenerationConfig) -> GenerationConfig:
    return config.model_copy(update={"timeout_seconds": 999.0})


def test_persistent_connection_shares_one_client_per_model() -> None:
    from app.benchmark.config import ModelSpec

    clients: dict[str, httpx.Client] = {}
    factory = default_provider_factory(
        "http://127.0.0.1:11434", connection="persistent", clients=clients
    )
    spec = ModelSpec.model_validate(MODEL)
    make = factory(spec, 42)
    assert make is not None
    first, second = make(), factory(spec, 43)()  # type: ignore[misc]
    assert isinstance(first, OllamaProvider)
    assert isinstance(second, OllamaProvider)
    assert first._client is second._client is clients["m"]
    first.close()
    assert not clients["m"].is_closed  # the shared client outlives one provider
    per_request = default_provider_factory("http://127.0.0.1:11434")(spec, 42)
    assert per_request is not None
    own = per_request()
    assert isinstance(own, OllamaProvider)
    own.close()
    assert own._client.is_closed
    clients["m"].close()


def test_connection_probe_measures_fresh_and_reused_connections() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/version"
        return httpx.Response(200, json={"version": "0.0"})

    ticks = iter(range(0, 10_000, 2))
    result = probe_connection(
        "http://127.0.0.1:11434",
        samples=3,
        transport_factory=lambda: httpx.MockTransport(handler),
        clock=lambda: next(ticks) / 1000,
    )
    assert result["fresh_connection_ms"]["n"] == 3
    assert result["reused_connection_ms"]["n"] == 3
    assert result["reused_first_request_ms"] is not None
    assert result["resolved_addresses"] == ["127.0.0.1"]
    assert result["errors"] == []

    failing = probe_connection(
        "http://127.0.0.1:11434",
        samples=1,
        transport_factory=lambda: httpx.MockTransport(lambda r: httpx.Response(503)),
    )
    assert failing["errors"] == ["HTTP 503", "HTTP 503", "HTTP 503"]
    assert failing["fresh_connection_ms"]["median"] is None
    assert resolved_addresses("not a url") == []


def test_cgroup_counters_are_read_in_container_and_validated(tmp_path: Path) -> None:
    from app.infrastructure.docker.pytest_report_plugin import _cgroup_counters
    from app.services.testing.results import _cgroup

    assert _cgroup_counters(str(tmp_path)) == {"memory_peak_bytes": None, "cpu_usage_usec": None}
    (tmp_path / "memory.peak").write_text("6950912\n", encoding="ascii")
    (tmp_path / "cpu.stat").write_text("usage_usec 52035\nuser_usec 28019\n", encoding="ascii")
    counters = _cgroup_counters(str(tmp_path))
    assert counters == {"memory_peak_bytes": 6950912, "cpu_usage_usec": 52035}
    assert _cgroup({"cgroup": counters}) == {
        "cgroup_memory_peak_bytes": 6950912,
        "cgroup_cpu_usage_usec": 52035,
    }
    # anything that is not a non-negative int is dropped, never guessed
    bad = {"cgroup": {"memory_peak_bytes": "big", "cpu_usage_usec": -1}}
    assert _cgroup(bad) == {"cgroup_memory_peak_bytes": None, "cgroup_cpu_usage_usec": None}
    assert _cgroup({}) == {"cgroup_memory_peak_bytes": None, "cgroup_cpu_usage_usec": None}
    (tmp_path / "memory.peak").write_text("max\n", encoding="ascii")
    assert _cgroup_counters(str(tmp_path))["memory_peak_bytes"] is None
