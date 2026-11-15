from __future__ import annotations

import stat
import zipfile

import pytest

from app.domain.ci import WorkflowJob
from app.services.log_archive import (
    ArchiveLimitError,
    ArchiveLimits,
    LogArchiveError,
    UnsafeArchiveError,
    parse_workflow_logs,
    read_log_archive,
)
from tests.helpers import TOKEN, github_log_zip, jobs_json, make_zip, make_zip_infos


def _jobs(**kwargs: str) -> list[WorkflowJob]:
    return [WorkflowJob.model_validate(j) for j in jobs_json(**kwargs)["jobs"]]


# ------------------------------------------------------------------ valid archives
def test_reads_text_entries_and_normalizes() -> None:
    data = make_zip({"0_job.txt": "\ufeffline1\r\nline2\r", "job/": "", "img.png": b"\x89PNG"})
    entries = read_log_archive(data)
    assert [(e.path, e.text) for e in entries] == [("0_job.txt", "line1\nline2\n")]


def test_invalid_utf8_is_replaced_not_fatal() -> None:
    [entry] = read_log_archive(make_zip({"0_job.txt": b"ok \xff\xfe end"}))
    assert entry.text.startswith("ok ")
    assert entry.text.endswith(" end")


def test_parse_structure_and_failed_job_matching() -> None:
    logs = parse_workflow_logs(github_log_zip("test"), workflow_run_id=42, jobs=_jobs())
    assert logs.matched_failed_jobs
    [job] = logs.jobs
    assert job.name == "test"
    assert job.failed
    assert job.conclusion == "failure"
    assert [(s.number, s.name, s.failed) for s in job.steps] == [
        (1, "Set up job", False),
        (3, "Run pytest", True),
    ]
    assert "AssertionError" in job.content
    assert logs.failed_jobs == [job]
    assert logs.archive_bytes > 0
    assert logs.uncompressed_bytes > 0


def test_successful_jobs_dropped_when_failure_matched() -> None:
    data = make_zip({"0_test.txt": "boom", "1_lint.txt": "ok"})
    jobs = [
        *_jobs(),
        WorkflowJob(id=8, name="lint", conclusion="success"),
    ]
    logs = parse_workflow_logs(data, workflow_run_id=1, jobs=jobs)
    assert [j.name for j in logs.jobs] == ["test"]
    keep = parse_workflow_logs(data, workflow_run_id=1, jobs=jobs, keep_successful_jobs=True)
    assert sorted(j.name for j in keep.jobs) == ["lint", "test"]


def test_unmatched_jobs_are_all_kept_and_flagged() -> None:
    data = make_zip({"0_Build (3.13).txt": "error", "1_other.txt": "x"})
    logs = parse_workflow_logs(data, workflow_run_id=1, jobs=[])
    assert not logs.matched_failed_jobs
    assert sorted(j.name for j in logs.jobs) == ["Build (3.13)", "other"]
    assert logs.failed_jobs == []


def test_matrix_job_names_match_after_normalization() -> None:
    data = make_zip({"0_test (3.13, ubuntu).txt": "fail"})
    jobs = [WorkflowJob(id=1, name="test (3.13, ubuntu)", conclusion="failure")]
    logs = parse_workflow_logs(data, workflow_run_id=1, jobs=jobs)
    assert logs.matched_failed_jobs


def test_job_without_top_level_file_uses_steps() -> None:
    data = make_zip({"build/1_a.txt": "A", "build/2_b.txt": "B"})
    [job] = parse_workflow_logs(data, workflow_run_id=1, jobs=[]).jobs
    assert job.content == "A\nB"


def test_secrets_are_redacted_in_structured_logs() -> None:
    data = make_zip({"0_test.txt": f"token {TOKEN}", "test/1_x.txt": "password=hunter2hunter"})
    logs = parse_workflow_logs(data, workflow_run_id=1, jobs=[])
    dumped = logs.model_dump_json()
    assert TOKEN not in dumped
    assert "hunter2hunter" not in dumped


def test_empty_archive() -> None:
    logs = parse_workflow_logs(make_zip({}), workflow_run_id=1, jobs=[])
    assert logs.jobs == []
    assert not logs.matched_failed_jobs


# ------------------------------------------------------------------ corrupt archives
@pytest.mark.parametrize("data", [b"", b"not a zip", b"PK\x03\x04garbage", b"\x00" * 100])
def test_not_a_zip(data: bytes) -> None:
    with pytest.raises(LogArchiveError, match="valid ZIP"):
        read_log_archive(data)


