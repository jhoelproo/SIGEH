"""verify_release on a synthetic release signed with a throwaway key."""

import base64
import hashlib
import json
import subprocess
import zipfile
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import verify_release

VERSION = "9.9.9"
FILES = {"SIGEH/SIGEH.exe": b"launcher", "SIGEH/_internal/lib.dll": b"library"}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def release(tmp_path):
    key = Ed25519PrivateKey.generate()
    public = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode()
    names = verify_release.release_names(VERSION)
    archive = tmp_path / names["archive"]
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, data in FILES.items():
            bundle.writestr(name, data)
    archive_hash = _sha(archive.read_bytes())
    delta = tmp_path / f"SIGEH-{VERSION}-from-9.9.8-delta.zip"
    delta.write_bytes(b"delta bytes")
    manifest = {
        "version": VERSION,
        "asset": names["archive"],
        "sha256": archive_hash,
        "components": {"SIGEH.exe": _sha(FILES["SIGEH/SIGEH.exe"])},
        "deltas": [
            {
                "from_version": "9.9.8",
                "asset": delta.name,
                "sha256": _sha(b"delta bytes"),
                "size": len(b"delta bytes"),
            }
        ],
    }
    manifest_bytes = json.dumps(manifest).encode()
    (tmp_path / names["manifest"]).write_bytes(manifest_bytes)
    (tmp_path / names["signature"]).write_text(
        base64.b64encode(key.sign(manifest_bytes)).decode(), encoding="ascii"
    )
    (tmp_path / names["files_manifest"]).write_text(
        json.dumps(
            {
                "archive_sha256": archive_hash,
                "files": [
                    {"relative_path": name, "size": len(data), "sha256": _sha(data)}
                    for name, data in FILES.items()
                ],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / names["archive_sha256"]).write_text(
        f"{archive_hash} *{names['archive']}\n", encoding="ascii"
    )
    return SimpleNamespace(folder=tmp_path, names=names, public=[public])


def _failed(checks):
    return [check.name for check in checks if not check.ok]


def test_a_consistent_signed_release_passes(release):
    checks = verify_release.check_local(release.folder, VERSION, release.public)
    assert _failed(checks) == []
    assert len(checks) == 5


def test_a_signature_from_another_key_fails(release):
    other = Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    checks = verify_release.check_local(
        release.folder, VERSION, [base64.b64encode(other).decode()]
    )
    assert _failed(checks) == ["firma del manifest"]


def test_a_rebuilt_zip_fails_the_hash_and_content_checks(release):
    archive = release.folder / release.names["archive"]
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("SIGEH/SIGEH.exe", b"tampered")
    failed = _failed(verify_release.check_local(release.folder, VERSION, release.public))
    assert failed == ["sha256 del zip completo", "contenido del zip contra los manifests"]


def test_a_missing_file_is_reported_without_reading_the_rest(release):
    (release.folder / release.names["signature"]).unlink()
    [check] = verify_release.check_local(release.folder, VERSION, release.public)
    assert not check.ok
    assert release.names["signature"] in check.detail


def _gh_runner(assets, tag=f"v{VERSION}", draft=False):
    def run(command, **_kwargs):
        assert command[:3] == ["gh", "release", "view"]
        payload = {"tagName": tag, "isDraft": draft, "isPrerelease": False, "assets": assets}
        return SimpleNamespace(stdout=json.dumps(payload))

    return run


def _assets(folder):
    return [
        {"name": path.name, "digest": "sha256:" + _sha(path.read_bytes())}
        for path in folder.iterdir()
    ]


def test_remote_assets_identical_to_the_local_ones_pass(release):
    checks = verify_release.check_remote(
        release.folder, VERSION, "owner/repo", runner=_gh_runner(_assets(release.folder))
    )
    assert _failed(checks) == []


def test_remote_differences_are_named(release):
    assets = _assets(release.folder)
    assets[0]["digest"] = "sha256:" + "0" * 64
    assets.append({"name": "extra.txt", "digest": "sha256:" + "1" * 64})
    checks = verify_release.check_remote(
        release.folder, VERSION, "owner/repo", runner=_gh_runner(assets, draft=True)
    )
    by_name = {check.name: check for check in checks}
    assert not by_name["release publicado"].ok
    assert "extra.txt" in by_name["mismos archivos publicados"].detail
    assert assets[0]["name"] in by_name["digest de cada archivo publicado"].detail


def test_tree_check_compares_the_built_and_tagged_trees():
    trees = {"built^{tree}": "a" * 40, "v1^{tree}": "a" * 40, "other^{tree}": "b" * 40}

    def run(command, **_kwargs):
        return SimpleNamespace(stdout=trees[command[-1]] + "\n")

    assert verify_release.check_tree("built", "v1", runner=run)[0].ok
    assert not verify_release.check_tree("built", "other", runner=run)[0].ok


def test_tree_check_reports_an_unknown_ref():
    def run(command, **_kwargs):
        raise subprocess.CalledProcessError(128, command, stderr="unknown revision")

    [check] = verify_release.check_tree("built", "v404", runner=run)
    assert not check.ok and "unknown revision" in check.detail
