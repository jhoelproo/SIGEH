"""Each station keeps DATABASE_URL sealed with DPAPI (audit S4, v1.3.18).

Synthetic URLs in temporary folders; DPAPI sealed for this computer.
"""

import os

import pytest

from database_config import (
    BUNDLED_DATABASE_FILE,
    SEAL_REQUEST_KEY,
    SEALED_DATABASE_FILE,
    read_sealed_database_url,
    resolve_database_url,
    write_bundled_database_url,
    write_sealed_database_url,
)

pytestmark = pytest.mark.skipif(os.name != "nt", reason="DPAPI requiere Windows")
OLD = "postgresql://sigeh_app:OldSynthetic@db.example.invalid:5432/postgres"
NEW = "postgresql://sigeh_app:RotatedSynthetic@db.example.invalid:5432/postgres"


def test_fresh_bundle_wins_over_an_older_station_seal(tmp_path):
    # The repair tool installs a bundle; it must replace an older sealed copy.
    # Rotating by sealing therefore starts by deleting the station's bundle
    # (docs/SEGURIDAD_CONEXION_Y_ROTACION_DB.md).
    write_sealed_database_url(tmp_path / SEALED_DATABASE_FILE, OLD)
    (tmp_path / "_internal").mkdir()
    write_bundled_database_url(tmp_path / "_internal" / BUNDLED_DATABASE_FILE, NEW)
    assert resolve_database_url(tmp_path, environment={}) == NEW
    assert read_sealed_database_url(tmp_path / SEALED_DATABASE_FILE) == NEW


def test_legacy_bundle_in_internal_folder_is_sealed_and_kept(tmp_path):
    # Kept: other Windows users and synced copies cannot open this DPAPI seal.
    internal = tmp_path / "_internal"
    internal.mkdir()
    write_bundled_database_url(internal / BUNDLED_DATABASE_FILE, OLD)
    assert resolve_database_url(tmp_path, environment={}) == OLD
    assert (internal / BUNDLED_DATABASE_FILE).exists()
    assert read_sealed_database_url(tmp_path / SEALED_DATABASE_FILE) == OLD


def test_rotation_by_sealing_needs_the_old_bundle_removed(tmp_path):
    bundle = tmp_path / BUNDLED_DATABASE_FILE
    write_bundled_database_url(bundle, OLD)
    bundle.unlink()
    environment = {"DATABASE_URL": NEW, SEAL_REQUEST_KEY: "1"}
    resolve_database_url(tmp_path, environment=environment)
    assert resolve_database_url(tmp_path, environment={}) == NEW


def test_sealed_file_is_not_readable_as_text(tmp_path):
    write_sealed_database_url(tmp_path / SEALED_DATABASE_FILE, NEW)
    assert b"RotatedSynthetic" not in (tmp_path / SEALED_DATABASE_FILE).read_bytes()


def test_explicit_provisioning_seals_the_environment_url(tmp_path):
    environment = {"DATABASE_URL": NEW, SEAL_REQUEST_KEY: "1"}
    assert resolve_database_url(tmp_path, environment=environment) == NEW
    assert read_sealed_database_url(tmp_path / SEALED_DATABASE_FILE) == NEW
    assert resolve_database_url(tmp_path, environment={}) == NEW


def test_environment_url_is_not_written_without_explicit_request(tmp_path):
    assert resolve_database_url(tmp_path, environment={"DATABASE_URL": NEW}) == NEW
    assert not (tmp_path / SEALED_DATABASE_FILE).exists()


def test_rotation_replaces_the_station_seal(tmp_path):
    write_sealed_database_url(tmp_path / SEALED_DATABASE_FILE, OLD)
    environment = {"DATABASE_URL": NEW, SEAL_REQUEST_KEY: "1"}
    resolve_database_url(tmp_path, environment=environment)
    assert resolve_database_url(tmp_path, environment={}) == NEW
