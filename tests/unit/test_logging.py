from __future__ import annotations

import json
import logging

import pytest

from app.core.logging import (
    ContextFilter,
    JsonFormatter,
    RedactingFilter,
    TextFormatter,
    configure_logging,
    request_id_var,
    run_id_var,
)
from app.core.security import register_secrets

TOKEN = "ghp_" + "Q" * 36


def _record(msg: str, *args: object, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("test", logging.INFO, __file__, 1, msg, args, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def _process(record: logging.LogRecord) -> logging.LogRecord:
    ContextFilter().filter(record)
    RedactingFilter().filter(record)
    return record


def test_message_and_args_are_redacted() -> None:
    record = _process(_record("token is %s", TOKEN))
    assert TOKEN not in record.getMessage()
    assert record.args is None


def test_extra_string_fields_are_redacted() -> None:
    record = _process(_record("calling api", url=f"https://x:{TOKEN}@host/"))
    assert TOKEN not in record.__dict__["url"]


def test_exception_text_is_redacted() -> None:
    try:
        raise RuntimeError(f"bad credentials {TOKEN}")
    except RuntimeError:
        import sys

        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    _process(record)
    assert record.exc_info is None
    assert record.exc_text is not None
    assert TOKEN not in record.exc_text
    assert "RuntimeError" in record.exc_text


def test_context_ids_attached_and_explicit_extra_wins() -> None:
    req_token = request_id_var.set("req-1")
    run_token = run_id_var.set("run-ctx")
    try:
        record = _process(_record("x"))
        assert record.__dict__["request_id"] == "req-1"
        assert record.__dict__["run_id"] == "run-ctx"
        explicit = _process(_record("x", run_id="run-explicit"))
        assert explicit.__dict__["run_id"] == "run-explicit"
    finally:
        request_id_var.reset(req_token)
        run_id_var.reset(run_token)


def test_json_formatter_outputs_structured_record() -> None:
    record = _process(_record("run status changed", run_id="r1", to_status="TESTING"))
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "run status changed"
    assert payload["run_id"] == "r1"
    assert payload["to_status"] == "TESTING"
    assert payload["level"] == "INFO"
    assert "request_id" not in payload  # None values omitted


def test_text_formatter_includes_ids() -> None:
    record = _process(_record("hello", run_id="r9"))
    line = TextFormatter().format(record)
    assert "run_id=r9" in line
    assert line.endswith("hello")


def test_configure_logging_is_idempotent_and_redacts(capsys: pytest.CaptureFixture[str]) -> None:
    register_secrets(["registered-secret-value"])
    configure_logging("INFO", "json")
    configure_logging("INFO", "json")
    root = logging.getLogger()
    ours = [h for h in root.handlers if h.get_name() == "self_healing_agent"]
    assert len(ours) == 1
    logging.getLogger("app.test").info("secret is registered-secret-value and %s", TOKEN)
    out = capsys.readouterr().out
    assert "registered-secret-value" not in out
    assert TOKEN not in out
    assert "REDACTED" in out
