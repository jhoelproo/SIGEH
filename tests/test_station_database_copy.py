"""Every Windows user of a station reaches the central server without the repair tool."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import database_config
import portable_launcher
from database_config import (
    BUNDLED_DATABASE_FILE,
    SEALED_DATABASE_FILE,
    describe_database_configuration,
    read_sealed_database_url,
    remember_station_database_url,
    resolve_database_url,
    station_database_path,
    write_bundled_database_url,
    write_sealed_database_url,
)

URL = "postgresql://synthetic:synthetic@central.example/hospital"
ROTATED = "postgresql://synthetic:rotated@central.example/hospital"

windows_only = pytest.mark.skipif(not sys.platform.startswith("win"), reason="DPAPI")


def _station(tmp_path: Path) -> dict[str, str]:
    return {"PROGRAMDATA": str(tmp_path / "programdata")}


@windows_only
def test_machine_sealed_copy_round_trips_on_windows(tmp_path):
    target = tmp_path / SEALED_DATABASE_FILE
    write_sealed_database_url(target, URL, machine=True)
    assert URL.encode() not in target.read_bytes()
    assert read_sealed_database_url(target) == URL


def test_every_seal_is_for_the_computer_not_the_user(tmp_path, monkeypatch):
    calls = []
    real = database_config._dpapi

    def spy(value, *, protect, machine=False):
        calls.append((protect, machine))
        return real(value, protect=protect, machine=machine)

    monkeypatch.setattr(database_config, "_dpapi", spy)
    environment = _station(tmp_path)
    write_bundled_database_url(tmp_path / BUNDLED_DATABASE_FILE, URL)
    assert resolve_database_url(tmp_path, environment=environment) == URL
    assert remember_station_database_url(environment, URL)
    assert [machine for protect, machine in calls if protect] == [True, True]


def test_second_windows_user_reads_the_station_copy(tmp_path):
    first_user = tmp_path / "Users" / "turno-manana" / "Desktop" / "SIGEH"
    first_user.mkdir(parents=True)
    write_bundled_database_url(first_user / BUNDLED_DATABASE_FILE, URL)
    first_env = {**_station(tmp_path), "LOCALAPPDATA": str(tmp_path / "a-profile")}
    ready, _ = portable_launcher._prepare_connection(first_user, first_env)
    assert ready
    assert read_sealed_database_url(station_database_path(first_env)) == URL

    # Another user, another install folder: no bundle, an install-dir copy the
    # user cannot open (sealed elsewhere) and an empty profile.
    second_user = tmp_path / "Users" / "turno-noche" / "Desktop" / "SIGEH"
    second_user.mkdir(parents=True)
    (second_user / SEALED_DATABASE_FILE).write_text("c2VhbGVkLWVsc2V3aGVyZQ==", "ascii")
    second_env = {**_station(tmp_path), "LOCALAPPDATA": ""}
    ready, description = portable_launcher._prepare_connection(second_user, second_env)
    assert ready
    assert description["config_source"] == "station_protected"
    assert second_env["DATABASE_URL"] == URL


def test_fresh_bundle_wins_over_a_stale_sealed_copy(tmp_path):
    environment = _station(tmp_path)
    write_sealed_database_url(tmp_path / SEALED_DATABASE_FILE, URL)
    assert remember_station_database_url(environment, URL)
    # The administrator rotated the password and installed a new bundle.
    write_bundled_database_url(tmp_path / BUNDLED_DATABASE_FILE, ROTATED)
    ready, description = portable_launcher._prepare_connection(tmp_path, environment)
    assert ready
    assert description["config_source"] == "portable_bundle"
    assert environment["DATABASE_URL"] == ROTATED
    assert read_sealed_database_url(tmp_path / SEALED_DATABASE_FILE) == ROTATED
    assert read_sealed_database_url(station_database_path(environment)) == ROTATED
    assert (tmp_path / BUNDLED_DATABASE_FILE).exists()


def test_station_copy_failure_does_not_block_the_launch(tmp_path):
    blocked = tmp_path / "programdata-is-a-file"
    blocked.write_text("x")
    write_bundled_database_url(tmp_path / BUNDLED_DATABASE_FILE, URL)
    environment = {"PROGRAMDATA": str(blocked), "LOCALAPPDATA": ""}
    ready, description = portable_launcher._prepare_connection(tmp_path, environment)
    assert ready
    assert environment["DATABASE_URL"] == URL
    log = (tmp_path / "lanzador_log.txt").read_text(encoding="utf8")
    assert "CONFIG_STATION_COPY" in log and "STATION_COPY_FAILED" in log
    assert "synthetic:synthetic" not in log


def test_without_programdata_there_is_no_station_copy(tmp_path):
    assert station_database_path({}) is None
    assert remember_station_database_url({}, URL) is False
    assert resolve_database_url(tmp_path, environment={}) == ""


def test_station_copy_is_described_without_the_url(tmp_path):
    environment = _station(tmp_path)
    assert remember_station_database_url(environment, URL)
    description = describe_database_configuration(tmp_path, environment=environment)
    assert description["config_source"] == "station_protected"
    assert "synthetic" not in str(description)
