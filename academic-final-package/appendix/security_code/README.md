# EK-A.3 Güvenlik kodu parçaları

Gerçek kaynak koddan değiştirilmeden alınmış parçalar. OPA/Rego kullanılmamıştır; politikalar Python kodudur. Satır aralıkları ve dosya karmaları excerpts_index.json içindedir.

## `verify_github_signature` — `app/core/security.py:86-97`

HMAC-SHA256 imza doğrulaması (sabit zamanlı karşılaştırma).

```python
def verify_github_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    """Verify ``X-Hub-Signature-256`` (HMAC-SHA256 over the raw request body).

    Malformed headers are rejected before computing anything; the final comparison is
    constant-time. An empty secret never verifies (fail closed).
    """
    if not secret or not signature_header:
        return False
    candidate = signature_header.strip().lower()
    if not _SIGNATURE_RE.fullmatch(candidate):
        return False
    return hmac.compare_digest(candidate, compute_github_signature(secret, body))
```

## `redact_secrets` — `app/core/security.py:62-74`

Log ve bağlamda gizli bilgi maskeleme.

```python
def redact_secrets(text: str, *, mask_emails: bool = False) -> str:
    """Mask secrets in ``text``. Used for logs and for any content sent to an LLM."""
    if not text:
        return text
    with _known_lock:
        known = sorted(_known_secrets, key=len, reverse=True)
    for secret in known:
        text = text.replace(secret, REDACTED)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(_replace, text)
    if mask_emails:
        text = _EMAIL_PATTERN.sub("***EMAIL***", text)
    return text
```

## `_read_body_limited` — `app/api/routes/webhooks.py:49-58`

Akış sırasında gövde boyutu sınırı.

```python
async def _read_body_limited(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise PayloadTooLargeError(f"declared body size {declared} exceeds {limit}")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise PayloadTooLargeError(f"body exceeds {limit} bytes")
    return bytes(body)
```

## `github_webhook` — `app/api/routes/webhooks.py:61-116`

Webhook kontrol sırası (fail-closed).

```python
@router.post(
    "/webhooks/github",
    response_model=WebhookResponse,
    response_model_exclude_none=True,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Receive GitHub webhook events",
    responses={
        200: {"model": WebhookResponse, "description": "Ignored, duplicate or ping"},
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def github_webhook(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings_dep)],
    service: Annotated[WebhookService, Depends(get_webhook_service)],
    x_github_event: Annotated[str | None, Header()] = None,
    x_github_delivery: Annotated[str | None, Header()] = None,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> WebhookResponse:
    secret = (
        settings.github_webhook_secret.get_secret_value() if settings.github_webhook_secret else ""
    )
    if not secret:
        raise ServiceUnavailableError("GITHUB_WEBHOOK_SECRET is not configured")

    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise UnsupportedMediaTypeError(f"content type {content_type!r}")

    body = await _read_body_limited(request, settings.webhook_max_body_bytes)
    if not verify_github_signature(secret, body, x_hub_signature_256):
        raise WebhookSignatureError("signature verification failed")

    if not x_github_event or not _EVENT_RE.fullmatch(x_github_event):
        raise BadRequestError("missing or malformed X-GitHub-Event header")
    if not x_github_delivery or not _DELIVERY_RE.fullmatch(x_github_delivery):
        raise BadRequestError("missing or malformed X-GitHub-Delivery header")

    result = await run_in_threadpool(
        service.handle, event=x_github_event, delivery_id=x_github_delivery, body=body
    )
    if result.status == "invalid":
        raise InvalidWebhookPayloadError(result.reason)
    if result.status != "accepted":
        response.status_code = status.HTTP_200_OK
    return WebhookResponse(
        status=result.status,
        delivery_id=result.delivery_id,
        run_id=result.run_id,
        reason=result.reason,
    )
```

## `WebhookService._decide` — `app/services/webhook_service.py:142-171`

