from pathlib import Path

import pytest

import database_config

from database_config import (
    BUNDLED_DATABASE_FILE,
    CANONICAL_DATABASE_KEY,
    INVALID_DATABASE_KEYS,
    SEALED_DATABASE_FILE,
    configured_database_keys,
    describe_database_configuration,
    install_database_url_for_child,
    read_bundled_database_url,
    read_protected_env,
    read_sealed_database_url,
    recover_database_url_from_existing_install,
    resolve_database_url,
    write_bundled_database_url,
    write_sealed_database_url,
)


@pytest.mark.parametrize("failure_point", ["fsync", "replace"])
def test_sealed_write_failure_preserves_previous_configuration(
    tmp_path, monkeypatch, failure_point
):
    target = tmp_path / SEALED_DATABASE_FILE
    previous = "postgresql://synthetic:previous@central.example/hospital"
    write_sealed_database_url(target, previous)
    original = target.read_bytes()

    def fail(*_args):
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(database_config.os, failure_point, fail)
    with pytest.raises(OSError, match="synthetic disk failure"):
        write_sealed_database_url(
            target, "postgresql://synthetic:replacement@central.example/hospital"
        )
    assert target.read_bytes() == original
    assert read_sealed_database_url(target) == previous
    assert list(tmp_path.glob(".database-*")) == []


def test_sealed_write_rejects_empty_configuration_without_changing_file(tmp_path):
    target = tmp_path / SEALED_DATABASE_FILE
    target.write_bytes(b"original")
    with pytest.raises(ValueError, match="vacía"):
        write_sealed_database_url(target, "   ")
    assert target.read_bytes() == b"original"


def test_sealed_write_encryption_failure_does_not_create_temporary_file(
    tmp_path, monkeypatch
):
    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic encryption failure")

    monkeypatch.setattr(database_config, "_dpapi", fail)
    with pytest.raises(RuntimeError, match="synthetic encryption failure"):
        write_sealed_database_url(tmp_path / SEALED_DATABASE_FILE, "postgresql://test")
    assert list(tmp_path.iterdir()) == []


def test_portable_bundle_resolves_without_env_or_local_dotenv(tmp_path: Path):
    value = "postgresql://portable-user:portable-pass@central.example/hospital"
    write_bundled_database_url(tmp_path / BUNDLED_DATABASE_FILE, value)

    assert resolve_database_url(tmp_path, environment={}) == value
    assert CANONICAL_DATABASE_KEY in configured_database_keys(tmp_path)
    # The bundle stays for other Windows users and synced folders; a DPAPI copy
    # is added beside it and never contains the URL in clear text.
    assert (tmp_path / BUNDLED_DATABASE_FILE).exists()
    assert value.encode("utf-8") not in (tmp_path / SEALED_DATABASE_FILE).read_bytes()
    assert resolve_database_url(tmp_path, environment={}) == value


def test_internal_sealed_configuration_survives_portable_layout(tmp_path: Path):
    internal = tmp_path / "_internal"
    internal.mkdir()
    value = "postgresql://synthetic:secret@central.example/hospital"
    write_sealed_database_url(internal / SEALED_DATABASE_FILE, value)
    assert resolve_database_url(tmp_path, environment={}) == value


def test_internal_env_configuration_survives_portable_layout(tmp_path: Path):
    internal = tmp_path / "_internal"
    internal.mkdir()
    value = "postgresql://synthetic:secret@central.example/hospital"
    (internal / ".env").write_text(f"DATABASE_URL={value}\n", encoding="utf-8")
    assert resolve_database_url(tmp_path, environment={}) == value


def test_onedir_bundle_resolves_from_sibling_internal_directory(tmp_path: Path):
    value = "postgresql://portable-user:portable-pass@central.example/hospital"
    internal = tmp_path / "_internal"
    internal.mkdir()
    write_bundled_database_url(internal / BUNDLED_DATABASE_FILE, value)

    assert resolve_database_url(tmp_path, environment={}) == value


def test_process_database_url_has_priority_over_portable_bundle(tmp_path: Path):
    write_bundled_database_url(
        tmp_path / BUNDLED_DATABASE_FILE,
        "postgresql://portable-user:portable-pass@central.example/hospital",
    )

    assert (
        resolve_database_url(
            tmp_path,
            environment={
                CANONICAL_DATABASE_KEY: "postgresql://managed:secret@managed.example/live"
            },
        )
        == "postgresql://managed:secret@managed.example/live"
    )


def test_database_configuration_description_is_safe_and_identifies_source(
    tmp_path: Path,
):
    value = (
        "postgresql://postgres.abcdefghijklmnopqrst:portable-pass@"
        "aws-0-us-east-2.pooler.supabase.com:6543/postgres?sslmode=require"
    )
    write_bundled_database_url(tmp_path / BUNDLED_DATABASE_FILE, value)

    description = describe_database_configuration(tmp_path, environment={})

    assert description == {
        "config_source": "portable_bundle",
        "project_ref_redacted": "abcd…qrst",
        "host_redacted": "aws-…com",
        "port": 6543,
        "database": "postgres",
        "ssl_mode": "require",
        "credentials_present": True,
    }
    assert "portable-pass" not in repr(description)


def test_database_configuration_description_reports_missing_without_guessing(
    tmp_path: Path,
):
    assert describe_database_configuration(tmp_path, environment={}) == {
        "config_source": "missing",
        "project_ref_redacted": "",
        "host_redacted": "",
        "port": None,
        "database": "",
        "ssl_mode": "",
        "credentials_present": False,
    }


