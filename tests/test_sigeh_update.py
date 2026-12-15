from __future__ import annotations

import hashlib
import json
import sqlite3
import urllib.error
from pathlib import Path

import pytest

from sigeh_product import APP_VERSION, GITHUB_REPOSITORY, PRODUCT_ID
from sigeh_update import (
    LATEST_RELEASE_API,
    manifest_signature_name,
    UpdateError,
    get_latest_release,
    is_newer,
    parse_checksum,
    parse_release,
    release_asset_names,
    resolve_release_payload,
    verify_archive,
    version_tuple,
)
from updater import (
    UPDATE_PRESERVE_PATHS,
    apply_update,
    merge_preserved,
    snapshot_preserved_local_state,
    verify_preserved_local_state,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sign(monkeypatch):
    """Pin an ephemeral Ed25519 key and return a signer for manifest bytes."""
    import base64

    import sigeh_product
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from release_signing import public_key_text

    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(
        sigeh_product, "UPDATE_SIGNING_PUBLIC_KEYS", (public_key_text(key),)
    )
    return lambda payload: base64.b64encode(key.sign(payload))


def _release(repository=GITHUB_REPOSITORY, version="1.1.2"):
    archive, checksum, manifest = release_asset_names(version)
    return {
        "tag_name": f"v{version}",
        "name": f"SIGEH {version}",
        "body": "Prueba",
        "draft": False,
        "prerelease": False,
        "html_url": f"https://github.com/{repository}/releases/tag/v{version}",
        "assets": [
            {
                "name": name,
                "browser_download_url": f"https://github.com/{repository}/releases/download/v{version}/{name}",
            }
            for name in (archive, checksum, manifest, manifest_signature_name(version))
        ],
    }


def test_product_and_channel_are_sigeh_only():
    assert PRODUCT_ID == "SIGEH"
    assert APP_VERSION == "1.3.29"
    assert LATEST_RELEASE_API.endswith(f"/{GITHUB_REPOSITORY}/releases/latest")
    assert "Hospital-Contreras-Facturacion1" not in LATEST_RELEASE_API


def test_tracked_version_metadata_matches_compiled_version():
    metadata = json.loads((ROOT / "version_config.json").read_text(encoding="utf-8"))

    assert metadata == {"product": PRODUCT_ID, "version": APP_VERSION}


def test_release_parser_accepts_complete_sigeh_release():
    release = parse_release(_release())
    assert release.version == "1.1.2"
    assert release.archive_name == "SIGEH-1.1.2-windows-x64.zip"
    assert not is_newer(release.version, APP_VERSION)
    assert not is_newer("1.3.3", APP_VERSION)
    assert is_newer("1.3.10", "1.3.9")
    assert is_newer(APP_VERSION, "1.1.2")
    assert not is_newer(APP_VERSION, APP_VERSION)


def test_release_parser_rejects_old_repository_and_incomplete_assets():
    with pytest.raises(UpdateError, match="no pertenece"):
        parse_release(_release("jhoelproo/Hospital-Contreras-Facturacion1"))
    incomplete = _release()
    incomplete["assets"].pop()
    with pytest.raises(UpdateError, match="incompleta"):
        parse_release(incomplete)


@pytest.mark.parametrize("value", ["1", "1.0", "v1.0.0.1", "abc", ""])
def test_invalid_versions_are_rejected(value):
    with pytest.raises(UpdateError):
        version_tuple(value)


def test_checksum_and_archive_validation(tmp_path):
    archive = tmp_path / "SIGEH-1.0.2-windows-x64.zip"
    archive.write_bytes(b"PK\x03\x04SIGEH")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert parse_checksum(f"{digest} *{archive.name}\n", archive.name) == digest
    verify_archive(archive, digest)
    with pytest.raises(UpdateError, match="SHA-256"):
        verify_archive(archive, "0" * 64)
    with pytest.raises(UpdateError, match="checksum"):
        parse_checksum("invalid", archive.name)


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


def test_remote_release_manifest_and_checksum_are_cross_validated(monkeypatch, sign):
    data = _release()
    parsed = parse_release(data)
    digest = "a" * 64
    responses = {
        LATEST_RELEASE_API: json.dumps(data).encode(),
        parsed.manifest_url: json.dumps(
            {
                "product": PRODUCT_ID,
                "version": parsed.version,
                "asset": parsed.archive_name,
                "sha256": digest,
                "entrypoint": "SIGEH.exe",
                "updater": "SIGEH_Updater.exe",
                "published_at": "2026-08-24T00:00:00Z",
                "minimum_supported_version": "1.0.0",
            }
        ).encode(),
        parsed.checksum_url: f"{digest} *{parsed.archive_name}\n".encode(),
    }
    responses[parsed.signature_url] = sign(responses[parsed.manifest_url])
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout, **_kwargs: _Response(responses[request.full_url]),
    )
    release = get_latest_release()
    payload = resolve_release_payload(release)
    assert payload.sha256 == digest
    assert payload.release.archive_name == parsed.archive_name


