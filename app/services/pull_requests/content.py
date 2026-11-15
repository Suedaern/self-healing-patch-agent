"""Pull request title and description, rendered from structured run data.

Security model: the model's analysis, patch rationale, test messages and log evidence are
UNTRUSTED (they may contain prompt-injection text, Markdown/HTML, @mentions, links or
secrets). They are never interpolated into prose: each one is redacted, stripped of control
characters, length-bounded and placed inside a fenced code block whose fence is longer than any
backtick run in the content, so GitHub renders it verbatim (no mentions, links, images, HTML
or task lists). Identifiers (paths, test ids, model names) are shown only if they match a
conservative character set. The title is a fixed template with a sanitised workflow label.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.security import redact_secrets
from app.domain.models import TestRecord

TITLE_PREFIX = "[self-healing]"
MAX_TITLE = 120
MAX_BODY = 60_000
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f​-‏‪-‮⁦-⁩]")
_IDENT_RE = re.compile(r"^[A-Za-z0-9_./:\[\]=,+-]{1,300}$")
_LABEL_RE = re.compile(r"[^A-Za-z0-9 ._-]+")


class PullRequestContentError(ValueError):
    """Rendered content failed the final safety validation (never sent to GitHub)."""


@dataclass(frozen=True, slots=True)
class PullRequestFacts:
    run_id: str
    repository: str
    workflow_name: str | None
    workflow_run_id: int
    base_branch: str
    base_commit_sha: str
    verified_commit_sha: str
    base_behind_by: int | None
    error_category: str | None
    root_cause: str | None
    explanation: str | None
    evidence: list[str] = field(default_factory=list)
    rationale: str | None = None
    changed_files: list[str] = field(default_factory=list)
    lines_added: int | None = None
    lines_removed: int | None = None
    patch_sha256: str | None = None
    baseline: TestRecord | None = None
    final: TestRecord | None = None
    attempts_used: int = 0
    max_attempts: int = 0
    retry_number: int = 0
    provider: str | None = None
    model: str | None = None
    analysis_prompt_version: str | None = None
    patch_prompt_version: str | None = None
    patch_prompt_sha256: str | None = None


def clean_text(text: str | None, limit: int) -> str:
    if not text:
        return ""
    value = _CONTROL_RE.sub("", redact_secrets(str(text)).replace("\r\n", "\n"))
    if len(value) > limit:
        value = value[:limit] + "\n... [truncated]"
    return value


def fenced(text: str | None, limit: int, *, lang: str = "text") -> str:
    """Verbatim block: the fence is longer than any backtick run inside the content."""
    value = clean_text(text, limit) or "(none)"
    longest = max((len(m) for m in re.findall(r"`+", value)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{lang}\n{value}\n{fence}"


def ident(value: str | None) -> str:
    """Inline identifier, only if it is made of safe characters; otherwise a placeholder."""
    if value is None:
        return "n/a"
    cleaned = clean_text(value, 300)
    if not _IDENT_RE.fullmatch(cleaned):
        return "`(unprintable)`"
    return f"`{cleaned}`"


def label(value: str | None, limit: int = 50) -> str:
    cleaned = _LABEL_RE.sub(" ", clean_text(value, 200)).strip()
    return re.sub(r"\s+", " ", cleaned)[:limit].strip() or "CI"


def render_title(facts: PullRequestFacts) -> str:
    category = label(facts.error_category or "failure", 40)
    title = (
        f"{TITLE_PREFIX} Automated fix proposal: {category} in "
        f"{label(facts.workflow_name)} (run {facts.run_id[:8]})"
    )
    return title[:MAX_TITLE]


def _tests_line(record: TestRecord | None) -> str:
    if record is None:
        return "not available"
    verdict = f", verdict `{record.verdict.value}`" if record.verdict else ""
    return (
        f"`{record.status.value}`{verdict}: {record.passed} passed, {record.failed} failed, "
        f"{record.errors} errors, {record.skipped} skipped (total {record.total})"
    )


def _failing_tests(record: TestRecord | None) -> str:
    if record is None or not record.failed_tests:
        return "(none recorded)"
    lines = []
    for case in record.failed_tests[:10]:
        lines.append(
            f"{case.get('nodeid')} [{case.get('outcome')}] {case.get('exception_type') or ''}: "
            f"{case.get('message') or ''}"
        )
    return "\n".join(lines)


def render_body(facts: PullRequestFacts) -> str:
    comparison = (facts.final.comparison if facts.final else None) or {}
    fixed = comparison.get("fixed_targets") or []
    new_failures = comparison.get("new_failures") or []
    removed = comparison.get("removed_tests") or []
    behind = (
        f"{facts.base_behind_by} commit(s) — review for conflicts or interactions"
        if facts.base_behind_by
        else "no (the default branch has not advanced)"
        if facts.base_behind_by == 0
        else "unknown"
    )
    files = "\n".join(f"- {ident(path)}" for path in facts.changed_files[:20]) or "- (none)"
    prompt_sha = (facts.patch_prompt_sha256 or "")[:16] or None
    runner = ident(facts.final.runner if facts.final else None)
    sections = [
        "> [!WARNING]",
        "> **This pull request was created automatically by the self-healing CI agent.**",
        "> It requires human review before merging. The agent never merges, and passing tests",
        "> do not prove that every behaviour of the change is correct.",
        "",
        "## CI failure",
        f"- Repository: {ident(facts.repository)}",
        f"- Workflow: `{label(facts.workflow_name, 100)}` (run id `{facts.workflow_run_id}`)",
        f"- Error category: {ident(facts.error_category)}",
        "- Evidence from the CI log (untrusted, verbatim):",
        "",
        fenced("\n".join(facts.evidence[:10]), 2000),
        "",
        "## Root cause analysis (model output, untrusted)",
        fenced(
            "\n\n".join(dict.fromkeys(p for p in (facts.root_cause, facts.explanation) if p)),
            3000,
        ),
        "",
        "## Change",
        files,
        "",
        f"- Lines: +{facts.lines_added or 0} / -{facts.lines_removed or 0}",
        f"- Patch SHA-256: {ident(facts.patch_sha256)}",
        "- Rationale (model output, untrusted):",
        "",
        fenced(facts.rationale, 1500),
        "",
        "## Commits",
        f"- Base commit (failing CI run): `{facts.base_commit_sha}`",
        f"- Verified patch commit (tested, pushed unchanged): `{facts.verified_commit_sha}`",
        f"- Target branch: {ident(facts.base_branch)}; advanced since base: {behind}",
        "",
        f"## Test results (runner {runner}, tests without network)",
        f"- Baseline (unpatched): {_tests_line(facts.baseline)}",
        f"- Patched: {_tests_line(facts.final)}",
        f"- Originally failing tests now passing: {len(fixed)}; new failures: "
        f"{len(new_failures)}; removed tests: {len(removed)}",
        "- Failing tests before the patch:",
        "",
        fenced(_failing_tests(facts.baseline), 3000),
        "",
        "## Repair process",
        f"- Repair attempts used: {facts.attempts_used} of {facts.max_attempts}"
        + (f" (API retry #{facts.retry_number} of an earlier run)" if facts.retry_number else ""),
        f"- Model: {ident(facts.provider)} / {ident(facts.model)}",
        f"- Prompts: analysis {ident(facts.analysis_prompt_version)}, patch "
        f"{ident(facts.patch_prompt_version)} (sha256 {ident(prompt_sha)})",
        f"- Agent run id: `{facts.run_id}`",
        "",
        "## Known limitations",
        "- Only the repository's own pytest suite was run; untested behaviour may have changed.",
        "- The model saw a limited context; the change may not follow project conventions.",
        "- Test files, workflows and security configuration were not modified (policy).",
        "",
        "---",
        "_Generated by self-healing-patch-agent. Review the diff, then merge or close manually._",
    ]
    return "\n".join(sections)


def validate_content(title: str, body: str) -> None:
    """Last line of defence before anything is sent to GitHub."""
    if not title.startswith(TITLE_PREFIX) or len(title) > MAX_TITLE:
        raise PullRequestContentError("title must start with the automation prefix")
    if "\n" in title or "\r" in title or _CONTROL_RE.search(title):
        raise PullRequestContentError("title contains control characters")
    if len(body) > MAX_BODY:
        raise PullRequestContentError("body too large")
    if redact_secrets(body) != body or redact_secrets(title) != title:
        raise PullRequestContentError("content still contains secret-like values")
    _check_outside_fences(body)


def _check_outside_fences(body: str) -> None:
    """Outside code blocks only our template text may appear: no mentions or raw HTML."""
    fence: str | None = None
    for line in body.split("\n"):
        match = re.match(r"^(`{3,})", line)
        if fence is None and match:
            fence = match.group(1)
            continue
        if fence is not None:
            if line.strip() == fence:
                fence = None
            continue
        if re.search(r"(^|\s)@[A-Za-z0-9-]", line) or re.search(r"<[A-Za-z!/]", line):
            raise PullRequestContentError("mention or HTML outside verbatim blocks")
    if fence is not None:
        raise PullRequestContentError("unterminated code block")