Olay filtresi: depo/workflow allowlist, döngü koruması.

```python
    def _decide(
        self,
        event: str,
        payload: WorkflowRunEventPayload | None,
        invalid_reason: str | None,
    ) -> _Decision:
        ignored = DeliveryOutcome.IGNORED
        if event == "ping":
            return _Decision(ignored, "ping")
        if event != "workflow_run":
            return _Decision(ignored, "unsupported_event")
        if invalid_reason is not None or payload is None:
            return _Decision(DeliveryOutcome.INVALID, invalid_reason or "invalid payload")
        run = payload.workflow_run
        if payload.action != "completed":
            return _Decision(ignored, "action_not_completed")
        if run.conclusion != "failure":
            return _Decision(ignored, "conclusion_not_failure")
        configured = self._settings.github_repository
        if not configured:
            return _Decision(ignored, "repository_not_configured")
        if payload.repository.full_name.lower() != configured.lower():
            return _Decision(ignored, "repository_not_allowed")
        allowed = self._settings.github_allowed_workflows
        if allowed and run.name not in allowed:
            return _Decision(ignored, "workflow_not_allowed")
        if is_repair_branch(run.head_branch):
            # Loop guard: never react to failures of the agent's own branches.
            return _Decision(ignored, "self_healing_branch")
        return _Decision(DeliveryOutcome.ACCEPTED, None)
```

## `normalize_repo_path` — `app/core/file_policy.py:66-81`

Yol normalizasyonu ve güvensiz yol reddi.

```python
def normalize_repo_path(path: str) -> str:
    """Return a clean repository-relative POSIX path or raise ``UnsafePathError``."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH_LENGTH:
        raise UnsafePathError("empty or overly long path")
    if any(ord(c) < 32 for c in path) or "\x7f" in path:
        raise UnsafePathError("control characters in path")
    if "\\" in path:
        raise UnsafePathError("backslashes are not allowed in repository paths")
    if path.startswith("/") or _DRIVE_RE.match(path) or path.startswith("~"):
        raise UnsafePathError("absolute paths are not allowed")
    parts = path.split("/")
    if any(p == ".." for p in parts):
        raise UnsafePathError("path traversal is not allowed")
    if any(p in ("", ".") for p in parts):
        raise UnsafePathError("empty or '.' path segments are not allowed")
    return posixpath.join(*parts)
```

## `is_sensitive_path` — `app/core/file_policy.py:84-91`

Hassas dosya kalıpları.

```python
def is_sensitive_path(path: str) -> bool:
    parts = [p.lower() for p in path.split("/") if p]
    if not parts:
        return False
    if any(p in _SENSITIVE_DIRS for p in parts[:-1]) or parts[-1] in _SENSITIVE_DIRS:
        return True
    name = parts[-1]
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in _SENSITIVE_NAME_PATTERNS)
```

## `PatchValidator.check_path` — `app/services/patching/validator.py:60-75`

Yol politikası ve test dosyası koruması (test_file_forbidden).

```python
    def check_path(self, raw: str) -> str:
        """Normalize ``raw`` and enforce the path rules. Returns the normalized path."""
        try:
            path = normalize_repo_path(raw.strip())
        except UnsafePathError as exc:
            raise PatchRejected(R.PATH_UNSAFE, f"{raw[:200]!r}: {exc}") from exc
        parts = path.split("/")
        if any(p.lower() in _GIT_METADATA_NAMES for p in parts):
            raise PatchRejected(R.GIT_METADATA, f"{path}: git metadata cannot be modified")
        if path.lower().startswith(_PROTECTED_PREFIXES):
            raise PatchRejected(R.WORKFLOW_FILE, f"{path}: CI workflow files cannot be modified")
        if is_sensitive_path(path):
            raise PatchRejected(R.SENSITIVE_FILE, f"{path}: sensitive files cannot be modified")
        if is_test_path(path) and not self.policy.allow_test_modification:
            raise PatchRejected(R.TEST_FILE_FORBIDDEN, f"{path}: test files cannot be modified")
        return path
```