def test_update_channel_rejects_redirects_invalid_json_and_network_errors(monkeypatch):
    with pytest.raises(UpdateError, match="no autorizado"):
        get_latest_release("https://old.example/releases/latest")
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda *_args, **_kwargs: _Response(b"not-json"),
    )
    with pytest.raises(UpdateError, match="información inválida"):
        get_latest_release()

    def fail(*_args, **_kwargs):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr("urllib.request.urlopen", fail)
    with pytest.raises(UpdateError, match="canal SIGEH"):
        get_latest_release()


def test_release_rejects_nonstable_and_invalid_manifest(monkeypatch, sign):
    draft = _release()
    draft["draft"] = True
    with pytest.raises(UpdateError, match="no es estable"):
        parse_release(draft)

    release = parse_release(_release())
    checksum = "b" * 64

    def install(manifest, checksum_text=None):
        payload = json.dumps(manifest).encode()
        responses = {
            release.manifest_url: payload,
            release.signature_url: sign(payload),
            release.checksum_url: (
                checksum_text or f"{checksum} *{release.archive_name}\n"
            ).encode(),
        }
        monkeypatch.setattr(
            "urllib.request.urlopen",
            lambda request, timeout, **_kwargs: _Response(responses[request.full_url]),
        )

    base = {
        "product": PRODUCT_ID,
        "version": release.version,
        "asset": release.archive_name,
        "sha256": checksum,
        "entrypoint": "SIGEH.exe",
        "updater": "SIGEH_Updater.exe",
        "published_at": "2026-08-24T00:00:00Z",
        "minimum_supported_version": "1.0.0",
    }
    for field, value, message in (
        ("product", "OLD", "otro producto"),
        ("version", "9.9.9", "versión del manifest"),
        ("asset", "other.zip", "asset del manifest"),
        ("sha256", "invalid", "SHA-256 válido"),
    ):
        manifest = dict(base)
        manifest[field] = value
        install(manifest)
        with pytest.raises(UpdateError, match=message):
            resolve_release_payload(release)

    install(base, "c" * 64 + f" *{release.archive_name}\n")
    with pytest.raises(UpdateError, match="no coinciden"):
        resolve_release_payload(release)


def test_update_preserves_env_configuration_in_both_install_locations(tmp_path):
    backup = tmp_path / "backup"
    install = tmp_path / "install"
    for relative in (Path(".env"), Path("_internal") / ".env"):
        source = backup / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("DATABASE_URL=postgresql://synthetic\n", encoding="utf-8")
    install.mkdir()
    merge_preserved(backup, install)
    for relative in (Path(".env"), Path("_internal") / ".env"):
        assert (install / relative).read_bytes() == (backup / relative).read_bytes()


