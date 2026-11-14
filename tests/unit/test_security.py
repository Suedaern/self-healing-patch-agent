from __future__ import annotations

import pytest

from app.core.security import (
    REDACTED,
    constant_time_equals,
    redact_secrets,
    register_secrets,
)


@pytest.mark.parametrize(
    "secret",
    [
        "ghp_" + "A1b2C3d4E5" * 4,
        "gho_" + "z" * 36,
        "github_pat_" + "11ABCDEFG_" * 5,
        "sk-" + "a" * 40,
        "sk-proj-" + "B" * 40,
        "AKIAIOSFODNN7EXAMPLE",
        "xoxb-1234567890-abcdefghij",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ],
)
def test_known_token_formats_are_masked(secret: str) -> None:
    out = redact_secrets(f"before {secret} after")
    assert secret not in out
    assert out.startswith("before ")
    assert out.endswith(" after")
    assert REDACTED in out


@pytest.mark.parametrize(
    ("text", "leak"),
    [
        ("password=hunter2hunter", "hunter2hunter"),
        ("DB_PASSWORD: 's3cr3t-value'", "s3cr3t-value"),
        ("api_key = abcdef123456", "abcdef123456"),
        ("export GITHUB_TOKEN=plainvalue123", "plainvalue123"),
        ("Authorization: Bearer abcdefghijklmnopqrstuvwxyz", "abcdefghijklmnopqrstuvwxyz"),
        ("https://user:p4ssw0rd@github.com/o/r.git", "p4ssw0rd"),
    ],
)
def test_key_value_secrets_masked_but_key_kept(text: str, leak: str) -> None:
    out = redact_secrets(text)
    assert leak not in out
    assert REDACTED in out


def test_private_key_block_masked() -> None:
    text = "x\n-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nabc\n-----END RSA PRIVATE KEY-----\ny"
    out = redact_secrets(text)
    assert "MIIEow" not in out
    assert out == f"x\n{REDACTED}\ny"


def test_registered_secret_masked_anywhere() -> None:
    register_secrets(["my-custom-webhook-secret", "", "short"])
    out = redact_secrets("value=my-custom-webhook-secret; short stays")
    assert "my-custom-webhook-secret" not in out
    assert "short stays" in out  # too-short values are not registered


def test_ordinary_text_untouched() -> None:
    text = 'File "app/main.py", line 3\n    def broken(:\nSyntaxError: invalid syntax'
    assert redact_secrets(text) == text
    assert redact_secrets("") == ""


def test_emails_masked_only_on_request() -> None:
    text = "author: jane.doe@example.com"
    assert redact_secrets(text) == text
    assert "jane.doe" not in redact_secrets(text, mask_emails=True)


@pytest.mark.parametrize(
    ("provided", "expected", "result"),
    [
        ("abc", "abc", True),
        ("abc", "abd", False),
        ("", "abc", False),
        (None, "abc", False),
        ("abc", None, False),
        (None, None, False),
        ("ğüş", "ğüş", True),
    ],
)
def test_constant_time_equals(provided: str | None, expected: str | None, result: bool) -> None:
    assert constant_time_equals(provided, expected) is result
