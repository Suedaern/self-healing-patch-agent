"""Deterministic CI log analysis: cleaning, error extraction and classification.

No LLM is involved here. The classifier recognises Python tracebacks (plain and pytest
``E``-prefixed), pytest failure sections and summaries, and pip/poetry dependency
resolution errors. Each finding keeps the verbatim (redacted) log lines used as evidence.

Prioritisation follows the order in which failures mask each other in a Python CI job:
dependency resolution -> syntax -> missing module -> import -> name/attribute -> assertion.
If several *different* categories tie for the highest priority, the result is ``UNKNOWN``
(ambiguous) rather than a guess. Unrecognised exceptions yield ``UNKNOWN`` findings.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from app.core.file_policy import UnsafePathError, normalize_repo_path
from app.core.security import redact_secrets
from app.domain.analysis import Classification, ErrorFinding, StackFrame
from app.domain.ci import JobLog, WorkflowLogs
from app.domain.enums import ErrorType

# ------------------------------------------------------------------ cleaning
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ?")
_GROUP_RE = re.compile(r"^##\[(?:group|endgroup)\]")
_COMMAND_RE = re.compile(r"^##\[(?:error|warning|notice|debug|command)\]")


def clean_log(text: str) -> list[str]:
    """Strip ANSI codes, runner timestamps and workflow-command markers; collapse repeats."""
    out: list[str] = []
    previous: str | None = None
    repeats = 0
    for raw in text.splitlines():
        line = _ANSI_RE.sub("", raw)
        line = _TIMESTAMP_RE.sub("", line)
        line = _GROUP_RE.sub("", line)
        line = _COMMAND_RE.sub("", line).rstrip()
        if line == previous and line:
            repeats += 1
            continue
        if repeats:
            out.append(f"... (previous line repeated {repeats} more times)")
            repeats = 0
        out.append(line)
        previous = line
    if repeats:
        out.append(f"... (previous line repeated {repeats} more times)")
    return out


# ------------------------------------------------------------------ patterns
_EXC_RE = re.compile(
    r"^(?:E\s+)?(?P<exc>(?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception)|AssertionError)"
    r"(?::\s?(?P<msg>.*))?$"
)
_PY_FRAME_RE = re.compile(
    r'^(?:E\s+)?\s*File "(?P<path>[^"]+)", line (?P<line>\d+)(?:, in (?P<func>.+))?\s*$'
)
_PYTEST_LOC_RE = re.compile(
    r"^(?P<path>[^\s:\"<>|][^\s:\"<>|]*\.py):(?P<line>\d+):"
    r"(?: in (?P<func>\S+)| (?P<exc>(?:[A-Za-z_]\w*\.)*[A-Z]\w*))?\s*$"
)
_PYTEST_SUMMARY_RE = re.compile(
    r"^(?:FAILED|ERROR) (?P<path>[^\s:]+\.py)(?:::(?P<test>\S+))?(?: - (?P<msg>.+))?$"
)
_PYTEST_CONTEXT_RE = re.compile(
    r"^(?:=+ (?:FAILURES|ERRORS|short test summary info|test session starts) =+"
    r"|collected \d+ items?.*|(?:FAILED|ERROR) \S+\.py.*)$"
)
_PYTEST_SECTION_RE = re.compile(r"^_{3,} .+ _{3,}$|^={3,}.*={3,}$")
_E_LINE_RE = re.compile(r"^E\s{2,}(?P<text>.*)$")
_TRACEBACK_START = "Traceback (most recent call last):"

_DEPENDENCY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ResolutionImpossible"),
    re.compile(r"Cannot install .+ because these package versions have conflicting dependencies"),
    re.compile(r"(?i)Could not find a version that satisfies the requirement (?P<req>\S+)"),
    re.compile(r"(?i)No matching distribution found for (?P<req>\S+)"),
    re.compile(r"(?P<pkg>\S+) \S+ requires (?P<req>\S+), but you have .+ which is incompatible"),
    re.compile(r"The conflict is caused by:"),
    re.compile(r"SolverProblemError|version solving failed"),
)

_REQUIREMENTS_FILE_RE = re.compile(r"-r (?P<file>[\w./-]+\.(?:txt|in))")
_MODULE_RE = re.compile(r"No module named '(?P<sym>[\w.]+)'")
_IMPORT_NAME_RE = re.compile(r"cannot import name '(?P<sym>\w+)' from '(?P<mod>[\w.]+)'")
_IMPORT_PATH_RE = re.compile(r"\((?P<path>[^()]+\.py)\)\s*$")
_NAME_RE = re.compile(r"name '(?P<sym>\w+)' is not defined|local variable '(?P<local>\w+)'")
_ATTR_RE = re.compile(r"has no attribute '(?P<sym>\w+)'")

_EXTERNAL_MARKERS = (
    "site-packages/",
    "dist-packages/",
    "/lib/python3",
    "/lib64/python3",
    "hostedtoolcache/",
    "/usr/lib/",
    "/usr/local/lib/",
    ".venv/",
    "/venv/",
)
_RUNNER_PREFIXES = (
    re.compile(r"^/home/runner/work/[^/]+/[^/]+/(?P<rel>.+)$"),
    re.compile(r"^/Users/runner/work/[^/]+/[^/]+/(?P<rel>.+)$"),
    re.compile(r"^[A-Za-z]:/a/[^/]+/[^/]+/(?P<rel>.+)$"),
    re.compile(r"^/__w/[^/]+/[^/]+/(?P<rel>.+)$"),
    re.compile(r"^/github/workspace/(?P<rel>.+)$"),
)

# Lower rank = closer to the root cause.
_PRIORITY: dict[ErrorType, int] = {
    ErrorType.DEPENDENCY_CONFLICT: 0,
    ErrorType.SYNTAX_ERROR: 1,
    ErrorType.MODULE_NOT_FOUND: 2,
    ErrorType.IMPORT_ERROR: 3,
    ErrorType.NAME_ERROR: 4,
    ErrorType.ATTRIBUTE_ERROR: 4,
    ErrorType.PYTEST_ASSERTION_FAILURE: 5,
    ErrorType.UNKNOWN: 9,
}

_MAX_EVIDENCE_LINES = 20
_MAX_FRAME_SCAN = 80


def to_repo_relative(raw_path: str) -> str | None:
    """Map a path seen in a log to a repository-relative path (None if external/unsafe)."""
    if not raw_path or raw_path.startswith("<"):
        return None
    path = raw_path.replace("\\", "/")
    if any(marker in path for marker in _EXTERNAL_MARKERS):
        return None
    for pattern in _RUNNER_PREFIXES:
        match = pattern.match(path)
        if match:
            path = match.group("rel")
            break
    else:
        if path.startswith("/") or re.match(r"^[A-Za-z]:", path):
            return None  # absolute path outside a known runner workspace
    path = path.removeprefix("./")
    try:
        return normalize_repo_path(path)
    except UnsafePathError:
        return None


def category_for(exception_type: str, *, pytest_context: bool) -> ErrorType:
    name = exception_type.rsplit(".", 1)[-1]
    if name in ("SyntaxError", "IndentationError", "TabError"):
        return ErrorType.SYNTAX_ERROR
    if name == "ModuleNotFoundError":
        return ErrorType.MODULE_NOT_FOUND
    if name == "ImportError":
        return ErrorType.IMPORT_ERROR
    if name == "AttributeError":
        return ErrorType.ATTRIBUTE_ERROR
    if name in ("NameError", "UnboundLocalError"):
        return ErrorType.NAME_ERROR
    if name == "AssertionError" and pytest_context:
        return ErrorType.PYTEST_ASSERTION_FAILURE
    return ErrorType.UNKNOWN


def _symbol(category: ErrorType, message: str) -> str | None:
    pattern = {
        ErrorType.MODULE_NOT_FOUND: _MODULE_RE,
        ErrorType.IMPORT_ERROR: _IMPORT_NAME_RE,
        ErrorType.NAME_ERROR: _NAME_RE,
        ErrorType.ATTRIBUTE_ERROR: _ATTR_RE,
    }.get(category)
    if pattern is None:
        return None
    match = pattern.search(message)
    if not match:
        return None
    return next((g for g in match.groups() if g), None)


def _frame(path: str, line: str | None, func: str | None) -> StackFrame:
    return StackFrame(
        raw_path=path,
        repo_path=to_repo_relative(path),
        line=int(line) if line else None,
        function=func.strip() if func else None,
    )


@dataclass
class _JobScan:
    job: str
    lines: list[str]
    pytest_context: bool
    findings: list[ErrorFinding] = field(default_factory=list)
    consumed: set[int] = field(default_factory=set)


class LogAnalyzer:
    def __init__(self, *, excerpt_max_chars: int = 6000) -> None:
        self._excerpt_max_chars = excerpt_max_chars

    # ------------------------------------------------------------------ public
    def classify(self, logs: WorkflowLogs) -> Classification:
        jobs = logs.failed_jobs or logs.jobs  # unmatched archives: analyse everything
        findings: list[ErrorFinding] = []
        for job in jobs:
            findings.extend(self.extract_findings(job))
        return self._decide(_dedupe(findings))

    def extract_findings(self, job: JobLog) -> list[ErrorFinding]:
        text = job.content or "\n".join(s.content for s in job.steps)
        lines = clean_log(text)
        scan = _JobScan(
            job=job.name,
            lines=lines,
            pytest_context=any(_PYTEST_CONTEXT_RE.match(line) for line in lines),
        )
        for index, line in enumerate(lines):
            if index in scan.consumed:
                continue
            if exc := _EXC_RE.match(line):
                self._exception_finding(scan, index, exc.group("exc"), exc.group("msg") or "")
            elif (loc := _PYTEST_LOC_RE.match(line)) and loc.group("exc"):
                self._pytest_location_finding(scan, index, loc)
        self._dependency_findings(scan)
        self._summary_findings(scan)
        return scan.findings

    # ------------------------------------------------------------------ extraction
    def _exception_finding(self, scan: _JobScan, index: int, exc: str, message: str) -> None:
        lines = scan.lines
        frames, start = self._frames_before(lines, index)
        # pytest prints "path.py:LINE: ExcType" right after the E-lines of the exception.
        for forward in range(index + 1, min(index + 6, len(lines))):
            loc = _PYTEST_LOC_RE.match(lines[forward])
            if (
                loc
                and loc.group("exc")
                and loc.group("exc").rsplit(".", 1)[-1] == exc.rsplit(".", 1)[-1]
            ):
                frames.append(_frame(loc.group("path"), loc.group("line"), None))
                scan.consumed.add(forward)
                break
            if lines[forward].strip() and not _E_LINE_RE.match(lines[forward]):
                break
        category = category_for(exc, pytest_context=scan.pytest_context)
        message = message.strip()
        if category is ErrorType.IMPORT_ERROR and (m := _IMPORT_PATH_RE.search(message)):
            frames.append(_frame(m.group("path"), None, None))
        self._add(scan, category, exc, message, frames, start, index)

    def _pytest_location_finding(self, scan: _JobScan, index: int, loc: re.Match[str]) -> None:
        exc = loc.group("exc")
        if not re.search(r"(?:Error|Exception)$", exc):
            return
        e_lines: list[str] = []
        cursor = index - 1
        while cursor >= 0 and len(e_lines) < 8:
            line = scan.lines[cursor]
            if m := _E_LINE_RE.match(line):
                e_lines.insert(0, m.group("text").strip())
            elif line.strip():
                break
            cursor -= 1
        frames, start = self._frames_before(scan.lines, index)
        frames.append(_frame(loc.group("path"), loc.group("line"), None))
        message = " | ".join(e_lines) or exc
        category = category_for(exc, pytest_context=scan.pytest_context)
        self._add(scan, category, exc, message, frames, start, index)

    @staticmethod
    def _frames_before(lines: Sequence[str], index: int) -> tuple[list[StackFrame], int]:
        """Collect frames above ``index`` up to the enclosing section / traceback start.

        Returns the frames (outermost first) and the first line of the evidence window."""
        frames: list[StackFrame] = []
        start = max(0, index - _MAX_FRAME_SCAN + 1)
        for cursor in range(index - 1, max(-1, index - _MAX_FRAME_SCAN), -1):
            line = lines[cursor]
            if _EXC_RE.match(line) or _PYTEST_SECTION_RE.match(line):
                start = cursor + 1
                break
            if (m := _PY_FRAME_RE.match(line)) or (m := _PYTEST_LOC_RE.match(line)):
                frames.insert(0, _frame(m.group("path"), m.group("line"), m.group("func")))
            elif line.startswith(_TRACEBACK_START):
                start = cursor
                break
        return frames, start

    def _dependency_findings(self, scan: _JobScan) -> None:
        """All resolver output of a job becomes ONE finding (blocks are often split by
        blank lines and hints)."""
        evidence: list[str] = []
        first_line: int | None = None
        requirement: str | None = None
        requirements_file: str | None = None
        for index, line in enumerate(scan.lines):
            matches = [m for p in _DEPENDENCY_PATTERNS if (m := p.search(line))]
            if not matches:
                continue
            if first_line is None:
                first_line = index
            for m in matches:
                if not requirement and "req" in m.re.groupindex and m.group("req"):
                    requirement = m.group("req")
            if not requirements_file and (r := _REQUIREMENTS_FILE_RE.search(line)):
                requirements_file = to_repo_relative(r.group("file"))
            block = [line]
            # Indented continuation lines ("The conflict is caused by:" details).
            for follow in scan.lines[index + 1 : index + 8]:
                if follow[:1].isspace() and follow.strip():
                    block.append(follow)
                else:
                    break
            for item in block:
                if item not in evidence and len(evidence) < _MAX_EVIDENCE_LINES:
                    evidence.append(redact_secrets(item))
        if first_line is None:
            return
        scan.findings.append(
            ErrorFinding(
                category=ErrorType.DEPENDENCY_CONFLICT,
                message=evidence[0],
                file=requirements_file,
                raw_path=requirements_file,
                symbol=requirement,
                evidence=evidence,
                job=scan.job,
                log_line=first_line + 1,
            )
        )

    def _summary_findings(self, scan: _JobScan) -> None:
        """``FAILED path::test - Msg`` lines, used only when no detailed finding covers them."""
        covered = {f.file for f in scan.findings} | {
            fr.repo_path for f in scan.findings for fr in f.frames
        }
        for index, line in enumerate(scan.lines):
            match = _PYTEST_SUMMARY_RE.match(line)
            if not match:
                continue
            repo_path = to_repo_relative(match.group("path"))
            message = (match.group("msg") or "").strip()
            if repo_path in covered or (not message and scan.findings):
                continue
            exc_match = _EXC_RE.match(message)
            if exc_match:
                exc = exc_match.group("exc")
                category = category_for(exc, pytest_context=True)
                message = (exc_match.group("msg") or exc).strip()
            elif message.startswith("assert"):
                exc, category = "AssertionError", ErrorType.PYTEST_ASSERTION_FAILURE
            else:
                exc, category = None, ErrorType.UNKNOWN
            scan.findings.append(
                ErrorFinding(
                    category=category,
                    exception_type=exc,
                    message=redact_secrets(message or line),
                    raw_path=match.group("path"),
                    file=repo_path,
                    symbol=_symbol(category, message),
                    evidence=[redact_secrets(line)],
                    job=scan.job,
                    log_line=index + 1,
                )
            )
            covered.add(repo_path)

    def _add(
        self,
        scan: _JobScan,
        category: ErrorType,
        exc: str,
        message: str,
        frames: list[StackFrame],
        start: int,
        index: int,
    ) -> None:
        in_repo = [f for f in frames if f.repo_path]
        with_line = [f for f in in_repo if f.line is not None]
        candidates = with_line or in_repo or frames
        location = candidates[-1] if candidates else None
        window = scan.lines[max(start, index - _MAX_EVIDENCE_LINES + 1) : index + 1]
        scan.findings.append(
            ErrorFinding(
                category=category,
                exception_type=exc,
                message=redact_secrets(message or exc)[:1000],
                raw_path=location.raw_path if location else None,
                file=location.repo_path if location else None,
                line=location.line if location else None,
                symbol=_symbol(category, message),
                frames=frames,
                evidence=[redact_secrets(x) for x in window if x.strip()],
                job=scan.job,
                log_line=index + 1,
            )
        )

    # ------------------------------------------------------------------ decision
    def _decide(self, findings: list[ErrorFinding]) -> Classification:
        if not findings:
            return Classification(
                category=ErrorType.UNKNOWN,
                primary=None,
                findings=[],
                reason="no recognizable error in the failed job logs",
            )
        known = [f for f in findings if f.category is not ErrorType.UNKNOWN]
        if not known:
            return Classification(
                category=ErrorType.UNKNOWN,
                primary=findings[0],
                findings=findings,
                reason="only unsupported exception types were found",
                log_excerpt=self._excerpt(findings[0], findings),
            )
        best_rank = min(_PRIORITY[f.category] for f in known)
        top = [f for f in known if _PRIORITY[f.category] == best_rank]
        top_categories = {f.category for f in top}
        primary = top[0]
        ordered = [primary, *[f for f in findings if f is not primary]]
        if len(top_categories) > 1:
            return Classification(
                category=ErrorType.UNKNOWN,
                primary=primary,
                findings=ordered,
                ambiguous=True,
                reason="ambiguous: equally ranked categories "
                + ", ".join(sorted(c.value for c in top_categories)),
                log_excerpt=self._excerpt(primary, ordered),
            )
        others = len(findings) - 1
        return Classification(
            category=primary.category,
            primary=primary,
            findings=ordered,
            reason=f"highest-priority finding ({primary.category.value})"
            + (f"; {others} other finding(s) kept" if others else ""),
            log_excerpt=self._excerpt(primary, ordered),
        )

    def _excerpt(self, primary: ErrorFinding, findings: Iterable[ErrorFinding]) -> str:
        parts = ["## Primary error evidence", *primary.evidence]
        others = [f for f in findings if f is not primary]
        if others:
            parts.append("")
            parts.append("## Other findings")
            for f in others[:10]:
                where = f"{f.file}:{f.line}" if f.file else (f.raw_path or "?")
                parts.append(
                    f"- [{f.category.value}] {f.exception_type or ''} {f.message} ({where})"
                )
        text = redact_secrets("\n".join(parts))
        if len(text) > self._excerpt_max_chars:
            text = text[: self._excerpt_max_chars] + "\n... [log excerpt truncated]"
        return text


def _dedupe(findings: list[ErrorFinding]) -> list[ErrorFinding]:
    seen: dict[tuple[object, ...], int] = {}
    result: list[ErrorFinding] = []
    for finding in findings:
        key = (
            finding.category,
            finding.exception_type,
            finding.file,
            finding.line,
            finding.message,
        )
        if key in seen:
            existing = result[seen[key]]
            result[seen[key]] = existing.model_copy(
                update={"occurrences": existing.occurrences + 1}
            )
            continue
        seen[key] = len(result)
        result.append(finding)
    return result