@pytest.mark.parametrize(
    "relative,writer_name",
    [
        (Path("database_url.bundle"), "write_bundled_database_url"),
        (Path("_internal/database_url.bundle"), "write_bundled_database_url"),
        (Path("database_url.protected"), "write_sealed_database_url"),
        (Path("_internal/database_url.protected"), "write_sealed_database_url"),
    ],
)
def test_private_configuration_remains_usable_after_two_updates(
    tmp_path, relative, writer_name
):
    import database_config

    previous = tmp_path / "configured"
    target = previous / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    expected = "postgresql://synthetic:secret@central.example/hospital"
    getattr(database_config, writer_name)(target, expected)
    original_bytes = target.read_bytes()
    for version in ("first-update", "second-update"):
        current = tmp_path / version
        current.mkdir()
        merge_preserved(previous, current)
        assert database_config.resolve_database_url(current, environment={}) == expected
        if writer_name == "write_bundled_database_url":
            # The bundle is kept and a DPAPI copy is sealed beside it.
            assert (current / relative).read_bytes() == original_bytes
            sealed = current / database_config.SEALED_DATABASE_FILE
            assert database_config.read_sealed_database_url(sealed) == expected
        else:
            assert (current / relative).read_bytes() == original_bytes
        previous = current


def test_onedir_update_preserves_local_data_and_private_config(tmp_path):
    backup = tmp_path / "backup"
    install = tmp_path / "install"
    data = backup / "_internal" / "data"
    data.mkdir(parents=True)
    (data / "pacientes.db").write_bytes(b"local-history")
    private_config = backup / "_internal" / "database_url.bundle"
    private_config.write_bytes(b"private-local-config")

    merge_preserved(backup, install)

    assert (
        install / "_internal" / "data" / "pacientes.db"
    ).read_bytes() == b"local-history"
    assert (
        install / "_internal" / "database_url.bundle"
    ).read_bytes() == b"private-local-config"