## `PatchValidator.check_post_apply` — `app/services/patching/validator.py:156-200`

Uygulama sonrası gerçek git diff denetimi.

```python
    def check_post_apply(
        self, workspace: GitWorkspace, expected_sha256: Mapping[str, str], stats: PatchStats
    ) -> None:
        """Compare the real workspace state with what was validated."""
        untracked = [p for xy, p in workspace.status() if xy == "??"]
        if untracked:
            raise PatchRejected(
                R.POST_APPLY_VIOLATION, f"untracked files appeared: {untracked[:3]}"
            )
        raw = workspace.diff_raw()
        actual = {c.path for c in raw}
        if actual != set(expected_sha256):
            raise PatchRejected(
                R.POST_APPLY_VIOLATION,
                f"changed files {sorted(actual)} differ from validated {sorted(expected_sha256)}",
            )
        for change in raw:
            self.check_path(change.path)
            if change.status != "M":
                raise PatchRejected(
                    R.POST_APPLY_VIOLATION, f"{change.path}: unexpected change type {change.status}"
                )
            if change.old_mode != change.new_mode:
                raise PatchRejected(
                    R.UNSUPPORTED_OPERATION,
                    f"{change.path}: mode change {change.old_mode} -> {change.new_mode}",
                )
        added = removed = 0
        for stat in workspace.numstat():
            if stat.added is None or stat.removed is None:
                raise PatchRejected(R.BINARY_FILE, f"{stat.path}: git reports a binary change")
            added += stat.added
            removed += stat.removed
        if (added, removed) != (stats.lines_added, stats.lines_removed):
            raise PatchRejected(
                R.POST_APPLY_VIOLATION,
                f"git diff shows +{added}/-{removed}, "
                f"validated +{stats.lines_added}/-{stats.lines_removed}",
            )
        for path, expected in expected_sha256.items():
            actual_sha = sha256_bytes(workspace.read_bytes(path))
            if actual_sha != expected:
                raise PatchRejected(
                    R.POST_APPLY_VIOLATION, f"{path}: content differs from the validated result"
                )
```

## `build_block_edits` — `app/services/patching/block_replacement.py:39-85`

Kaynak blok tam eşleşmesi (exact-v1).

```python
def build_block_edits(output: BlockReplacementOutput, bases: Mapping[str, str]) -> list[FileEdit]:
    """``bases`` maps already policy-checked, normalised paths to verified base content."""
    grouped: dict[str, list[tuple[str, str]]] = {}
    for change in output.changes:
        path = change.path.strip()
        if path not in bases:
            raise PatchRejected(
                PatchRejectionCode.FILE_NOT_IN_CONTEXT, f"{path} was not provided as editable"
            )
        grouped.setdefault(path, []).append((change.old_block, change.new_block))

    edits: list[FileEdit] = []
    for path, changes in grouped.items():
        original = bases[path]
        newline = dominant_newline(original)
        spans: list[tuple[int, int, str]] = []
        for number, (old_raw, new_raw) in enumerate(changes, start=1):
            old = _to_newline(old_raw, newline)
            new = _to_newline(new_raw, newline)
            if old == new:
                raise PatchRejected(
                    PatchRejectionCode.NO_OP_CHANGE,
                    f"{path} change #{number}: old and new are equal",
                )
            found = _occurrences(original, old)
            if not found:
                raise PatchRejected(
                    PatchRejectionCode.BLOCK_NOT_FOUND,
                    f"{path} change #{number}: old_block does not occur in the base file",
                )
            if len(found) > 1:
                raise PatchRejected(
                    PatchRejectionCode.BLOCK_AMBIGUOUS,
                    f"{path} change #{number}: old_block occurs {len(found)} times",
                )
            spans.append((found[0], found[0] + len(old), new))
        spans.sort()
        for (_s1, end1, _n1), (start2, _e2, _n2) in itertools.pairwise(spans):
            if start2 < end1:
                raise PatchRejected(
                    PatchRejectionCode.OVERLAPPING_CHANGES, f"{path}: changes overlap"
                )
        updated = original
        for start, end, new in reversed(spans):
            updated = updated[:start] + new + updated[end:]
        edits.append(FileEdit(path=path, original=original, new=updated))
    return edits
```

