"""Token counters: chars estimate, GGUF metadata reader and the Qwen2 byte-level BPE."""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path
from typing import Any

import pytest

from app.services.token_counter import (
    BpeTokenizer,
    CharEstimate,
    TokenizerLoadError,
    chat_prompt_text,
    load_context_tokenizer,
    read_gguf_metadata,
)


def _string(value: str) -> bytes:
    data = value.encode("utf-8")
    return struct.pack("<Q", len(data)) + data


def _value(kind: int, value: Any) -> bytes:
    if kind == 8:
        return _string(value)
    if kind == 9:
        item_kind, items = value
        return (
            struct.pack("<I", item_kind)
            + struct.pack("<Q", len(items))
            + b"".join(_value(item_kind, i) for i in items)
        )
    fmt = {4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q"}[kind]
    return struct.pack(fmt, value)


def write_gguf(path: Path, entries: list[tuple[str, int, Any]], *, version: int = 3) -> Path:
    blob = b"GGUF" + struct.pack("<I", version) + struct.pack("<QQ", 0, len(entries))
    for key, kind, value in entries:
        blob += _string(key) + struct.pack("<I", kind) + _value(kind, value)
    path.write_bytes(blob + b"\x00" * 64)  # stands in for tensor data (never read)
    return path


# Byte-level "unicode" spellings: "Ġ" is the space byte.
TOKENS = ["a", "b", "c", "ab", "Ġ", "Ġab", "Ċ", "<|im_start|>", "<|im_end|>"]
TYPES = [1, 1, 1, 1, 1, 1, 1, 3, 3]
MERGES = ["a b", "Ġ ab"]


def _tokenizer_entries(model: str = "gpt2", pre: str = "qwen2") -> list[tuple[str, int, Any]]:
    return [
        ("general.architecture", 8, "qwen2"),
        ("general.alignment", 4, 32),
        ("tokenizer.ggml.model", 8, model),
        ("tokenizer.ggml.pre", 8, pre),
        ("tokenizer.ggml.tokens", 9, (8, TOKENS)),
        ("tokenizer.ggml.token_type", 9, (5, TYPES)),
        ("tokenizer.ggml.merges", 9, (8, MERGES)),
    ]


def test_char_estimate() -> None:
    assert CharEstimate().count("abcde") == 2
    assert CharEstimate(3.0).count("abcdef") == 2
    assert CharEstimate().name == "estimate-chars/4"
    assert CharEstimate(3.5).name == "estimate-chars/3.5"


def test_bpe_merges_and_control_tokens(tmp_path: Path) -> None:
    tok = BpeTokenizer.from_gguf(write_gguf(tmp_path / "t.gguf", _tokenizer_entries()))
    assert tok.count("ab ab") == 2  # "ab" + "Ġab"
    assert tok.count("abc") == 2  # "ab" + "c" (no merge for "ab c")
    assert tok.count("<|im_start|>ab<|im_end|>") == 3
    assert tok.count("") == 0
    assert tok.name.startswith("qwen2-bpe:")
    assert len(tok.vocab_sha256) == 64
    again = BpeTokenizer.from_gguf(tmp_path / "t.gguf")
    assert again.vocab_sha256 == tok.vocab_sha256


def test_chat_prompt_layout() -> None:
    text = chat_prompt_text("SYS", "USER")
    assert text == (
        "<|im_start|>system\nSYS<|im_end|>\n<|im_start|>user\nUSER<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


def test_metadata_reader_returns_only_requested_keys(tmp_path: Path) -> None:
    path = write_gguf(tmp_path / "m.gguf", _tokenizer_entries())
    meta = read_gguf_metadata(path, ["tokenizer.ggml.pre", "general.alignment"])
    assert meta == {"tokenizer.ggml.pre": "qwen2", "general.alignment": 32}


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"NOPE" + b"\x00" * 20, "not a GGUF file"),
        (b"GGUF" + struct.pack("<I", 9) + b"\x00" * 16, "unsupported GGUF version"),
        (b"GGUF" + struct.pack("<I", 3), "unexpected end"),
        (b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, 1 << 20), "too many"),
    ],
)
def test_malformed_files_raise_a_controlled_error(
    tmp_path: Path, content: bytes, message: str
) -> None:
    path = tmp_path / "bad.gguf"
    path.write_bytes(content)
    with pytest.raises(TokenizerLoadError, match=message):
        BpeTokenizer.from_gguf(path)


