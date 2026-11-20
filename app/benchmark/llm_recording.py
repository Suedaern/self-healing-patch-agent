"""Per-call LLM measurements for benchmark trials, and the model warm-up.

``RecordingProvider`` wraps the provider a trial uses and records every call (latency, the
provider-reported phase timings, tokens, or the error code) without changing behaviour. The
summary is stored with the trial; LLM timeouts are therefore counted separately from test and
dependency-installation timeouts.

The warm-up sends one tiny request before a model's first measured trial, so the cold model
load is recorded on its own (``warmup``) and not mixed into the first trial's latency. A later
reload (e.g. after Ollama's keep-alive expired) stays visible through per-call ``load`` times.
Values that a provider does not report are stored as ``None``, never estimated.

FAZ 8C-2D-1 additions (both optional; without them the recorder behaves and records exactly as
before):

* ``prompt-diag-v1`` (``PromptDiagnostics``): the exact token count of the full prompt (local
  tokenizer, chat template included), the configured context window and output reserve and the
  provider's reported prompt count are stored per call, with an explicit diagnosis. Ollama's
  ``prompt_eval_count`` excludes a cached prefix, so a lower provider count after an earlier
  call of the same session is NOT treated as truncation; a missing provider count is never
  evidence. ``prompt_truncation_suspected`` is a suspicion flag, not a proof, and is never
  mapped to a model decline or a wrong analysis. Behaviour is unchanged (measurement only).
* ``gate``: a callable run before every call (memory-guard-v2); it may raise to stop the trial
  before a new heavy operation starts.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from collections.abc import Callable

from app.llm.base import (
    ChatMessage,
    GenerationConfig,
    LLMError,
    LLMProvider,
    LLMRequest,
    LLMResponse,
)
from app.benchmark.config import PROMPT_DIAGNOSTICS_VERSION
from app.services.token_counter import TokenCounter, chat_messages_text


@dataclass(frozen=True, slots=True)
class PromptDiagnostics:
    """Exact prompt-size measurement for one model (prompt-diag-v1)."""

    counter: TokenCounter
    num_ctx: int
    reserve_output: int  # the configured output limit (num_predict)

    def measure(self, request: LLMRequest) -> int:
        return self.counter.count(
            chat_messages_text([(m.role, m.content) for m in request.messages])
        )

    def diagnose(
        self, exact: int, provider: int | None, *, cache_possible: bool
    ) -> dict[str, Any]:
        exceeds = exact > self.num_ctx
        if provider is None:
            count, diagnosis = "missing", "provider_count_missing"
        elif provider == exact:
            count, diagnosis = "equal", "consistent"
        elif provider > exact:
            count, diagnosis = "higher", "provider_count_higher"
        elif cache_possible:
            count, diagnosis = "lower", "provider_count_lower_prompt_cache_possible"
        else:
            count, diagnosis = "lower", "provider_count_lower_without_cache"
        if exceeds:
            diagnosis = "exceeds_context_window"
        suspected = exceeds or diagnosis == "provider_count_lower_without_cache"
        return {
            "version": PROMPT_DIAGNOSTICS_VERSION,
            "exact_prompt_tokens": exact,
            "num_ctx": self.num_ctx,
            "reserve_output": self.reserve_output,
            "output_space_tokens": self.num_ctx - exact,
            "exceeds_context_window": exceeds,
            "output_reserve_violated": exact > self.num_ctx - self.reserve_output,
            "provider_prompt_tokens": provider,
            "provider_count": count,
            "prompt_cache_possible": cache_possible,
            "prompt_truncation_suspected": suspected,
            "diagnosis": diagnosis,
        }

# Asks for JSON: providers run in JSON mode, and a non-JSON prompt in JSON mode can make a
# model emit whitespace until the output limit.
WARMUP_PROMPT = 'Return exactly this JSON object and nothing else: {"status": "ready"}'


@dataclass(slots=True)
class CallRecord:
    latency_ms: int | None
    timings_ms: dict[str, int] | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    error_code: str | None = None
    # FAZ 7C-0: when the call started (UTC ISO), the full request identity (messages, schema,
    # generation parameters) and the response text hash -> "same input, different output" can
    # be measured across trials. Hashes only: no prompt or output text is stored here.
    started_at: str | None = None
    input_sha256: str | None = None
    output_sha256: str | None = None
    # FAZ 7C-1.5: position among ALL LLM calls of the execution session and whether the
    # identical request was the immediately preceding call (prompt-cache covariate).
    global_sequence: int | None = None
    same_input_as_previous_call: bool | None = None
    # FAZ 7D-1: identity of the logical call and every PHYSICAL HTTP request made for it
    # (retries included). ``None`` = the provider does not expose HTTP requests (e.g. mocks).
    call_id: str | None = None
    http_attempts: list[dict[str, Any]] | None = None
    # FAZ 8C-2D-1 prompt-diag-v1 (only when configured; omitted from as_dict otherwise)
    prompt_diagnostics: dict[str, Any] | None = None

    @property
    def http_requests(self) -> int | None:
        return len(self.http_attempts) if self.http_attempts is not None else None

    @property
    def client_overhead_ms(self) -> int | None:
        """Client-measured latency minus the provider-reported total (connection set-up,
        HTTP, JSON); ``None`` unless both are known."""
        total = (self.timings_ms or {}).get("total")
        if self.latency_ms is None or total is None:
            return None
        return self.latency_ms - total

    def as_dict(self) -> dict[str, Any]:
        data = self._base_dict()
        if self.prompt_diagnostics is not None:
            data["prompt_diagnostics"] = self.prompt_diagnostics
        return data

    def _base_dict(self) -> dict[str, Any]:
        return {
            "latency_ms": self.latency_ms,
            "timings_ms": self.timings_ms,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "error_code": self.error_code,
            "started_at": self.started_at,
            "input_sha256": self.input_sha256,
            "output_sha256": self.output_sha256,
            "client_overhead_ms": self.client_overhead_ms,
            "global_sequence": self.global_sequence,
            "same_input_as_previous_call": self.same_input_as_previous_call,
            "call_id": self.call_id,
            "http_requests": self.http_requests,
            "http_attempts": self.http_attempts,
        }


@dataclass(slots=True)
class CallSequence:
    """Session-wide call order shared by all trials of one execution session.

    ``reset()`` marks a model unload: the next call cannot reuse any cached prompt."""

    count: int = 0
    last_input: str | None = None

    def next(self, input_sha256: str) -> tuple[int, bool]:
        self.count += 1
        same = self.last_input == input_sha256
        self.last_input = input_sha256
        return self.count, same

    def reset(self) -> None:
        self.last_input = None


def request_sha256(request: LLMRequest, config: GenerationConfig, model: str) -> str:
    """Identity of everything that determines the model's output for one call."""
    payload = {
        "model": model,
        "messages": [m.model_dump() for m in request.messages],
        "json_schema": request.json_schema,
        "config": config.model_dump(mode="json", exclude={"timeout_seconds"}),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class CallLog:
    calls: list[CallRecord] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        """Aggregates over the calls; a timing sum is ``None`` unless every successful call
        reported it (partial sums would understate the time)."""
        ok = [c for c in self.calls if c.error_code is None]
        errors: dict[str, int] = {}
        for call in self.calls:
            if call.error_code is not None:
                errors[call.error_code] = errors.get(call.error_code, 0) + 1

        def total(key: str) -> int | None:
            values = [(c.timings_ms or {}).get(key) for c in ok]
            if not ok or any(v is None for v in values):
                return None
            return sum(v for v in values if v is not None)

        observed = [c for c in self.calls if c.http_attempts is not None]
        http_known = bool(self.calls) and len(observed) == len(self.calls)
        diagnosed = [c.prompt_diagnostics for c in self.calls if c.prompt_diagnostics is not None]
        extra: dict[str, Any] = {}
        if diagnosed:
            extra = {
                "prompt_diagnostics_version": PROMPT_DIAGNOSTICS_VERSION,
                "prompt_truncation_suspected_calls": sum(
                    1 for d in diagnosed if d["prompt_truncation_suspected"]
                ),
                "prompt_exceeds_context_window_calls": sum(
                    1 for d in diagnosed if d["exceeds_context_window"]
                ),
                "max_exact_prompt_tokens": max(d["exact_prompt_tokens"] for d in diagnosed),
            }
        return {
            **extra,
            "calls": len(self.calls),
            "failed_calls": len(self.calls) - len(ok),
            # FAZ 7D-1: logical calls vs physical HTTP requests (None if not observable)
            "http_requests": sum(c.http_requests or 0 for c in observed) if http_known else None,
            "http_retries": sum((c.http_requests or 1) - 1 for c in observed) if http_known else None,
            "calls_retried_then_ok": sum(
                1 for c in ok if c.http_attempts is not None and len(c.http_attempts) > 1
            )
            if http_known
            else None,
            "errors": dict(sorted(errors.items())),
            "timeouts": errors.get("llm_timeout", 0),
            "latency_ms": sum(c.latency_ms or 0 for c in self.calls) if self.calls else None,
            "load_ms": total("load"),
            "prompt_eval_ms": total("prompt_eval"),
            "eval_ms": total("eval"),
            "provider_total_ms": total("total"),
            "client_overhead_ms": _sum_known([c.client_overhead_ms for c in ok]),
            "max_load_ms": max(
                ((c.timings_ms or {}).get("load", 0) for c in ok if c.timings_ms), default=None
            ),
            "per_call": [c.as_dict() for c in self.calls],
        }


def _sum_known(values: list[int | None]) -> int | None:
    """Sum, or ``None`` if there are no values or any is unknown (no partial sums)."""
    if not values or any(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


class RecordingProvider:
    """Transparent ``LLMProvider`` decorator that appends one ``CallRecord`` per call."""

    def __init__(
        self,
        inner: LLMProvider,
        log: CallLog,
        sequence: CallSequence | None = None,
        *,
        diagnostics: PromptDiagnostics | None = None,
        gate: Callable[[str], None] | None = None,
    ) -> None:
        self._inner = inner
        self._log = log
        self._sequence = sequence
        self._diagnostics = diagnostics
        self._gate = gate

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def config(self) -> GenerationConfig:
        return self._inner.config

    def generate(self, request: LLMRequest) -> LLMResponse:
        if self._gate is not None:
            self._gate("llm_call")  # may stop the trial before a new heavy operation
        exact = self._diagnostics.measure(request) if self._diagnostics else None
        # Ollama keeps only the previous prompt's prefix cached (cleared by a model unload)
        cache_possible = self._sequence is not None and self._sequence.last_input is not None
        started_at = datetime.now(UTC).isoformat()
        input_sha = request_sha256(request, self._inner.config, self._inner.model)
        position, same = self._sequence.next(input_sha) if self._sequence else (None, None)
        call_id = uuid.uuid4().hex
        attempts: list[dict[str, Any]] | None = None
        observe = getattr(self._inner, "set_attempt_observer", None)
        if callable(observe):
            attempts = []
            sink = attempts

            def collect(record: dict[str, Any]) -> None:
                sink.append({"call_id": call_id, **record})

            observe(collect)
        started = time.monotonic()
        try:
            response = self._inner.generate(request)
        except LLMError as exc:
            self._log.calls.append(
                CallRecord(
                    latency_ms=round((time.monotonic() - started) * 1000),
                    error_code=exc.code,
                    started_at=started_at,
                    input_sha256=input_sha,
                    global_sequence=position,
                    same_input_as_previous_call=same,
                    call_id=call_id,
                    http_attempts=attempts,
                    prompt_diagnostics=self._diagnose(exact, None, cache_possible),
                )
            )
            raise
        finally:
            if callable(observe):
                observe(None)
        self._log.calls.append(
            CallRecord(
                latency_ms=response.latency_ms,
                timings_ms=response.provider_timings_ms,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                started_at=started_at,
                input_sha256=input_sha,
                output_sha256=hashlib.sha256(response.text.encode("utf-8")).hexdigest(),
                global_sequence=position,
                same_input_as_previous_call=same,
                call_id=call_id,
                http_attempts=attempts,
                prompt_diagnostics=self._diagnose(exact, response.input_tokens, cache_possible),
            )
        )
        return response

    def _diagnose(
        self, exact: int | None, provider: int | None, cache_possible: bool
    ) -> dict[str, Any] | None:
        if self._diagnostics is None or exact is None:
            return None
        return self._diagnostics.diagnose(exact, provider, cache_possible=cache_possible)

    def close(self) -> None:
        self._inner.close()


def warm_up(
    provider: LLMProvider, *, now_iso: str, sequence: CallSequence | None = None
) -> dict[str, Any]:
    """One untimed-for-results request; returns what the cold start cost (or why it failed)."""
    log = CallLog()
    recorder = RecordingProvider(provider, log, sequence)
    request = LLMRequest(messages=[ChatMessage(role="user", content=WARMUP_PROMPT)])
    status = "ok"
    try:
        recorder.generate(request)
    except LLMError:
        status = "failed"
    finally:
        provider.close()
    call = log.calls[0] if log.calls else CallRecord(latency_ms=None)
    return {
        "at": now_iso,
        "status": status,
        "latency_ms": call.latency_ms,
        "load_ms": (call.timings_ms or {}).get("load"),
        "provider_total_ms": (call.timings_ms or {}).get("total"),
        "client_overhead_ms": call.client_overhead_ms,
        "error_code": call.error_code,
        "http_requests": call.http_requests,
        "http_attempts": call.http_attempts,
    }