def test_dpapi_and_local_env_are_supported_without_changing_priority(tmp_path: Path):
    sealed_value = "postgresql://sealed:secret@central.example/hospital"
    write_sealed_database_url(tmp_path / SEALED_DATABASE_FILE, sealed_value)

    assert read_sealed_database_url(tmp_path / SEALED_DATABASE_FILE) == sealed_value
    assert resolve_database_url(tmp_path, environment={}) == sealed_value
    assert describe_database_configuration(tmp_path, environment={})[
        "config_source"
    ] == ("dpapi_protected")

    (tmp_path / SEALED_DATABASE_FILE).unlink()
    (tmp_path / ".env").write_text(
        "# private\nDATABASE_URL='postgresql://local:secret@local.example/hospital'\n",
        encoding="utf-8",
    )
    assert read_protected_env(tmp_path / ".env")[CANONICAL_DATABASE_KEY].startswith(
        "postgresql://local:"
    )
    assert describe_database_configuration(tmp_path, environment={})[
        "config_source"
    ] == ("local_env_file")


def test_child_environment_removes_misspelled_database_keys(tmp_path: Path):
    environment = {
        CANONICAL_DATABASE_KEY: "postgresql://managed:secret@managed.example/live",
        **{key: "must-go" for key in INVALID_DATABASE_KEYS},
    }

    assert install_database_url_for_child(environment, base_dir=tmp_path)
    assert all(key not in environment for key in INVALID_DATABASE_KEYS)


def test_tampered_or_malformed_local_configuration_is_not_accepted(tmp_path: Path):
    bundle = tmp_path / BUNDLED_DATABASE_FILE
    write_bundled_database_url(bundle, "postgresql://user:pass@central/hospital")
    payload = bytearray(bundle.read_bytes())
    payload[-1] ^= 1
    bundle.write_bytes(payload)
    (tmp_path / SEALED_DATABASE_FILE).write_text("not-base64", encoding="ascii")

    assert read_bundled_database_url(bundle) == ""
    assert read_sealed_database_url(tmp_path / SEALED_DATABASE_FILE) == ""
    assert resolve_database_url(tmp_path, environment={}) == ""


def test_direct_download_recovers_bundle_from_existing_desktop_install(
    tmp_path: Path,
):
    user_profile = tmp_path / "user"
    downloaded = user_profile / "Downloads" / "SIGEH"
    previous_internal = user_profile / "Desktop" / "SIGEH" / "_internal"
    downloaded.mkdir(parents=True)
    previous_internal.mkdir(parents=True)
    value = "postgresql://hospital-user:secret@central.example/hospital"
    write_bundled_database_url(previous_internal / BUNDLED_DATABASE_FILE, value)

    assert (
        recover_database_url_from_existing_install(
            downloaded, environment={"USERPROFILE": str(user_profile)}
        )
        == value
    )


def test_direct_download_does_not_scan_unrelated_desktop_directories(tmp_path: Path):
    user_profile = tmp_path / "user"
    downloaded = user_profile / "Downloads" / "SIGEH"
    unrelated = user_profile / "Desktop" / "OTHER_APP" / "_internal"
    downloaded.mkdir(parents=True)
    unrelated.mkdir(parents=True)
    write_bundled_database_url(
        unrelated / BUNDLED_DATABASE_FILE,
        "postgresql://unrelated:secret@central.example/other",
    )

    assert (
        recover_database_url_from_existing_install(
            downloaded, environment={"USERPROFILE": str(user_profile)}
        )
        == ""
    )


def test_direct_download_recovers_from_versioned_desktop_install(tmp_path: Path):
    one_drive = tmp_path / "OneDrive"
    user_profile = tmp_path / "user"
    downloaded = one_drive / "Desktop" / "SIGEH-1.2.5-windows-x64" / "SIGEH"
    previous_internal = (
        one_drive / "Desktop" / "SIGEH-1.2.4-windows-x64" / "SIGEH" / "_internal"
    )
    downloaded.mkdir(parents=True)
    previous_internal.mkdir(parents=True)
    value = "postgresql://hospital-user:secret@central.example/hospital"
    write_bundled_database_url(previous_internal / BUNDLED_DATABASE_FILE, value)

    assert (
        recover_database_url_from_existing_install(
            downloaded,
            environment={"USERPROFILE": str(user_profile), "OneDrive": str(one_drive)},
        )
        == value
    )


def test_direct_download_skips_nonproduct_versioned_directories(tmp_path: Path):
    user_profile = tmp_path / "user"
    downloaded = user_profile / "Downloads" / "SIGEH-1.2.5-windows-x64" / "SIGEH"
    unrelated = (
        user_profile / "Desktop" / "SIGEH-backup-1.2.4-windows-x64" / "_internal"
    )
    downloaded.mkdir(parents=True)
    unrelated.mkdir(parents=True)
    write_bundled_database_url(
        unrelated / BUNDLED_DATABASE_FILE,
        "postgresql://unrelated:secret@central.example/other",
    )

    assert (
        recover_database_url_from_existing_install(
            downloaded, environment={"USERPROFILE": str(user_profile)}
        )
        == ""
    )


def test_direct_download_recovers_one_drive_hospital_install_without_profile(
    tmp_path: Path,
):
    one_drive = tmp_path / "OneDrive"
    downloaded = tmp_path / "Downloads" / "SIGEH"
    previous = one_drive / "Desktop" / "HOSPITAL"
    downloaded.mkdir(parents=True)
    previous.mkdir(parents=True)
    value = "postgresql://hospital-user:secret@central.example/hospital"
    write_bundled_database_url(previous / BUNDLED_DATABASE_FILE, value)

    assert (
        recover_database_url_from_existing_install(
            downloaded, environment={"OneDrive": str(one_drive)}
        )
        == value
    )
