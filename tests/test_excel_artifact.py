"""Filesystem integration tests with synthetic workbooks only."""

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager
import ctypes
import errno
import os
from pathlib import Path
import threading
from unittest.mock import Mock
import zipfile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet import _writer

import excel_artifact as artifacts

windows_only = pytest.mark.skipif(
    os.name != "nt", reason="Needs the file locks of Windows"
)
SHARE_NOTHING, SHARE_READING = 0, 1


def open_in_another_program(path, share):
    """Return what closes the file, opened with Windows sharing rules."""
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW(str(path), 0x80000000, share, None, 3, 0x80, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    return lambda: kernel32.CloseHandle(ctypes.c_void_p(handle))


def write_value(target, value):
    book = Workbook()
    book.active["A1"] = value
    book.active["B2"] = "=1+1"
    book.active.merge_cells("C3:D3")
    try:
        artifacts.save_workbook(book, target)
    finally:
        book.close()


def read_value(path):
    book = load_workbook(path)
    try:
        assert book.active["B2"].value == "=1+1"
        assert "C3:D3" in book.active.merged_cells
        return book.active["A1"].value
    finally:
        book.close()


@pytest.mark.parametrize("executor", [ThreadPoolExecutor, ProcessPoolExecutor])
def test_concurrent_writers_keep_complete_artifacts_and_previous_version(
    tmp_path, executor
):
    target = tmp_path / "concurrent.xlsx"
    with executor(max_workers=3) as pool:
        list(pool.map(write_value, [target] * 6, range(6)))
    assert read_value(target) in range(6)
    assert read_value(tmp_path / "concurrent.last-valid.xlsx") in range(6)
    assert not list(tmp_path.glob("*.pending.xlsx"))


def test_copy_preserves_exact_bytes_and_last_valid(tmp_path):
    source, target = tmp_path / "source.xlsx", tmp_path / "target.xlsx"
    write_value(source, "new")
    write_value(target, "previous")
    previous = target.read_bytes()
    artifacts.copy_workbook(source, target)
    assert target.read_bytes() == source.read_bytes()
    assert (tmp_path / "target.last-valid.xlsx").read_bytes() == previous


@pytest.mark.parametrize(
    "failure", ["write", "invalid_zip", "invalid_workbook", "replace", "backup"]
)
def test_failed_publish_preserves_previous_and_cleans_temporary(
    tmp_path, monkeypatch, failure
):
    target = tmp_path / "target.xlsx"
    write_value(target, "previous")
    previous = target.read_bytes()
    book = Workbook()
    if failure == "write":
        book.save = Mock(side_effect=OSError("disk failure"))
    elif failure == "invalid_zip":
        book.save = lambda stream: stream.write(b"incomplete zip")
    elif failure == "invalid_workbook":

        def invalid_workbook(path):
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("invalid.xml", "<invalid/>")

        book.save = invalid_workbook
    else:
        real_replace = artifacts.os.replace

        def fail_replace(source, destination):
            if failure == "backup" or Path(destination) == target:
                raise PermissionError("file in use")
            real_replace(source, destination)

        monkeypatch.setattr(artifacts.os, "replace", fail_replace)
    with pytest.raises((OSError, zipfile.BadZipFile, KeyError)):
        artifacts.save_workbook(book, target)
    book.close()
    assert target.read_bytes() == previous
    assert not list(tmp_path.glob("*.pending.xlsx"))


def test_corrupt_destination_is_not_overwritten_and_backup_is_preserved(tmp_path):
    target = tmp_path / "target.xlsx"
    write_value(target, "first")
    write_value(target, "second")
    backup = (tmp_path / "target.last-valid.xlsx").read_bytes()
    target.write_bytes(b"evidence")
    with pytest.raises(zipfile.BadZipFile):
        write_value(target, "third")
    assert target.read_bytes() == b"evidence"
    assert (tmp_path / "target.last-valid.xlsx").read_bytes() == backup


def test_crc_failure_is_rejected(tmp_path, monkeypatch):
    target = tmp_path / "target.xlsx"
    write_value(target, "valid")
    monkeypatch.setattr(zipfile.ZipFile, "testzip", lambda _self: "bad.xml")
    with pytest.raises(zipfile.BadZipFile, match="CRC"):
        artifacts.validate_xlsx(target)


def test_lock_release_after_exception_allows_retry(tmp_path):
    target = tmp_path / "target.xlsx"
    with pytest.raises(RuntimeError), artifacts.artifact_lock(target):
        raise RuntimeError("failure")
    write_value(target, "retry")
    assert read_value(target) == "retry"


def test_a_brief_lock_on_replace_is_retried(tmp_path, monkeypatch):
    import excel_artifact

    real_replace = excel_artifact.os.replace
    calls = []

    def locked_twice(source, destination):
        calls.append(destination)
        if len(calls) <= 2:
            raise PermissionError("locked by the indexer")
        real_replace(source, destination)

    monkeypatch.setattr(excel_artifact.os, "replace", locked_twice)
    monkeypatch.setattr(excel_artifact, "_REPLACE_DELAY", 0)
    source = tmp_path / "a.tmp"
    source.write_bytes(b"x")
    excel_artifact._replace(source, tmp_path / "a.xlsx")
    assert (tmp_path / "a.xlsx").read_bytes() == b"x"
    assert len(calls) == 3


def test_a_file_kept_open_still_raises_after_the_retries(tmp_path, monkeypatch):
    import excel_artifact

    def always_locked(source, destination):
        raise PermissionError("Excel has it open")

    monkeypatch.setattr(excel_artifact.os, "replace", always_locked)
    monkeypatch.setattr(excel_artifact, "_REPLACE_DELAY", 0)
    import pytest

    with pytest.raises(PermissionError):
        excel_artifact._replace(tmp_path / "a.tmp", tmp_path / "a.xlsx")


@windows_only
@pytest.mark.parametrize("place", ["sheet", "pending", "destination", "lock"])
def test_a_brief_windows_lock_does_not_stop_the_save(tmp_path, monkeypatch, place):
    target = tmp_path / "target.xlsx"
    write_value(target, "previous")
    locked = []

    def scan(path):
        """What an antivirus does with a file that has just been written."""
        if not locked:
            locked.append(path)
            close = open_in_another_program(path, SHARE_NOTHING)
            threading.Timer(0.25, close).start()

    if place == "sheet":
        create = _writer.create_temporary_file

        def create_and_scan(suffix=""):
            path = create(suffix)
            scan(path)
            return path

        monkeypatch.setattr(_writer, "create_temporary_file", create_and_scan)
    elif place == "pending":
        temporary_xlsx = artifacts._temporary_xlsx

        @contextmanager
        def scanned_temporary(destination):
            with temporary_xlsx(destination) as temporary:
                scan(temporary)
                yield temporary

        monkeypatch.setattr(artifacts, "_temporary_xlsx", scanned_temporary)
    else:
        scan(target if place == "destination" else f"{target}.lock")

    write_value(target, "new")

    assert locked
    assert read_value(target) == "new"
    assert not list(tmp_path.glob("*.pending.xlsx"))


@windows_only
def test_a_workbook_open_in_excel_is_still_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "_REPLACE_DELAY", 0)
    target = tmp_path / "target.xlsx"
    write_value(target, "previous")
    close = open_in_another_program(target, SHARE_READING)
    try:
        with pytest.raises(PermissionError):
            write_value(target, "new")
    finally:
        close()
    assert read_value(target) == "previous"
    assert not list(tmp_path.glob("*.pending.xlsx"))


@pytest.mark.parametrize(
    "problem",
    [OSError(errno.ENOSPC, "No space left on device"), ValueError("unsupported value")],
    ids=["disk_full", "bad_value"],
)
def test_an_error_halfway_reaches_the_caller_and_leaves_no_temporary(
    tmp_path, monkeypatch, problem
):
    """openpyxl leaves its archive open; Windows then refused to remove the
    temporary and that PermissionError was announced as "Excel abierto"."""
    target = tmp_path / "target.xlsx"
    write_value(target, "previous")
    monkeypatch.setattr(
        "openpyxl.writer.excel.write_stylesheet", Mock(side_effect=problem)
    )
    with pytest.raises(type(problem)) as caught:
        write_value(target, "new")
    assert caught.value is problem
    assert read_value(target) == "previous"
    assert not list(tmp_path.glob("*.pending.xlsx"))