## `check_syntax` — `app/services/patching/safe_apply.py:204-224`

ast sözdizimi kontrolü (yalnızca safe-v2, final r3 kol C).

```python
def check_syntax(path: str, original: str, updated: str) -> None:
    """A Python file that parsed before the patch must still parse after it."""
    if not path.endswith(".py"):
        return
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            ast.parse(original)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return  # already broken (e.g. a SYNTAX_ERROR case): nothing to compare against
        try:
            ast.parse(updated)
        except SyntaxError as exc:
            raise PatchRejected(
                R.SYNTAX_ERROR_AFTER_PATCH,
                f"{path}: patched file does not parse ({exc.msg} at line {exc.lineno})",
            ) from exc
        except (ValueError, RecursionError, MemoryError) as exc:
            raise PatchRejected(
                R.SYNTAX_ERROR_AFTER_PATCH, f"{path}: patched file does not parse ({exc})"
            ) from exc
```

## `DockerTestRunner._base_args` — `app/infrastructure/docker/test_runner.py:339-376`

Docker güvenlik bayrakları ve kaynak sınırları.

```python
    def _base_args(self, *, network: str, label: str, user: str) -> list[str]:
        cfg = self.config
        return [
            "--label",
            f"{LABEL}=1",
            "--label",
            f"{LABEL}.label={label[:60]}",
            "--network",
            network,
            "--user",
            user,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            f"/tmp:rw,nosuid,nodev,size={cfg.tmpfs_size}",
            "--memory",
            cfg.memory,
            "--memory-swap",
            cfg.memory,
            "--cpus",
            str(cfg.cpus),
            "--pids-limit",
            str(cfg.pids_limit),
            "--ulimit",
            f"fsize={cfg.file_size_limit_bytes}",
            "--ulimit",
            f"nofile={cfg.nofile_limit}:{cfg.nofile_limit}",
            "--log-driver",
            "json-file",
            "--log-opt",
            "max-size=1m",
            "--log-opt",
            "max-file=1",
            "--init",
        ]
```

## `check_evidence` — `app/services/verification.py:115-223`

fail-closed-v1 kanıt kontrolü.

