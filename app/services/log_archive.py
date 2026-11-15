"""Safe processing of GitHub Actions log archives (ZIP).

The archive is untrusted input. It is never extracted to disk; entries are read in memory
with hard limits on archive size, entry count, per-entry and total *actual* decompressed
size, and compression ratio (zip-bomb protection). Path traversal, absolute paths,
symlinks, encrypted and duplicate entries reject the whole archive.

GitHub layout::

    <n>_<job name>.txt              full log of a job
    <job name>/<n>_<step name>.txt  log of one step of that job
"""

from __future__ import annotations

import io
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass

from app.core.security import redact_secrets
from app.domain.ci import JobLog, StepLog, WorkflowJob, WorkflowLogs

_CHUNK = 64 * 1024
_RATIO_CHECK_MIN_BYTES = 1024 * 1024
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_ORDERED_NAME_RE = re.compile(r"^(\d+)_(.+)\.txt$")


class LogArchiveError(Exception):
    code = "log_archive_invalid"


class UnsafeArchiveError(LogArchiveError):
    code = "log_archive_unsafe"


class ArchiveLimitError(LogArchiveError):
    code = "log_archive_limit_exceeded"


@dataclass(frozen=True, slots=True)
class ArchiveLimits:
    max_archive_bytes: int = 50 * 1024 * 1024
    max_total_uncompressed_bytes: int = 200 * 1024 * 1024
    max_entry_bytes: int = 50 * 1024 * 1024
    max_entries: int = 1000
    max_compression_ratio: int = 200


@dataclass(frozen=True, slots=True)
class ArchiveEntry:
    path: str
    text: str


def _check_entry_name(name: str) -> None:
    if not name or "\x00" in name:
        raise UnsafeArchiveError("archive entry with empty name or NUL byte")
    if "\\" in name:
        raise UnsafeArchiveError(f"archive entry uses backslashes: {name!r}")
    if name.startswith("/") or _DRIVE_RE.match(name):
        raise UnsafeArchiveError(f"absolute path in archive: {name!r}")
    if any(part == ".." for part in name.split("/")):
        raise UnsafeArchiveError(f"path traversal in archive: {name!r}")


def _check_entry_type(info: zipfile.ZipInfo) -> None:
    if info.flag_bits & 0x1:
        raise UnsafeArchiveError(f"encrypted archive entry: {info.filename!r}")
    mode = (info.external_attr >> 16) & 0xFFFF
    if mode and stat.S_ISLNK(mode):
        raise UnsafeArchiveError(f"symlink in archive: {info.filename!r}")


def _check_declared_sizes(info: zipfile.ZipInfo, limits: ArchiveLimits) -> None:
    if info.file_size > limits.max_entry_bytes:
        raise ArchiveLimitError(f"entry {info.filename!r} declares {info.file_size} bytes")
    if info.file_size >= _RATIO_CHECK_MIN_BYTES:
        ratio = info.file_size / max(info.compress_size, 1)
        if ratio > limits.max_compression_ratio:
            raise ArchiveLimitError(
                f"entry {info.filename!r} compression ratio {ratio:.0f} exceeds limit"
            )


