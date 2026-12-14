# EK-A.2 Pydantic DTO ve yapılandırılmış çıktı kodu

Gerçek kaynak koddan değiştirilmeden alınmış parçalar. Başlıktaki satır aralıkları, paketin oluşturulduğu commit'teki dosyaya aittir (SHA-256: excerpts_index.json).

## `AnalysisResult` — `app/agents/output_models.py:26-38`

Analiz ajanının çıktı DTO'su: alan kısıtları ve enum'lar.

```python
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
```

## `ValidatedAnalysis` — `app/agents/output_models.py:41-47`

Doğrulanmış analiz kaydı.

```python
class ValidatedAnalysis(BaseModel):
    model_config = ConfigDict(frozen=True)

    result: AnalysisResult
    classifier_category: ErrorType
    final_category: ErrorType
    warnings: list[str] = Field(default_factory=list)
```

## `analysis_json_schema` — `app/agents/output_models.py:81-82`

Ollama `format` alanına verilen JSON şemasının üretimi.

```python
def analysis_json_schema() -> dict[str, Any]:
    return _inline_refs(AnalysisResult.model_json_schema())
```

## `extract_json_object` — `app/agents/output_models.py:106-125`

Model metninden JSON nesnesinin çıkarılması; geçersiz çıktı hatası.

```python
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
```

## `validate_json_model` — `app/agents/output_models.py:96-103`

Pydantic doğrulaması ve hata mesajı.

```python
def validate_json_model[M: BaseModel](model: type[M], data: dict[str, Any]) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems = sorted(
            {f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['type']}" for e in exc.errors()}
        )
        raise OutputValidationError("schema violation: " + "; ".join(problems[:8])) from exc
```

## `PatchRejectionCode` — `app/services/patching/models.py:24-53`

Yama ret kodları (güvenlik ve uygulama).

```python
class PatchRejectionCode(StrEnum):
    SCHEMA_INVALID = "schema_invalid"
    NO_EDITABLE_FILES = "no_editable_files"
    PATH_UNSAFE = "path_unsafe"
    SENSITIVE_FILE = "sensitive_file"
    WORKFLOW_FILE = "workflow_file"
    GIT_METADATA = "git_metadata"
    FILE_NOT_IN_CONTEXT = "file_not_in_context"
    TEST_FILE_FORBIDDEN = "test_file_forbidden"
    FILE_NOT_FOUND = "file_not_found"
    SPECIAL_FILE = "special_file"
    BINARY_FILE = "binary_file"
    UNSUPPORTED_OPERATION = "unsupported_operation"  # create / delete / rename / mode change
    BLOCK_NOT_FOUND = "block_not_found"
    BLOCK_AMBIGUOUS = "block_ambiguous"
    OVERLAPPING_CHANGES = "overlapping_changes"
    NO_OP_CHANGE = "no_op_change"
    DIFF_MALFORMED = "diff_malformed"
    DIFF_CONTEXT_MISMATCH = "diff_context_mismatch"
    DIFF_HEADER_MISMATCH = "diff_header_mismatch"
    TARGET_MISMATCH = "target_mismatch"
    LIMIT_EXCEEDED = "limit_exceeded"
    DUPLICATE_PATCH = "duplicate_patch"
    BASE_CHANGED = "base_changed"
    POST_APPLY_VIOLATION = "post_apply_violation"
    # apply policy safe-v2 (FAZ 8C-1C)
    BLOCK_OUTSIDE_SHOWN_CONTEXT = "block_outside_shown_context"
    SYNTAX_ERROR_AFTER_PATCH = "syntax_error_after_patch"
    # marker escape reversible-v2 (FAZ 8C-2D-1)
    MARKER_ESCAPE_INVALID = "marker_escape_invalid"
```

## `_Output` — `app/services/patching/models.py:64-80`

Yama çıktısı ortak alanları.

```python
class _Output(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    target_files: list[str] = Field(max_length=20)
    rationale: str = Field(min_length=1, max_length=4000)
    related_error_category: ErrorType
    declined: bool = Field(
        default=False, description="True if no safe, minimal patch can be produced"
    )
    decline_reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _changes_unless_declined(self) -> Self:
        changes = getattr(self, "changes", [])
        if not self.declined and (not changes or not self.target_files):
            raise ValueError("changes and target_files are required unless declined=true")
        return self
```

## `BlockChange` — `app/services/patching/models.py:83-88`

Blok değiştirme DTO'su (deneylerde kullanılan biçim).

```python
class BlockChange(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    path: str = Field(min_length=1, max_length=1024)
    old_block: str = Field(min_length=1, max_length=MAX_BLOCK_CHARS)
    new_block: str = Field(max_length=MAX_BLOCK_CHARS)
```

## `BlockReplacementOutput` — `app/services/patching/models.py:98-100`

Blok değiştirme çıktısı.

```python
class BlockReplacementOutput(_Output):
    patch_format: Literal["block_replacement"]
    changes: list[BlockChange] = Field(default_factory=list, max_length=50)
```

## `DiffChange` — `app/services/patching/models.py:91-95`

Unified diff değişikliği (deneylerde kullanılmadı).

```python
class DiffChange(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    path: str = Field(min_length=1, max_length=1024)
    diff: str = Field(min_length=1, max_length=MAX_DIFF_CHARS)
```

## `UnifiedDiffOutput` — `app/services/patching/models.py:103-105`

Unified diff çıktısı (deneylerde kullanılmadı).

```python
class UnifiedDiffOutput(_Output):
    patch_format: Literal["unified_diff"]
    changes: list[DiffChange] = Field(default_factory=list, max_length=20)
```

## `call_structured` — `app/agents/structured.py:60-100`

Geçersiz çıktı yönetimi: doğrulama, sınırlı JSON onarım turu, bütçe kontrolü.

```python
def call_structured[T](
    provider: LLMProvider,
    messages: Sequence[ChatMessage],
    *,
    schema: dict[str, Any],
    parse: Callable[[str], T],
    repair_template: Template,
    repair_attempts: int,
    budget: PromptBudget | None = None,
) -> StructuredOutcome[T]:
    outcome: StructuredOutcome[T] = StructuredOutcome()
    conversation = list(messages)
    for attempt in range(repair_attempts + 1):
        outcome.json_attempts = attempt + 1
        if budget is not None:
            conversation, refused = _fit_request(conversation, budget, outcome, attempt)
            if refused is not None:
                outcome.provider_error = refused
                return outcome
        try:
            response = provider.generate(LLMRequest(messages=conversation, json_schema=schema))
        except LLMError as exc:
            outcome.provider_error = exc
            return outcome
        outcome.stats.add(response)
        outcome.raw_outputs.append(response.text)
        try:
            outcome.value = parse(response.text)
            outcome.invalid_reason = None
            return outcome
        except OutputValidationError as exc:
            outcome.invalid_reason = exc.reason
            logger.warning(
                "llm output rejected", extra={"reason": exc.reason, "attempt": attempt + 1}
            )
            conversation = [
                *conversation,
                ChatMessage(role="assistant", content=response.text[:_MAX_ASSISTANT_ECHO]),
                ChatMessage(role="user", content=repair_template.substitute(error=exc.reason)),
            ]
    return outcome
```