```python
def check_evidence(
    run: Run,
    patches: Sequence[PatchRecord],
    tests: Sequence[TestRecord],
    *,
    commit_sha: str | None,
    patch_sha256: str | None,
) -> EvidenceCheck:
    """Do the stored records prove that ``commit_sha`` is a verified repair of ``run``?

    Mandatory conditions (all must hold):

    1. exactly one baseline test record, on the run's base commit, that reproduced the failure
       (FAILED with >=1 failing test, or COLLECTION_ERROR) and has no infrastructure error;
    2. a patched test record for exactly ``commit_sha``: status PASSED, verdict VERIFIED, exit
       code 0, >=1 test, no failures/errors, no timeout, no infrastructure error, compared
       against that baseline (baseline available and reproduced), every target fixed, no new
       failure, no removed or newly skipped test;
    3. the APPLIED patch record of that test run, whose result commit is ``commit_sha``, whose
       base commit is the baseline commit and whose patch hash is ``patch_sha256``.
    """
    evidence: dict[str, Any] = {"policy": VERIFICATION_POLICY, "commit_sha": commit_sha}
    if not commit_sha or not _SHA1.match(commit_sha):
        return _fail("verified_commit_missing", "no valid verified commit", evidence)
    if not patch_sha256:
        return _fail("patch_hash_missing", "no patch hash recorded", evidence)

    baselines = [t for t in tests if t.kind is TestKind.BASELINE]
    if len(baselines) != 1:
        return _fail("baseline_record_count", f"{len(baselines)} baseline records", evidence)
    baseline = baselines[0]
    evidence.update({"baseline_record_id": baseline.id, "base_commit_sha": baseline.source_ref})
    if baseline.status not in _REPRODUCING or baseline.infra_error_code:
        return _fail(
            "baseline_not_reproduced", f"baseline status {baseline.status.value}", evidence
        )
    if baseline.status is TestRunStatus.FAILED and not (baseline.failed or baseline.errors):
        return _fail("baseline_result_incomplete", "baseline without failing tests", evidence)
    if run.head_sha and baseline.source_ref != run.head_sha:
        return _fail(
            "baseline_identity_mismatch", "baseline commit is not the run commit", evidence
        )

    patched = [t for t in tests if t.kind is TestKind.PATCHED and t.source_ref == commit_sha]
    if not patched:
        return _fail("patched_record_missing", "no test run of the verified commit", evidence)
    final = patched[-1]
    evidence["patched_record_id"] = final.id
    comparison = final.comparison or {}
    targets = set(comparison.get("target_tests") or [])
    fixed = set(comparison.get("fixed_targets") or [])
    # Same semantics as ``testing.results.compare``: a target that errored in the baseline
    # (e.g. a collection error of a whole module) and no longer exists after the patch is not
    # a removed test. Every other target must now pass.
    errored = {
        str(t.get("nodeid"))
        for t in (baseline.failed_tests or [])
        if isinstance(t, dict) and t.get("outcome") == "error"
    }
    unfixed = targets - fixed - errored
    targets_bad = bool(
        unfixed
        or comparison.get("still_failing_targets")
        or (
            baseline.status is TestRunStatus.FAILED
            and targets
            and not (fixed or targets <= errored)
        )
    )
    problems = [
        name
        for name, bad in (
            ("verdict", final.verdict is not RepairVerdict.VERIFIED),
            ("status", final.status is not TestRunStatus.PASSED),
            ("exit_code", final.exit_code != 0),
            ("no_tests", not final.total),
            ("failures", bool(final.failed or final.errors)),
            ("timed_out", bool(final.timed_out)),
            ("infra_error", bool(final.infra_error_code)),
            ("baseline_link", final.baseline_record_id != baseline.id),
            ("baseline_unavailable", not comparison.get("baseline_available")),
            ("baseline_unreproduced", comparison.get("baseline_reproduced") is not True),
            ("new_failures", bool(comparison.get("new_failures"))),
            ("removed_tests", bool(comparison.get("removed_tests"))),
            ("newly_skipped", bool(comparison.get("newly_skipped"))),
            ("targets_not_fixed", targets_bad),
        )
        if bad
    ]
    if problems:
        return _fail("patched_result_invalid", ",".join(problems), evidence)

    patch = next((p for p in patches if p.id == final.patch_record_id), None)
    if patch is None:
        return _fail("patch_record_missing", "patched test run has no patch record", evidence)
    evidence.update({"patch_record_id": patch.id, "patch_sha256": patch.patch_sha256})
    patch_problems = [
        name
        for name, bad in (
            ("outcome", patch.outcome is not PatchOutcome.APPLIED or not patch.applied),
            ("result_commit", patch.result_commit_sha != commit_sha),
            ("base_commit", patch.base_commit_sha != baseline.source_ref),
            ("patch_hash", patch.patch_sha256 != patch_sha256),
        )
        if bad
    ]
    if patch_problems:
        return _fail("patch_identity_mismatch", ",".join(patch_problems), evidence)
    return EvidenceCheck(True, None, "", evidence)
```

## `fit_analysis_context` — `app/services/prompt_budget.py:136-173`

Tam istem bütçesi: kısaltma ve kritik bağlamın korunması.