def test_truncated_zip() -> None:
    data = github_log_zip()
    with pytest.raises(LogArchiveError):
        read_log_archive(data[: len(data) // 2])


def test_corrupted_entry_data() -> None:
    data = bytearray(make_zip({"0_job.txt": "x" * 5000}))
    # Flip bytes inside the compressed payload (after the 30-byte local header + name).
    for i in range(50, 80):
        data[i] ^= 0xFF
    with pytest.raises(LogArchiveError):
        read_log_archive(bytes(data))


# ------------------------------------------------------------------ unsafe entries
@pytest.mark.parametrize(
    "name",
    [
        "../evil.txt",
        "job/../../evil.txt",
        "/etc/passwd.txt",
        "C:/Windows/evil.txt",
        "c:evil.txt",
        "..\\evil.txt",
        "job\\..\\evil.txt",
    ],
)
def test_path_traversal_rejected(name: str) -> None:
    info = zipfile.ZipInfo(name)
    with pytest.raises(UnsafeArchiveError):
        read_log_archive(make_zip_infos([(info, b"x")]))


def test_symlink_entry_rejected() -> None:
    info = zipfile.ZipInfo("0_job.txt")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(UnsafeArchiveError, match="symlink"):
        read_log_archive(make_zip_infos([(info, b"/etc/passwd")]))


def test_encrypted_entry_rejected() -> None:
    data = bytearray(make_zip({"0_job.txt": "secret"}, compression=zipfile.ZIP_STORED))
    # Set the "encrypted" general-purpose bit in the local and central directory headers.
    data[6] |= 0x01
    central = data.rfind(b"PK\x01\x02")
    data[central + 8] |= 0x01
    with pytest.raises(UnsafeArchiveError, match="encrypted"):
        read_log_archive(bytes(data))


def test_duplicate_entries_rejected() -> None:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # zipfile warns on duplicate names
        data = make_zip_infos(
            [(zipfile.ZipInfo("0_job.txt"), b"a"), (zipfile.ZipInfo("0_job.txt"), b"b")]
        )
    with pytest.raises(UnsafeArchiveError, match="duplicate"):
        read_log_archive(data)


def test_nul_in_name_cannot_smuggle_an_entry() -> None:
    # zipfile truncates names at the first NUL ("a\x00b.txt" -> "a"); the truncated,
    # extension-less entry is ignored instead of being read as a log file.
    data = make_zip_infos([(zipfile.ZipInfo("a\x00b.txt"), b"x")])
    assert read_log_archive(data) == []


# ------------------------------------------------------------------ limits
def test_archive_size_limit() -> None:
    data = github_log_zip()
    with pytest.raises(ArchiveLimitError, match="archive is"):
        read_log_archive(data, ArchiveLimits(max_archive_bytes=len(data) - 1))


def test_entry_count_limit() -> None:
    data = make_zip({f"{i}_job.txt": "x" for i in range(5)})
    with pytest.raises(ArchiveLimitError, match="entries"):
        read_log_archive(data, ArchiveLimits(max_entries=4))


def test_declared_entry_size_limit() -> None:
    data = make_zip({"0_job.txt": "x" * 2000})
    with pytest.raises(ArchiveLimitError, match="declares"):
        read_log_archive(data, ArchiveLimits(max_entry_bytes=1000))


def test_total_uncompressed_limit() -> None:
    data = make_zip({"0_a.txt": "x" * 600, "1_b.txt": "y" * 600})
    with pytest.raises(ArchiveLimitError, match="total"):
        read_log_archive(data, ArchiveLimits(max_total_uncompressed_bytes=1000))


def test_zip_bomb_ratio_rejected() -> None:
    data = make_zip({"0_bomb.txt": b"\x00" * (5 * 1024 * 1024)})
    assert len(data) < 50_000  # highly compressible
    with pytest.raises(ArchiveLimitError, match="ratio"):
        read_log_archive(data)


def test_lying_header_is_caught_by_actual_size() -> None:
    """Declared file_size says 10 bytes, actual data is larger: limit enforced on real bytes."""
    data = bytearray(make_zip({"0_job.txt": "x" * 4000}, compression=zipfile.ZIP_STORED))
    limits = ArchiveLimits(max_entry_bytes=1000)
    # Patch declared uncompressed size (local header offset 22, central header offset 24).
    data[22:26] = (10).to_bytes(4, "little")
    central = data.rfind(b"PK\x01\x02")
    data[central + 24 : central + 28] = (10).to_bytes(4, "little")
    with pytest.raises(LogArchiveError):
        read_log_archive(bytes(data), limits)