def test_unknown_value_type_and_oversized_values_are_rejected(tmp_path: Path) -> None:
    bad_type = b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, 1)
    bad_type += _string("k") + struct.pack("<I", 99)
    (tmp_path / "t.gguf").write_bytes(bad_type)
    with pytest.raises(TokenizerLoadError, match="unknown GGUF value type"):
        read_gguf_metadata(tmp_path / "t.gguf", ["k"])
    long_string = b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, 1)
    long_string += struct.pack("<Q", 1 << 40)
    (tmp_path / "s.gguf").write_bytes(long_string)
    with pytest.raises(TokenizerLoadError, match="string too long"):
        read_gguf_metadata(tmp_path / "s.gguf", ["k"])
    nested = b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, 1)
    nested += _string("k") + struct.pack("<I", 9) + struct.pack("<I", 9) + struct.pack("<Q", 1)
    nested += struct.pack("<I", 8) + struct.pack("<Q", 0)
    (tmp_path / "n.gguf").write_bytes(nested)
    with pytest.raises(TokenizerLoadError, match="nested"):
        read_gguf_metadata(tmp_path / "n.gguf", ["k"])


def test_missing_file_and_wrong_tokenizer_family(tmp_path: Path) -> None:
    with pytest.raises(TokenizerLoadError, match="cannot read"):
        BpeTokenizer.from_gguf(tmp_path / "absent.gguf")
    path = write_gguf(tmp_path / "llama.gguf", _tokenizer_entries(model="llama", pre="default"))
    with pytest.raises(TokenizerLoadError, match="only the qwen2"):
        BpeTokenizer.from_gguf(path)
    with pytest.raises(TokenizerLoadError, match="incomplete"):
        BpeTokenizer([], [], [])


@pytest.mark.skipif(
    not os.environ.get("SHPA_QWEN_GGUF"),
    reason="set SHPA_QWEN_GGUF to a local Qwen2.5 GGUF file to check real token counts",
)
def test_real_qwen_tokenizer_counts() -> None:  # pragma: no cover - environment dependent
    tok = BpeTokenizer.from_gguf(os.environ["SHPA_QWEN_GGUF"])
    assert tok.count("Hello world") == 2
    assert tok.count("<|im_start|>user\nhi<|im_end|>") == 5


def test_optional_context_tokenizer_loader(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert load_context_tokenizer(None) is None
    assert load_context_tokenizer("") is None
    assert load_context_tokenizer(str(tmp_path / "absent.gguf")) is None
    assert "using estimates only" in caplog.text
    good = write_gguf(tmp_path / "ok.gguf", _tokenizer_entries())
    loaded = load_context_tokenizer(str(good))
    assert loaded is not None
    assert loaded.count("ab") == 1


def _ollama_tree(root: Path, digest: str = "a" * 64, *, extra_layer: str | None = None) -> Path:
    blob = root / "blobs" / f"sha256-{digest}"
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"GGUF")
    layers = [{"mediaType": "application/vnd.ollama.image.model", "digest": f"sha256:{digest}"}]
    if extra_layer:
        layers.append(
            {
                "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
                "digest": f"sha256:{extra_layer}",
            }
        )
    manifest = root / "manifests" / "registry.ollama.ai" / "library" / "qwen2.5" / "3b"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"layers": layers}), encoding="utf-8")
    return blob


def test_resolve_ollama_gguf_finds_and_verifies_the_local_blob(tmp_path: Path) -> None:
    from app.services.token_counter import resolve_ollama_gguf

    blob = _ollama_tree(tmp_path, extra_layer="b" * 64)
    assert resolve_ollama_gguf("qwen2.5:3b", models_dir=tmp_path) == blob
    assert resolve_ollama_gguf("qwen2.5:3b", models_dir=tmp_path, expected_digest="b" * 64) == blob
    with pytest.raises(TokenizerLoadError, match="installed digest"):
        resolve_ollama_gguf("qwen2.5:3b", models_dir=tmp_path, expected_digest="c" * 64)
    with pytest.raises(TokenizerLoadError, match="not installed"):
        resolve_ollama_gguf("qwen2.5:7b", models_dir=tmp_path)
    with pytest.raises(TokenizerLoadError, match="invalid model name"):
        resolve_ollama_gguf("../etc:passwd", models_dir=tmp_path)
    blob.unlink()
    with pytest.raises(TokenizerLoadError, match="blob missing"):
        resolve_ollama_gguf("qwen2.5:3b", models_dir=tmp_path)


def test_resolve_ollama_gguf_rejects_unreadable_manifests(tmp_path: Path) -> None:
    from app.services.token_counter import resolve_ollama_gguf

    manifest = tmp_path / "manifests" / "registry.ollama.ai" / "library" / "m" / "latest"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{not json", encoding="utf-8")
    with pytest.raises(TokenizerLoadError, match="unreadable manifest"):
        resolve_ollama_gguf("m", models_dir=tmp_path)
    manifest.write_text(
        json.dumps(
            {"layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "md5:x"}]}
        ),
        encoding="utf-8",
    )
    with pytest.raises(TokenizerLoadError, match="unexpected layer digest"):
        resolve_ollama_gguf("m", models_dir=tmp_path)