```python
def fit_analysis_context(
    classification: Classification,
    context: RepositoryContext,
    budget: PromptBudget,
    render: Callable[[RepositoryContext], Sequence[ChatMessage]],
) -> tuple[RepositoryContext, PromptFit]:
    """Drop non-critical snippets from the end until the rendered prompt fits."""
    locations = critical_locations(classification)
    present = [loc for loc in locations if any(_contains(s, loc) for s in context.snippets)]
    fit = PromptFit(
        stage="analysis",
        limit=budget.limit,
        critical_locations=[f"{p}:{n}" for p, n in present],
    )
    snippets = list(context.snippets)
    current = context
    tokens = budget.count(render(current))
    fit.tokens_initial = tokens
    while tokens > budget.limit:
        removable = [
            i for i, s in enumerate(snippets) if not any(_contains(s, loc) for loc in present)
        ]
        if not removable:
            fit.ok = False
            fit.reason = (
                f"prompt needs {tokens} tokens > limit {budget.limit} even with only the "
                "critical error context"
                if snippets
                else f"prompt needs {tokens} tokens > limit {budget.limit} without any context"
            )
            break
        victim = snippets.pop(removable[-1])
        fit.removed.append(f"{victim.path}:{victim.start_line}-{victim.end_line}")
        fit.steps += 1
        current = _with_snippets(context, snippets)
        tokens = budget.count(render(current))
    fit.tokens_final = tokens
    return current, fit
```

## `TrialMemoryMonitor.gate` — `app/benchmark/memory_guard.py:129-135`

memory-guard-v2: LLM çağrısı / test öncesi bellek kapısı.

```python
    def gate(self, phase: str) -> None:
        """v1 rule on a fresh reading before a new heavy operation; raises on failure."""
        check = check_memory(self.guard, self._probe, self._sleep)
        entry = {"phase": phase, "at_s": round(self._clock() - self._started, 3), **check}
        self.gates.append(entry)
        if not check["ok"]:
            raise MemoryPressureAbort(phase, entry)
```

## `GitBranchPublisher.push` — `app/infrastructure/git/publisher.py:74-113`

Yalnızca self-healing/* dalına push; force/merge yok.

```python
    def push(self, workspace_path: str, commit_sha: str, branch: str) -> None:
        if not _SHA_RE.fullmatch(commit_sha):
            raise PushRefusedError("commit must be a full 40-character SHA")
        if (
            not is_repair_branch(branch)
            or not is_safe_branch_name(branch)
            or branch in _FORBIDDEN_BRANCHES
            or branch == self._default_branch()
        ):
            raise PushRefusedError(f"refusing to push to {branch!r}: not a repair branch")
        runner = self._runner_factory()
        path = Path(workspace_path)

        def git(args: list[str]) -> str:
            return runner.run(args, cwd=path).text.strip()

        try:
            current = git(["symbolic-ref", "--quiet", "--short", "HEAD"])
            head = git(["rev-parse", "HEAD"])
            dirty = git(["status", "--porcelain", "--untracked-files=all"])
        except GitError as exc:
            raise PushRefusedError(f"workspace unusable: {exc.message}") from exc
        if current != branch:
            raise PushRefusedError(f"workspace is on {current!r}, expected {branch!r}")
        if head != commit_sha:
            raise PushRefusedError("workspace HEAD differs from the verified commit")
        if dirty:
            raise PushRefusedError("workspace has uncommitted changes after testing")

        refspec = f"{commit_sha}:refs/heads/{branch}"  # no leading "+": never a force update
        try:
            runner.run(
                ["push", "--porcelain", "--no-verify", "--no-follow-tags", self._url, refspec],
                cwd=path,
                env_extra=self._auth_env(),
            )
        except GitTimeoutError as exc:
            raise PushTransientError(f"git push timed out: {exc.message}") from exc
        except GitCommandError as exc:
            raise _classify(exc) from exc
```
