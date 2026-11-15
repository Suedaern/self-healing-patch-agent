from __future__ import annotations

import hashlib
import hmac

import pytest

from app.core.security import compute_github_signature, verify_github_signature

SECRET = "It's a Secret to Everybody"
BODY = b"Hello, World!"
# Reference vector from GitHub's documentation on validating webhook deliveries.
GITHUB_DOC_SIGNATURE = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"


def test_matches_github_reference_vector() -> None:
    assert compute_github_signature(SECRET, BODY) == GITHUB_DOC_SIGNATURE
    assert verify_github_signature(SECRET, BODY, GITHUB_DOC_SIGNATURE)


def test_uppercase_hex_and_whitespace_tolerated() -> None:
    assert verify_github_signature(SECRET, BODY, "  " + GITHUB_DOC_SIGNATURE.upper() + " ")


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "sha256=",
        "sha1=" + hashlib.sha1(BODY).hexdigest(),  # noqa: S324 - legacy header format
        GITHUB_DOC_SIGNATURE[7:],  # missing prefix
        "sha256=" + "0" * 64,  # wrong digest
        "sha256=" + "z" * 64,  # not hex
        GITHUB_DOC_SIGNATURE + "00",  # too long
    ],
)
def test_invalid_headers_rejected(header: str | None) -> None:
    assert not verify_github_signature(SECRET, BODY, header)


def test_body_tampering_detected() -> None:
    assert not verify_github_signature(SECRET, BODY + b" ", GITHUB_DOC_SIGNATURE)


def test_wrong_secret_rejected() -> None:
    assert not verify_github_signature("other", BODY, GITHUB_DOC_SIGNATURE)


def test_empty_secret_never_verifies() -> None:
    signature = "sha256=" + hmac.new(b"", BODY, "sha256").hexdigest()
    assert not verify_github_signature("", BODY, signature)