def test_onedir_update_replaces_program_and_preserves_local_state(
    tmp_path, monkeypatch
):
    install = tmp_path / "SIGEH"
    payload = tmp_path / "payload"
    (install / "_internal" / "data").mkdir(parents=True)
    (install / "_internal" / "data" / "pacientes.db").write_bytes(b"history")
    (install / "_internal" / "database_url.bundle").write_bytes(b"private")
    configured_url = "postgresql://synthetic:secret@central.example/hospital"
    (install / ".env").write_text(f"DATABASE_URL={configured_url}\n", encoding="utf-8")
    (install / "_internal" / ".env").write_text(
        f"DATABASE_URL={configured_url}\n", encoding="utf-8"
    )
    (install / "old.txt").write_text("old", encoding="utf-8")
    (payload / "_internal").mkdir(parents=True)
    for executable in ("CALCULOS_QT.exe", "SIGEH.exe", "SIGEH_Updater.exe"):
        (payload / executable).write_bytes(b"new")
    manifest = tmp_path / "update.json"
    manifest.write_text(
        json.dumps(
            {
                "product": PRODUCT_ID,
                "version": "1.0.2",
                "install_dir": str(install),
                "payload_dir": str(payload),
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("updater.wait_for_process", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("updater.time.sleep", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("updater.health_check_install", lambda *_args: True)
    monkeypatch.setattr("updater.update_storage_root", lambda: tmp_path / "local")
    monkeypatch.setattr("updater.start_launcher", lambda *_args, **_kwargs: None)

    assert apply_update(manifest, 0) == 0
    assert (install / "CALCULOS_QT.exe").read_bytes() == b"new"
    assert (install / "_internal" / "data" / "pacientes.db").read_bytes() == b"history"
    assert (install / "_internal" / "database_url.bundle").read_bytes() == b"private"
    from database_config import resolve_database_url

    assert resolve_database_url(install, environment={}) == configured_url
    assert (install / "_internal" / ".env").read_bytes() == (
        install / ".env"
    ).read_bytes()
    assert not (install / "old.txt").exists()


def test_preserved_local_state_snapshot_detects_any_history_change(tmp_path):
    install = tmp_path / "SIGEH"
    data = install / "_internal" / "data"
    data.mkdir(parents=True)
    database = data / "pacientes.db"
    database.write_bytes(b"hospital-history")
    (data / "turnos_config.json").write_text("{}", encoding="utf-8")

    before = snapshot_preserved_local_state(install)

    assert Path("_internal/data") in UPDATE_PRESERVE_PATHS
    verify_preserved_local_state(before, install)
    database.write_bytes(b"changed-history")
    with pytest.raises(RuntimeError, match="estado local"):
        verify_preserved_local_state(before, install)


def test_v105_update_preserves_history_counts_and_distributed_ids(
    tmp_path, monkeypatch
):
    install = tmp_path / "SIGEH"
    payload = tmp_path / "payload"
    data = install / "_internal" / "data"
    data.mkdir(parents=True)
    database = data / "pacientes.db"
    connection = sqlite3.connect(database)
    try:
        connection.executescript(
            """CREATE TABLE pacientes(
                   id INTEGER PRIMARY KEY,
                   global_patient_id TEXT NOT NULL
               );
               CREATE TABLE atenciones(
                   id INTEGER PRIMARY KEY,
                   global_attention_id TEXT NOT NULL,
                   global_patient_id TEXT NOT NULL,
                   source_instance_id TEXT NOT NULL
               );
               INSERT INTO pacientes VALUES(1, 'patient-global-1');
               INSERT INTO atenciones VALUES(
                   1, 'attention-global-1', 'patient-global-1', 'hospital-source-1'
            );"""
        )
        connection.commit()
    finally:
        connection.close()
    (data / "device_id.json").write_text(
        '{"device_id":"hospital-device-1"}', encoding="utf-8"
    )
    before_hash = hashlib.sha256(database.read_bytes()).hexdigest()

    (payload / "_internal").mkdir(parents=True)
    for executable in ("CALCULOS_QT.exe", "SIGEH.exe", "SIGEH_Updater.exe"):
        (payload / executable).write_bytes(b"new")
    manifest = tmp_path / "update.json"
    manifest.write_text(
        json.dumps(
            {
                "product": PRODUCT_ID,
                "version": APP_VERSION,
                "install_dir": str(install),
                "payload_dir": str(payload),
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("updater.wait_for_process", lambda *_args: None)
    monkeypatch.setattr("updater.time.sleep", lambda *_args: None)
    monkeypatch.setattr("updater.health_check_install", lambda *_args: True)
    monkeypatch.setattr("updater.update_storage_root", lambda: tmp_path / "local")
    monkeypatch.setattr("updater.start_launcher", lambda *_args: None)

    assert apply_update(manifest, 0) == 0
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before_hash
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert connection.execute("SELECT COUNT(*) FROM pacientes").fetchone() == (1,)
        assert connection.execute("SELECT COUNT(*) FROM atenciones").fetchone() == (1,)
        assert connection.execute(
            "SELECT global_attention_id, global_patient_id, source_instance_id "
            "FROM atenciones"
        ).fetchone() == (
            "attention-global-1",
            "patient-global-1",
            "hospital-source-1",
        )
    assert json.loads((data / "device_id.json").read_text(encoding="utf-8")) == {
        "device_id": "hospital-device-1"
    }

@pytest.mark.parametrize(("channel","version"),[("stable","1.2.1"),("beta","1.2.2"),("dev","1.2.3")])
def test_only_explicit_channel_candidates(monkeypatch, tmp_path, channel, version):
    import update_channel
    import sigeh_update
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    update_channel.save_channel(channel)
    monkeypatch.setattr(sigeh_update, "_request_json", lambda *a,**k: _release(version="1.2.1"))
    def candidate(v, name, **values):
        return {**_release(version=v), "prerelease":True, "name":name, **values}
    releases = [candidate("1.2.6","retirada"),candidate("1.2.5","[BETA] prueba",draft=True),
                candidate("1.2.4","[DEV] incompleta",assets=[]),candidate("1.2.3","[DEV] prueba"),
                candidate("1.2.2","[BETA] prueba"),candidate("1.2.0","[BETA] anterior"),None]
    monkeypatch.setattr(sigeh_update,"_request_bytes",lambda *a,**k: json.dumps(releases).encode())
    assert get_latest_release().version == version
    for response in (b'{}',b'bad json'):
        monkeypatch.setattr(sigeh_update,"_request_bytes",lambda *a,**k: response)
        assert get_latest_release().version == "1.2.1"


def test_station_channel_defaults_to_stable(monkeypatch,tmp_path):
    import update_channel
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    assert update_channel.channel() == "stable"
    with pytest.raises(ValueError):
        update_channel.save_channel("url")
    update_channel.save_channel("dev")
    update_channel.config_file().write_text("bad")
    assert update_channel.channel() == "stable"
