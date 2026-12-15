"""Updater recovery and disk retention (audit U2, U3 and U4, v1.3.18).

Synthetic installs under tmp_path; no real update is downloaded or applied.
"""

import json
import os
import time
from pathlib import Path

import pytest

import update_download
import updater
from sigeh_product import PRODUCT_ID

REQUIRED = ("SIGEH.exe", "CALCULOS_QT.exe", "SIGEH_Updater.exe")


def make_dist(path: Path, marker: str) -> Path:
    (path / "_internal").mkdir(parents=True)
    for name in REQUIRED:
        (path / name).write_text(marker, encoding="utf-8")
    return path


@pytest.fixture
def station(tmp_path, monkeypatch):
    install = make_dist(tmp_path / "Desktop" / "SIGEH", "v1")
    (install / "recibos").mkdir()
    (install / "recibos" / "recibo-0001.pdf").write_bytes(b"%PDF sintetico")
    storage = tmp_path / "LocalAppData"
    launched = []
    monkeypatch.setattr(updater, "update_storage_root", lambda: storage)
    monkeypatch.setattr(updater, "health_check_install", lambda _install: True)
    monkeypatch.setattr(updater, "start_launcher", lambda path: launched.append(path))
    monkeypatch.setattr(updater.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(updater, "INSTALL_UNLOCK_WAIT_SECONDS", 0)

    def run(version):
        payload = make_dist(tmp_path / f"staging-{version}-{len(launched)}", version)
        manifest = tmp_path / f"manifest-{version}.json"
        manifest.write_text(
            json.dumps(
                {
                    "install_dir": str(install),
                    "payload_dir": str(payload),
                    "version": version,
                    "product": PRODUCT_ID,
                }
            ),
            encoding="utf-8",
        )
        return updater.apply_update(manifest, 0)

    return {"install": install, "storage": storage, "launched": launched, "run": run}


def entry(station):
    return (station["install"] / "SIGEH.exe").read_text(encoding="utf-8")


# U2 ---------------------------------------------------------------------

def test_successive_updates_keep_only_the_latest_backup(station):
    for version in ("1.0.1", "1.0.2", "1.0.3"):
        assert station["run"](version) == 0
    backups = sorted(p.name for p in (station["storage"] / "backup").iterdir())
    assert backups == ["1.0.3"]
    assert entry(station) == "1.0.3"


def test_backup_does_not_duplicate_patient_documents(station):
    assert station["run"]("1.0.1") == 0
    backup = station["storage"] / "backup" / "1.0.1"
    assert (backup / "SIGEH.exe").is_file()
    assert not (backup / "recibos").exists()
    # The PDFs themselves stay in the installation.
    assert (station["install"] / "recibos" / "recibo-0001.pdf").read_bytes() == b"%PDF sintetico"


def test_failed_update_keeps_existing_backups(station, monkeypatch):
    assert station["run"]("1.0.1") == 0
    monkeypatch.setattr(updater, "health_check_install", lambda _install: False)
    assert station["run"]("1.0.2") == 1
    assert (station["storage"] / "backup" / "1.0.1").is_dir()


def test_download_cache_keeps_only_the_current_package(tmp_path):
    old = "a" * 64
    (tmp_path / f"{old}.zip").write_bytes(b"old package")
    (tmp_path / f"{'b' * 64}.part").write_bytes(b"abandoned")
    (tmp_path / "otro.txt").write_text("ajeno", encoding="utf-8")
    data = b"current package"
    digest = __import__("hashlib").sha256(data).hexdigest()
    (tmp_path / f"{digest}.zip").write_bytes(data)
    assert update_download.download_archive("url", digest, tmp_path).read_bytes() == data
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{digest}.zip", "otro.txt"]


def test_old_updater_copies_in_temp_are_removed(tmp_path):
    old, recent = tmp_path / "old-uuid", tmp_path / "recent-uuid"
    for folder in (old, recent):
        folder.mkdir()
        (folder / "SIGEH_Updater.exe").write_bytes(b"x")
    day_ago = time.time() - 2 * 24 * 3600
    os.utime(old, (day_ago, day_ago))
    updater.prune_updater_temp_dirs(tmp_path)
    assert not old.exists() and recent.is_dir()


# U3 ---------------------------------------------------------------------

def test_interrupted_copy_restores_previous_installation(station, monkeypatch):
    def move_interrupted(source, destination):
        # Cross-volume move: copy starts, then the disk fills or a file is locked.
        Path(destination).mkdir()
        (Path(destination) / "SIGEH.exe").write_text("partial", encoding="utf-8")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(updater.shutil, "move", move_interrupted)
    assert station["run"]("1.0.1") == 1
    assert entry(station) == "v1"
    assert station["launched"] == [station["install"]]
    failed = list(station["install"].parent.glob(".SIGEH-failed-*"))
    assert len(failed) == 1 and (failed[0] / "SIGEH.exe").read_text(encoding="utf-8") == "partial"


def test_failed_health_check_restores_previous_installation(station, monkeypatch):
    monkeypatch.setattr(updater, "health_check_install", lambda _install: False)
    assert station["run"]("1.0.1") == 1
    assert entry(station) == "v1"
    assert station["launched"] == [station["install"]]


# U4 ---------------------------------------------------------------------

@pytest.mark.skipif(os.name != "nt", reason="Windows blocks renaming a folder with an open file")
def test_locked_install_reopens_previous_version_once(station):
    pdf = station["install"] / "recibos" / "recibo-0001.pdf"
    with pdf.open("rb"):
        assert station["run"]("1.0.1") == 1
        assert station["launched"] == [station["install"]]
        assert entry(station) == "v1"
        # An older launcher would retry at once; the second failure must not loop.
        assert station["run"]("1.0.1") == 1
    assert station["launched"] == [station["install"]]
    assert not (station["storage"] / "backup").exists()


def test_install_in_use_is_left_untouched_and_reopened(station, monkeypatch):
    def locked(_source, _target):
        raise PermissionError(32, "El proceso no tiene acceso al archivo")

    monkeypatch.setattr(updater.os, "replace", locked)
    assert station["run"]("1.0.1") == 1
    assert entry(station) == "v1"
    assert station["launched"] == [station["install"]]


def test_launcher_postpones_an_update_that_just_failed(station, monkeypatch):
    monkeypatch.setattr(updater, "health_check_install", lambda _install: False)
    station["run"]("1.0.1")
    storage = station["storage"]
    assert updater.recent_failed_update("1.0.1", storage_root=storage)["attempts"] == 1
    assert updater.recent_failed_update("1.0.2", storage_root=storage) is None
    later = time.time() + updater.UPDATE_RETRY_COOLDOWN_SECONDS + 1
    assert updater.recent_failed_update("1.0.1", storage_root=storage, now=later) is None


def test_successful_update_clears_the_failure_record(station, monkeypatch):
    monkeypatch.setattr(updater, "health_check_install", lambda _install: False)
    station["run"]("1.0.1")
    monkeypatch.setattr(updater, "health_check_install", lambda _install: True)
    assert station["run"]("1.0.1") == 0
    assert not updater.failed_update_marker(station["storage"]).exists()


def test_launcher_skips_a_recently_failed_version(monkeypatch):
    lanzador = pytest.importorskip("lanzador")
    opened, logs = [], []
    monkeypatch.setattr(lanzador, "recent_failed_update", lambda _v: {"reason": "bloqueada"})
    monkeypatch.setattr(lanzador, "write_launcher_log", logs.append)

    class Dialog:
        lbl_status = type("Label", (), {"setText": lambda self, _text: None})()

        def launch_main_app(self):
            opened.append(True)

    lanzador.LauncherDialog.start_download(Dialog(), "1.0.1", "url", "a" * 64)
    assert opened == [True]
    assert "1.0.1" in logs[0]

def test_launcher_failure_restores_station_and_documents(station, monkeypatch):
    attempts = []
    def start(path):
        attempts.append(entry(station))
        if len(attempts) == 1:
            raise OSError("synthetic start failure")
    monkeypatch.setattr(updater, "start_launcher", start)
    assert station["run"]("1.9.0") != 0
    assert entry(station) == "v1"
    assert attempts == ["1.9.0", "v1"]
    assert (station["install"] / "recibos/recibo-0001.pdf").is_file()

def test_cleanup_failure_does_not_rollback_running_launcher(station, monkeypatch):
    def failed(*args):
        raise OSError
    monkeypatch.setattr(updater,"prune_update_backups",failed)
    assert station["run"]("1.9.1")==0
    assert entry(station)=="1.9.1"

def test_install_with_no_existing_directory(station):
    install=station["install"]
    install.rename(install.with_name("before"))
    assert station["run"]("1.9.2")==0
    assert entry(station)=="1.9.2"