def _decode(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    return text.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")


def read_log_archive(data: bytes, limits: ArchiveLimits | None = None) -> list[ArchiveEntry]:
    """Validate and read all ``.txt`` entries of a log archive into memory."""
    limits = limits or ArchiveLimits()
    if len(data) > limits.max_archive_bytes:
        raise ArchiveLimitError(f"archive is {len(data)} bytes (limit {limits.max_archive_bytes})")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, EOFError) as exc:
        raise LogArchiveError("not a valid ZIP archive") from exc

    entries: list[ArchiveEntry] = []
    total = 0
    with archive:
        infos = archive.infolist()
        if len(infos) > limits.max_entries:
            raise ArchiveLimitError(
                f"archive has {len(infos)} entries (limit {limits.max_entries})"
            )
        seen: set[str] = set()
        for info in infos:
            name = info.filename
            _check_entry_name(name)
            _check_entry_type(info)
            if name in seen:
                raise UnsafeArchiveError(f"duplicate archive entry: {name!r}")
            seen.add(name)
            if info.is_dir() or not name.endswith(".txt"):
                continue
            _check_declared_sizes(info, limits)

            buffer = bytearray()
            try:
                with archive.open(info) as handle:
                    while chunk := handle.read(_CHUNK):
                        buffer.extend(chunk)
                        # Enforce on ACTUAL bytes: declared sizes can lie.
                        if len(buffer) > limits.max_entry_bytes:
                            raise ArchiveLimitError(f"entry {name!r} exceeds size limit")
                        if total + len(buffer) > limits.max_total_uncompressed_bytes:
                            raise ArchiveLimitError("archive exceeds total uncompressed limit")
            except LogArchiveError:
                raise
            except (
                zipfile.BadZipFile,
                zlib.error,
                EOFError,
                NotImplementedError,
                RuntimeError,
                OSError,
            ) as exc:
                raise LogArchiveError(f"corrupt archive entry {name!r}") from exc
            total += len(buffer)
            entries.append(ArchiveEntry(path=name, text=_decode(bytes(buffer))))
    return entries


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def parse_workflow_logs(
    data: bytes,
    *,
    workflow_run_id: int,
    jobs: list[WorkflowJob],
    limits: ArchiveLimits | None = None,
    keep_successful_jobs: bool = False,
) -> WorkflowLogs:
    """Turn a log archive into structured, redacted ``WorkflowLogs``.

    Jobs are matched to the API job list by normalized name to mark failed jobs and steps.
    If nothing matches, every job is kept (``matched_failed_jobs=False``) rather than
    risking dropping the failing log.
    """
    entries = read_log_archive(data, limits)
    uncompressed = sum(len(e.text.encode("utf-8")) for e in entries)

    job_texts: dict[str, str] = {}
    step_texts: dict[str, list[tuple[int, str, str]]] = {}
    for entry in entries:
        parts = entry.path.split("/")
        if len(parts) == 1:
            match = _ORDERED_NAME_RE.match(parts[0])
            job_name = match.group(2) if match else parts[0].removesuffix(".txt")
            job_texts[job_name] = entry.text
        elif len(parts) == 2:
            match = _ORDERED_NAME_RE.match(parts[1])
            if match:
                step_texts.setdefault(parts[0], []).append(
                    (int(match.group(1)), match.group(2), entry.text)
                )
        # Deeper nesting is not produced by GitHub; ignored.

    api_by_name = {_normalize(j.name): j for j in jobs}
    names = list(dict.fromkeys([*job_texts, *step_texts]))
    built: list[JobLog] = []
    for name in names:
        api_job = api_by_name.get(_normalize(name))
        failed_numbers = {s.number for s in api_job.failed_steps} if api_job else set()
        steps = [
            StepLog(
                number=number,
                name=step_name,
                content=redact_secrets(text),
                failed=number in failed_numbers,
            )
            for number, step_name, text in sorted(step_texts.get(name, []))
        ]
        content = job_texts.get(name)
        if content is None:
            content = "\n".join(s.content for s in steps)
        built.append(
            JobLog(
                name=api_job.name if api_job else name,
                content=redact_secrets(content),
                steps=steps,
                failed=bool(api_job and api_job.is_failed),
                conclusion=api_job.conclusion if api_job else None,
            )
        )

    matched = any(j.failed for j in built)
    if matched and not keep_successful_jobs:
        built = [j for j in built if j.failed]
    return WorkflowLogs(
        workflow_run_id=workflow_run_id,
        jobs=built,
        archive_bytes=len(data),
        uncompressed_bytes=uncompressed,
        matched_failed_jobs=matched,
    )
