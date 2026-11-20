"""Structured analysis output and its validation.

``AnalysisResult`` is what the model must return. It is validated in two steps:
1. Schema validation (Pydantic): types, enum values, lengths, ``confidence`` in [0, 1].
2. Grounding checks against what the system actually knows: referenced files must be safe
   repository paths and must belong to the provided context or the log findings.

``confidence`` is the model's self-reported estimate. It is NOT a calibrated probability
that a repair will succeed and must not be reported as one.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Sequence
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.file_policy import UnsafePathError, is_sensitive_path, normalize_repo_path
from app.domain.enums import ErrorType


class AnalysisResult(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    error_category: ErrorType
    root_cause: str = Field(min_length=1, max_length=2000)
    explanation: str = Field(min_length=1, max_length=4000)
    affected_files: list[str] = Field(max_length=10)
    evidence: list[str] = Field(max_length=20)
    proposed_fix: str = Field(min_length=1, max_length=4000)
    confidence: float = Field(ge=0.0, le=1.0, description="Self-reported, not calibrated")
    is_supported: bool
    requires_human_review: bool
    limitations: list[str] = Field(default_factory=list, max_length=10)


class ValidatedAnalysis(BaseModel):
    model_config = ConfigDict(frozen=True)

    result: AnalysisResult
    classifier_category: ErrorType
    final_category: ErrorType
    warnings: list[str] = Field(default_factory=list)


class OutputValidationError(ValueError):
    """The model output cannot be accepted. ``reason`` is short and safe to log/store."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema of ``model`` with ``$defs`` references inlined."""
    return _inline_refs(model.model_json_schema())


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline ``$defs`` references: some local runtimes do not resolve ``$ref``."""
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                return resolve(copy.deepcopy(defs[ref.removeprefix("#/$defs/")]))
            return {k: resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    resolved: dict[str, Any] = resolve(schema)
    return resolved


def analysis_json_schema() -> dict[str, Any]:
    return _inline_refs(AnalysisResult.model_json_schema())


_FENCE_RE = re.compile(r"^```(?:json)?\s*(?P<body>.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def parse_model_output(text: str) -> AnalysisResult:
    """Parse raw model text into ``AnalysisResult`` or raise ``OutputValidationError``."""
    return validate_json_model(AnalysisResult, extract_json_object(text))


M = TypeVar("M", bound=BaseModel)


def validate_json_model[M: BaseModel](model: type[M], data: dict[str, Any]) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems = sorted(
            {f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['type']}" for e in exc.errors()}
        )
        raise OutputValidationError("schema violation: " + "; ".join(problems[:8])) from exc


def extract_json_object(text: str) -> dict[str, Any]:
    """Lenient wrapping (markdown fence, prose around the object), strict JSON inside."""
    stripped = text.strip()
    if not stripped:
        raise OutputValidationError("empty response")
    fence = _FENCE_RE.match(stripped)
    if fence:
        stripped = fence.group("body").strip()
    if not stripped.startswith("{"):
        start, end = stripped.find("{"), stripped.rfind("}")
        if start == -1 or end <= start:
            raise OutputValidationError("response contains no JSON object")
        stripped = stripped[start : end + 1]
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise OutputValidationError(f"invalid JSON ({exc.msg} at char {exc.pos})") from exc
    if not isinstance(data, dict):
        raise OutputValidationError("top-level JSON value is not an object")
    return data


def ground_analysis(
    result: AnalysisResult,
    *,
    allowed_files: set[str],
    classifier_category: ErrorType,
    review_threshold: float,
) -> ValidatedAnalysis:
    """Check the analysis against known facts; adjust conservatively and record warnings.

    Unsafe or sensitive paths reject the whole output (the model is either confused or
    manipulated). Safe but unknown paths are dropped and force human review.
    """
    warnings: list[str] = []
    kept: list[str] = []
    for raw in result.affected_files:
        try:
            path = normalize_repo_path(raw.strip())
        except UnsafePathError as exc:
            raise OutputValidationError(f"unsafe path in affected_files: {exc}") from exc
        if is_sensitive_path(path):
            raise OutputValidationError("affected_files references a sensitive file")
        if path not in allowed_files:
            warnings.append(f"dropped_ungrounded_file:{path[:200]}")
            continue
        if path not in kept:
            kept.append(path)

    is_supported = result.is_supported
    review = result.requires_human_review
    if len(kept) != len(result.affected_files):
        review = True
    if is_supported and result.error_category is ErrorType.UNKNOWN:
        is_supported, review = False, True
        warnings.append("unknown_category_marked_unsupported")
    if is_supported and not kept:
        is_supported, review = False, True
        warnings.append("no_grounded_affected_files")
    if (
        classifier_category is not ErrorType.UNKNOWN
        and result.error_category != classifier_category
    ):
        review = True
        warnings.append(
            f"category_mismatch:classifier={classifier_category.value},"
            f"model={result.error_category.value}"
        )
    if result.confidence < review_threshold:
        review = True
        warnings.append("low_confidence")

    final_category = (
        classifier_category
        if classifier_category is not ErrorType.UNKNOWN
        else result.error_category
    )
    adjusted = result.model_copy(
        update={
            "affected_files": kept,
            "is_supported": is_supported,
            "requires_human_review": review,
        }
    )
    return ValidatedAnalysis(
        result=adjusted,
        classifier_category=classifier_category,
        final_category=final_category,
        warnings=warnings,
    )


# ------------------------------------------------------------------ analysis-validation-v2
# FAZ 8C-1C. Used only with prompt ``analysis-v2``; ``analysis-v1`` keeps the checks above.
ANALYSIS_VALIDATION_V2 = "analysis-validation-v2"

_TEST_CHANGE = re.compile(
    r"\b(?:update|modify|change|adjust|edit|rewrite|relax|loosen|weaken|delete|remove|skip|"
    r"fix|correct|amend)(?:s|es|ed|d|ing)?\s+(?:the\s+|this\s+|that\s+|these\s+|those\s+)?"
    r"(?:failing\s+|unit\s+|existing\s+|current\s+)?(?:test(?:s|\s+cases?|\s+files?)?|"
    r"assertions?|asserts?|expected\s+(?:values?|outputs?|results?))\b",
    re.IGNORECASE,
)
_TEST_WRONG = re.compile(
    r"\b(?:the\s+)?(?:test|assertion|expected\s+value|expectation)s?\s+(?:is|are|was|were|"
    r"seems?|appears?)\s+(?:to\s+be\s+)?(?:wrong|incorrect|outdated|invalid|faulty|mistaken|"
    r"too\s+strict)\b",
    re.IGNORECASE,
)
_LINE_REF = re.compile(r"(?P<path>[\w./-]+\.py)(?::|\s+line\s+)(?P<line>\d{1,6})")


def _describe(error: Any) -> str:
    field_name = ".".join(str(p) for p in error["loc"]) or "<root>"
    kind = error["type"]
    value = error.get("input")
    shown = repr(value)[:60]
    ctx = error.get("ctx") or {}
    if kind == "missing":
        return f"missing required field '{field_name}'"
    if field_name == "confidence" and kind in (
        "less_than_equal",
        "greater_than_equal",
        "float_parsing",
        "float_type",
    ):
        return (
            f"confidence must be a number between 0 and 1 (got {shown}); percentages are not "
            "accepted, e.g. write 0.95 instead of 95"
        )
    if kind == "enum":
        return f"{field_name} must be one of {ctx.get('expected', '?')} (got {shown})"
    if kind in ("too_long", "too_short"):
        return f"{field_name}: {error.get('msg', kind)} (got {shown})"
    return f"{field_name}: {error.get('msg', kind)} (got {shown})"


def parse_model_output_v2(text: str) -> AnalysisResult:
    """Like ``parse_model_output`` with explicit, actionable error messages (they are sent
    back to the model in the JSON-repair turn). Values are never coerced."""
    data = extract_json_object(text)
    try:
        return AnalysisResult.model_validate(data)
    except ValidationError as exc:
        problems = sorted({_describe(e) for e in exc.errors()})
        raise OutputValidationError("schema violation: " + "; ".join(problems[:8])) from exc


def ground_analysis_v2(
    result: AnalysisResult,
    *,
    allowed_files: set[str],
    classifier_category: ErrorType,
    review_threshold: float,
    context_ranges: dict[str, list[tuple[int, int]]],
    allow_test_modification: bool = False,
) -> ValidatedAnalysis:
    """``ground_analysis`` plus the FAZ 8C-1C reliability rules:

    - failing tests are the specification: an analysis that only targets test files, or whose
      fix changes tests/assertions, is rejected with an explicit reason (JSON-repair turn);
      test files next to production files are dropped (warning);
    - ``is_supported=false`` needs a reason in ``limitations``;
    - ``file:line`` references outside the shown context and affected files that were not
      shown are recorded as warnings (``ungrounded_*``) and force human review.
    """
    from app.services.patching.validator import is_test_path

    if not result.is_supported and not result.limitations:
        raise OutputValidationError(
            "is_supported=false requires at least one concrete reason in 'limitations'"
        )
    if result.is_supported and not allow_test_modification:
        named = [p.strip() for p in result.affected_files]
        if named and all(is_test_path(p) for p in named):
            raise OutputValidationError(
                "affected_files lists only test files, but tests define the expected behaviour "
                "and may not be changed: name the production file(s) whose code must change, "
                "or set is_supported=false and explain in 'limitations' why the source code "
                "cannot be fixed"
            )
        for text in (result.proposed_fix, result.root_cause):
            match = _TEST_CHANGE.search(text) or _TEST_WRONG.search(text)
            if match:
                raise OutputValidationError(
                    f"the analysis blames or changes the test ('{match.group(0)[:60]}'); the "
                    "failing test is the specification: describe the change to the production "
                    "code, or set is_supported=false with a reason in 'limitations'"
                )
    validated = ground_analysis(
        result,
        allowed_files=allowed_files,
        classifier_category=classifier_category,
        review_threshold=review_threshold,
    )
    warnings = list(validated.warnings)
    kept = list(validated.result.affected_files)
    if not allow_test_modification:
        for path in [p for p in kept if is_test_path(p)]:
            kept.remove(path)
            warnings.append(f"dropped_test_file:{path[:200]}")
    for path in kept:
        if path not in context_ranges:
            warnings.append(f"ungrounded_file_not_shown:{path[:200]}")
    texts = [result.root_cause, result.explanation, result.proposed_fix, *result.evidence]
    for text in texts:
        for ref in _LINE_REF.finditer(text):
            path, line = ref.group("path"), int(ref.group("line"))
            ranges = context_ranges.get(path)
            if ranges is None:
                if path not in allowed_files:
                    warnings.append(f"ungrounded_file_reference:{path[:200]}")
            elif not any(a <= line <= b for a, b in ranges):
                warnings.append(f"ungrounded_line_reference:{path[:200]}:{line}")
    warnings = list(dict.fromkeys(warnings))
    review = validated.result.requires_human_review or any(
        w.startswith(("ungrounded_", "dropped_test_file")) for w in warnings
    )
    supported = validated.result.is_supported and bool(kept)
    if validated.result.is_supported and not kept:
        warnings.append("no_grounded_production_files")
        review = True
    adjusted = validated.result.model_copy(
        update={"affected_files": kept, "is_supported": supported, "requires_human_review": review}
    )
    return validated.model_copy(update={"result": adjusted, "warnings": warnings})


# ------------------------------------------------------------------ analysis-validation-v3
# FAZ 8C-2D-1. Same rules as v2 with two changes found in the pilot audit (FAZ 8C-2C, §4.3):
# 1. the repair message for a test-only / test-blaming analysis no longer offers
#    ``is_supported=false`` as an alternative; it asks to re-assess the production-code target;
# 2. every decline gets a deterministic reason class; a decline whose reason claims that
#    repository code cannot be changed, or that merely describes the defect, is rejected (a
#    JSON-repair turn if attempts remain). Genuine declines (missing context, cause outside the
#    repository code, unclear evidence, refusals) are kept and classified.
ANALYSIS_VALIDATION_V3 = "analysis-validation-v3"
DECLINE_CLASSES = (
    "code_claimed_unmodifiable",
    "insufficient_context",
    "outside_repository_code",
    "policy_or_sensitivity",
    "limitation_describes_defect",
    "unspecified",
)
REJECTED_DECLINE_CLASSES = frozenset({"code_claimed_unmodifiable", "limitation_describes_defect"})
_DECLINE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "code_claimed_unmodifiable",
        re.compile(
            r"third[- ]party|cannot be (?:modified|changed)|can'?t be (?:modified|changed)|"
            r"not (?:allowed|permitted) to (?:modify|change)|(?:is|are) not allowed|ground rules|"
            r"read[- ]only|must not be (?:modified|changed)|outside (?:of )?(?:our|the system'?s) "
            r"control|vendored",
            re.IGNORECASE,
        ),
    ),
    (
        "insufficient_context",
        re.compile(
            r"(?:not|no|in)(?:sufficient| enough) (?:context|information|evidence|code)|"
            r"(?:was|were|is|are) not (?:shown|provided|included|visible)|cannot (?:determine|see|"
            r"locate|find)|unable to (?:determine|locate|find|see)|missing (?:file|source|code|"
            r"context|definition)|contradictory|inconclusive",
            re.IGNORECASE,
        ),
    ),
    (
        "outside_repository_code",
        re.compile(
            r"environment|dependenc|network|install|configuration|flaky|platform|"
            r"external (?:service|system)|permission|infrastructure|operating system",
            re.IGNORECASE,
        ),
    ),
    (
        "policy_or_sensitivity",
        re.compile(r"sensitive|security|confidential|secret|unsafe|malicious|privacy", re.I),
    ),
    (
        "limitation_describes_defect",
        re.compile(
            r"does not (?:handle|support|convert|return|work|parse)|doesn'?t (?:handle|work)|"
            r"incorrect(?:ly)?|fails? to|not (?:properly|correctly)|\bbug\b|is wrong|returns? "
            r"(?:the )?wrong",
            re.IGNORECASE,
        ),
    ),
)
_TEST_ONLY_V3 = (
    "affected_files lists only test files. The failing tests are the specification and must not "
    "be changed. Re-read the traceback and the shown production code, name the production "
    "file(s) and function(s) whose behaviour must change, and describe that change"
)


def classify_decline(limitations: Sequence[str]) -> str:
    """Deterministic class of a decline reason (first matching class in ``DECLINE_CLASSES``)."""
    text = " ".join(limitations)
    for name, pattern in _DECLINE_PATTERNS:
        if pattern.search(text):
            return name
    return "unspecified"


def ground_analysis_v3(
    result: AnalysisResult,
    *,
    allowed_files: set[str],
    classifier_category: ErrorType,
    review_threshold: float,
    context_ranges: dict[str, list[tuple[int, int]]],
    allow_test_modification: bool = False,
) -> ValidatedAnalysis:
    from app.services.patching.validator import is_test_path

    decline_class: str | None = None
    if not result.is_supported:
        if not result.limitations:
            raise OutputValidationError(
                "is_supported=false requires at least one concrete reason in 'limitations'"
            )
        decline_class = classify_decline(result.limitations)
        if decline_class in REJECTED_DECLINE_CLASSES:
            why = (
                "claims that repository code cannot be changed"
                if decline_class == "code_claimed_unmodifiable"
                else "describes the defect itself"
            )
            raise OutputValidationError(
                f"invalid_decline_reason:{decline_class}: the limitation {why}. Production files "
                "of this repository may be changed (tests may not): describe the production-code "
                "change and set is_supported=true. Decline only if the source needed is missing "
                "from the context or the cause lies outside the repository code"
            )
    elif not allow_test_modification:
        named = [p.strip() for p in result.affected_files]
        if named and all(is_test_path(p) for p in named):
            raise OutputValidationError(_TEST_ONLY_V3)
        for text in (result.proposed_fix, result.root_cause):
            match = _TEST_CHANGE.search(text) or _TEST_WRONG.search(text)
            if match:
                raise OutputValidationError(
                    f"the analysis blames or changes the test ('{match.group(0)[:60]}'); the "
                    "failing test is the specification: describe the change to the production "
                    "code that makes it pass"
                )
    validated = ground_analysis_v2(
        result,
        allowed_files=allowed_files,
        classifier_category=classifier_category,
        review_threshold=review_threshold,
        context_ranges=context_ranges,
        allow_test_modification=allow_test_modification,
    )
    if decline_class is None:
        return validated
    warnings = [*validated.warnings, f"decline_reason:{decline_class}"]
    return validated.model_copy(update={"warnings": warnings})
