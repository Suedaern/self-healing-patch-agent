"""Token counting for context budgets: estimates and an exact Qwen2 tokenizer.

Two kinds of counters share the ``TokenCounter`` protocol:

- ``CharEstimate``: ``ceil(chars / divisor)``. ``divisor=4`` is the historical estimate of
  context builders v1/v2 (``estimate_tokens``); it is kept unchanged for them.
- ``BpeTokenizer``: the byte-level BPE tokenizer of the Qwen2 family (Qwen2.5 3B/7B use the
  same vocabulary), read **read-only** from a GGUF file that is already present locally, e.g.
  an Ollama model blob. Nothing is downloaded and the model itself is never loaded or run.

The pre-tokenizer is the ``qwen2`` pattern of llama.cpp / Hugging Face, written for the
standard ``re`` module: ``\\p{L}`` is ``[^\\W\\d_]`` and ``\\p{N}`` is ``\\d``. For ASCII
source code both are exact; for other scripts they are close approximations. Measured on the
FAZ 8B archive, the count of the rendered chat prompt equals Ollama's ``prompt_eval_count`` for
every single-call analysis record (44/44, see ``docs/context-builder-v3.md``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO, Protocol

__all__ = [
    "BpeTokenizer",
    "CharEstimate",
    "TokenCounter",
    "TokenizerLoadError",
    "chat_messages_text",
    "chat_prompt_text",
    "load_context_tokenizer",
    "resolve_ollama_gguf",
]

logger = logging.getLogger(__name__)


class TokenCounter(Protocol):
    @property
    def name(self) -> str: ...

    def count(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class CharEstimate:
    """``ceil(len(text) / divisor)``; ``divisor=4`` is the v1/v2 estimate."""

    divisor: float = 4.0

    @property
    def name(self) -> str:
        return f"estimate-chars/{self.divisor:g}"

    def count(self, text: str) -> int:
        return math.ceil(len(text) / self.divisor)


class TokenizerLoadError(ValueError):
    """The GGUF file is missing, malformed or has no supported tokenizer."""


# ------------------------------------------------------------------ GGUF metadata (read-only)
_GGUF_MAGIC = b"GGUF"
_SCALARS = {
    0: "<B",
    1: "<b",
    2: "<H",
    3: "<h",
    4: "<I",
    5: "<i",
    6: "<f",
    7: "<?",
    10: "<Q",
    11: "<q",
    12: "<d",
}
_STRING, _ARRAY = 8, 9
_MAX_STRING_BYTES = 1 << 20
_MAX_ARRAY_ITEMS = 1 << 22
_MAX_KV = 1 << 16


def _read_exact(fh: BinaryIO, n: int) -> bytes:
    data = fh.read(n)
    if len(data) != n:
        raise TokenizerLoadError("unexpected end of GGUF file")
    return data


def _unpack(fh: BinaryIO, fmt: str) -> Any:
    return struct.unpack(fmt, _read_exact(fh, struct.calcsize(fmt)))[0]


def _read_string(fh: BinaryIO) -> str:
    n = _unpack(fh, "<Q")
    if n > _MAX_STRING_BYTES:
        raise TokenizerLoadError("GGUF string too long")
    return _read_exact(fh, n).decode("utf-8", "surrogateescape")


def _read_value(fh: BinaryIO, kind: int, depth: int = 0) -> Any:
    if kind == _STRING:
        return _read_string(fh)
    if kind == _ARRAY:
        if depth:
            raise TokenizerLoadError("nested GGUF arrays are not supported")
        item_kind = _unpack(fh, "<I")
        n = _unpack(fh, "<Q")
        if n > _MAX_ARRAY_ITEMS:
            raise TokenizerLoadError("GGUF array too long")
        return [_read_value(fh, item_kind, depth + 1) for _ in range(n)]
    fmt = _SCALARS.get(kind)
    if fmt is None:
        raise TokenizerLoadError(f"unknown GGUF value type {kind}")
    return _unpack(fh, fmt)


def read_gguf_metadata(path: Path, keys: Sequence[str]) -> dict[str, Any]:
    """Selected metadata values from the header of a GGUF file (tensor data is not read)."""
    wanted = set(keys)
    found: dict[str, Any] = {}
    try:
        with path.open("rb") as fh:
            if _read_exact(fh, 4) != _GGUF_MAGIC:
                raise TokenizerLoadError(f"{path.name} is not a GGUF file")
            version = _unpack(fh, "<I")
            if version not in (2, 3):
                raise TokenizerLoadError(f"unsupported GGUF version {version}")
            _unpack(fh, "<Q")  # tensor count
            kv_count = _unpack(fh, "<Q")
            if kv_count > _MAX_KV:
                raise TokenizerLoadError("too many GGUF metadata entries")
            for _ in range(kv_count):
                key = _read_string(fh)
                value = _read_value(fh, _unpack(fh, "<I"))
                if key in wanted:
                    found[key] = value
                    if len(found) == len(wanted):
                        break
    except OSError as exc:
        raise TokenizerLoadError(f"cannot read {path}: {exc}") from exc
    return found


# ------------------------------------------------------------------ byte-level BPE
def _bytes_to_unicode() -> dict[int, str]:
    printable = [
        *range(ord("!"), ord("~") + 1),
        *range(ord("¡"), ord("¬") + 1),
        *range(ord("®"), ord("ÿ") + 1),
    ]
    codes = list(printable)
    extra = 0
    for byte in range(256):
        if byte not in printable:
            printable.append(byte)
            codes.append(256 + extra)
            extra += 1
    return {b: chr(c) for b, c in zip(printable, codes, strict=True)}


_LETTER = r"[^\W\d_]"
QWEN2_PRETOKENIZER = re.compile(
    r"(?i:'s|'t|'re|'ve|'m|'ll|'d)"
    rf"|(?:[^\r\n\w]|_)?{_LETTER}+"
    r"|\d"
    r"| ?(?:[^\s\w]|_)+[\r\n]*"
    r"|\s*[\r\n]+"
    r"|\s+(?!\S)"
    r"|\s+"
)
_CONTROL_TOKEN = 3  # llama.cpp token type of special tokens such as <|im_start|>
_GGUF_KEYS = (
    "tokenizer.ggml.model",
    "tokenizer.ggml.pre",
    "tokenizer.ggml.tokens",
    "tokenizer.ggml.merges",
    "tokenizer.ggml.token_type",
)


class BpeTokenizer:
    """Counts tokens exactly like the Qwen2 tokenizer (no special-token parsing of user data
    beyond the control tokens the chat template itself contains)."""

    def __init__(
        self, tokens: Sequence[str], merges: Sequence[str], token_types: Sequence[int]
    ) -> None:
        if not tokens or not merges or len(token_types) != len(tokens):
            raise TokenizerLoadError("incomplete tokenizer data")
        self._ranks: dict[tuple[str, str], int] = {}
        for rank, merge in enumerate(merges):
            left, sep, right = merge.partition(" ")
            if sep:
                self._ranks[(left, right)] = rank
        specials = sorted(
            (t for t, kind in zip(tokens, token_types, strict=True) if kind == _CONTROL_TOKEN),
            key=lambda t: (-len(t), t),
        )
        self._special = re.compile("|".join(map(re.escape, specials))) if specials else None
        self._byte_map = _bytes_to_unicode()
        digest = hashlib.sha256()
        for item in (*tokens, "\0", *merges):
            digest.update(item.encode("utf-8", "surrogateescape") + b"\n")
        self.vocab_sha256 = digest.hexdigest()
        self._word_tokens = lru_cache(maxsize=65_536)(self._bpe_length)

    @classmethod
    def from_gguf(cls, path: str | Path) -> BpeTokenizer:
        meta = read_gguf_metadata(Path(path), _GGUF_KEYS)
        if meta.get("tokenizer.ggml.model") != "gpt2" or meta.get("tokenizer.ggml.pre") != "qwen2":
            raise TokenizerLoadError(
                "only the qwen2 byte-level BPE tokenizer is supported, got "
                f"{meta.get('tokenizer.ggml.model')!r}/{meta.get('tokenizer.ggml.pre')!r}"
            )
        return cls(
            meta.get("tokenizer.ggml.tokens") or [],
            meta.get("tokenizer.ggml.merges") or [],
            meta.get("tokenizer.ggml.token_type") or [],
        )

    @property
    def name(self) -> str:
        return f"qwen2-bpe:{self.vocab_sha256[:12]}"

    def count(self, text: str) -> int:
        if self._special is None:
            return self._count_plain(text)
        total = 0
        position = 0
        for match in self._special.finditer(text):
            total += self._count_plain(text[position : match.start()]) + 1
            position = match.end()
        return total + self._count_plain(text[position:])

    def _count_plain(self, text: str) -> int:
        byte_map = self._byte_map
        total = 0
        for piece in QWEN2_PRETOKENIZER.findall(text):
            total += self._word_tokens("".join(byte_map[b] for b in piece.encode("utf-8")))
        return total

    def _bpe_length(self, word: str) -> int:
        parts = list(word)
        ranks = self._ranks
        while len(parts) > 1:
            best_rank: int | None = None
            best_index = -1
            for index in range(len(parts) - 1):
                rank = ranks.get((parts[index], parts[index + 1]))
                if rank is not None and (best_rank is None or rank < best_rank):
                    best_rank, best_index = rank, index
            if best_rank is None:
                break
            left, right = parts[best_index], parts[best_index + 1]
            merged: list[str] = []
            index = 0
            while index < len(parts):
                if index < len(parts) - 1 and parts[index] == left and parts[index + 1] == right:
                    merged.append(left + right)
                    index += 2
                else:
                    merged.append(parts[index])
                    index += 1
            parts = merged
        return len(parts)


def load_context_tokenizer(path: str | None) -> BpeTokenizer | None:
    """Optional exact tokenizer for context measurement; any problem -> ``None`` (logged),
    so a missing or unsupported file never stops the pipeline."""
    if not path:
        return None
    try:
        return BpeTokenizer.from_gguf(path)
    except TokenizerLoadError as exc:
        logger.warning("context tokenizer not loaded, using estimates only: %s", exc)
        return None


def chat_prompt_text(system: str, user: str) -> str:
    """The text Ollama's Qwen2.5 chat template renders for one system + one user message."""
    return (
        f"<|im_start|>system\n{system}<|im_end|>\n"
        f"<|im_start|>user\n{user}<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


QWEN_DEFAULT_SYSTEM = "You are Qwen, created by Alibaba Cloud. You are a helpful assistant."


def chat_messages_text(messages: Sequence[tuple[str, str]]) -> str:
    """Ollama's Qwen2.5 chat template for a whole conversation of ``(role, content)`` pairs
    (no tools): system first (the model's default system text if none is given), then every
    user/assistant turn, then the generation prompt for the assistant."""
    system = next((content for role, content in messages if role == "system"), None)
    parts = [f"<|im_start|>system\n{system if system is not None else QWEN_DEFAULT_SYSTEM}"]
    parts.append("<|im_end|>\n")
    turns = [(role, content) for role, content in messages if role != "system"]
    for index, (role, content) in enumerate(turns):
        last = index == len(turns) - 1
        if role == "user":
            parts.append(f"<|im_start|>user\n{content}<|im_end|>\n")
        else:
            parts.append(f"<|im_start|>assistant\n{content}")
            if not last:
                parts.append("<|im_end|>\n")
    if not turns or turns[-1][0] != "assistant":
        parts.append("<|im_start|>assistant\n")
    return "".join(parts)


_OLLAMA_MODEL_LAYER = "application/vnd.ollama.image.model"


def resolve_ollama_gguf(
    model: str, *, models_dir: str | Path | None = None, expected_digest: str | None = None
) -> Path:
    """Local GGUF blob of an installed Ollama model (read-only; nothing is downloaded).

    ``model`` is ``name:tag`` (``library`` namespace) or ``namespace/name:tag``. If
    ``expected_digest`` (the digest Ollama reports) is given, the manifest must contain it."""
    root = Path(models_dir or os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama/models")
    name, _, tag = model.partition(":")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._/-]{0,120}", name) or not re.fullmatch(
        r"[A-Za-z0-9._-]{0,120}", tag
    ):
        raise TokenizerLoadError(f"invalid model name {model!r}")
    namespace, _, short = name.rpartition("/")
    manifest = root / "manifests" / "registry.ollama.ai" / (namespace or "library") / short
    manifest = manifest / (tag or "latest")
    try:
        raw = manifest.read_bytes()
    except OSError as exc:
        raise TokenizerLoadError(f"model {model!r} is not installed locally") from exc
    try:
        layers = json.loads(raw)["layers"]
        digest = next(x["digest"] for x in layers if x.get("mediaType") == _OLLAMA_MODEL_LAYER)
    except (ValueError, KeyError, TypeError, StopIteration) as exc:
        raise TokenizerLoadError(f"model {model!r}: unreadable manifest") from exc
    if expected_digest is not None:
        # The digest Ollama reports (/api/tags) is recorded in the manifest's layer list.
        known = {str(x.get("digest", "")).removeprefix("sha256:") for x in layers}
        if expected_digest not in known and hashlib.sha256(raw).hexdigest() != expected_digest:
            raise TokenizerLoadError(f"model {model!r}: installed digest is not {expected_digest}")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", str(digest)):
        raise TokenizerLoadError(f"model {model!r}: unexpected layer digest")
    blob = root / "blobs" / str(digest).replace(":", "-")
    if not blob.is_file():
        raise TokenizerLoadError(f"model {model!r}: model blob missing")
    return blob
