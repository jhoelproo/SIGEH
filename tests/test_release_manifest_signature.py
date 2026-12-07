"""Updates install only from a manifest signed by a pinned Ed25519 key (audit U1, v1.3.18).

Ephemeral keys and synthetic releases; no network, no real signing key.
"""

import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import release_signing
import sigeh_product
import sigeh_update
from release_signing import SignatureError, public_key_text, verify_manifest_signature
from sigeh_update import UpdateError, manifest_signature_name, parse_release, release_asset_names

VERSION = "9.9.9"
DIGEST = "a" * 64


def github_release():
    archive, checksum, manifest = release_asset_names(VERSION)
    repository = sigeh_product.GITHUB_REPOSITORY
    names = (archive, checksum, manifest, manifest_signature_name(VERSION))
    return {
        "tag_name": f"v{VERSION}",
        "draft": False,
        "prerelease": False,
        "html_url": f"https://github.com/{repository}/releases/tag/v{VERSION}",
        "assets": [
            {
                "name": name,
                "browser_download_url": f"https://github.com/{repository}/releases/download/v{VERSION}/{name}",
            }
            for name in names
        ],
    }


def manifest_bytes(release, **changes):
    manifest = {
        "product": sigeh_product.PRODUCT_ID,
        "version": release.version,
        "asset": release.archive_name,
        "sha256": DIGEST,
        "entrypoint": "SIGEH.exe",
        "updater": "SIGEH_Updater.exe",
        "published_at": "2026-12-01T00:00:00Z",
        "minimum_supported_version": "1.0.0",
        **changes,
    }
    return json.dumps(manifest).encode()


@pytest.fixture
def trusted_key(monkeypatch):
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(sigeh_product, "UPDATE_SIGNING_PUBLIC_KEYS", (public_key_text(key),))
    return key


def serve(monkeypatch, release, manifest, signature):
    responses = {
        release.manifest_url: manifest,
        release.signature_url: signature,
        release.checksum_url: f"{DIGEST} *{release.archive_name}\n".encode(),
    }
    monkeypatch.setattr(
        sigeh_update, "_request_bytes", lambda url, timeout: responses[url]
    )


def sign(key, payload):
    return base64.b64encode(key.sign(payload))


def test_release_without_signature_asset_is_rejected():
    data = github_release()
    data["assets"] = data["assets"][:3]
    with pytest.raises(UpdateError, match="incompleta"):
        parse_release(data)


def test_signed_manifest_is_accepted(monkeypatch, trusted_key):
    release = parse_release(github_release())
    manifest = manifest_bytes(release)
    serve(monkeypatch, release, manifest, sign(trusted_key, manifest))
    assert sigeh_update.resolve_release_payload(release).sha256 == DIGEST


def test_manifest_signed_by_another_key_is_rejected(monkeypatch, trusted_key):
    release = parse_release(github_release())
    manifest = manifest_bytes(release)
    serve(monkeypatch, release, manifest, sign(Ed25519PrivateKey.generate(), manifest))
    with pytest.raises(UpdateError, match="clave autorizada"):
        sigeh_update.resolve_release_payload(release)


def test_manifest_altered_after_signing_is_rejected(monkeypatch, trusted_key):
    release = parse_release(github_release())
    signed = manifest_bytes(release)
    tampered = manifest_bytes(release, sha256="b" * 64)
    serve(monkeypatch, release, tampered, sign(trusted_key, signed))
    with pytest.raises(UpdateError, match="clave autorizada"):
        sigeh_update.resolve_release_payload(release)


def test_garbage_signature_is_rejected(monkeypatch, trusted_key):
    release = parse_release(github_release())
    serve(monkeypatch, release, manifest_bytes(release), b"not base64!")
    with pytest.raises(UpdateError, match="firma"):
        sigeh_update.resolve_release_payload(release)


def test_installation_without_pinned_key_refuses_every_update(monkeypatch):
    monkeypatch.setattr(sigeh_product, "UPDATE_SIGNING_PUBLIC_KEYS", ())
    release = parse_release(github_release())
    manifest = manifest_bytes(release)
    serve(monkeypatch, release, manifest, sign(Ed25519PrivateKey.generate(), manifest))
    with pytest.raises(UpdateError, match="clave pública"):
        sigeh_update.resolve_release_payload(release)


def test_keygen_and_sign_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv(release_signing.PASSPHRASE_ENV, "frase-sintetica")
    key_path = tmp_path / "keys" / "release.pem"
    public = release_signing.generate_keypair(key_path)
    assert b"ENCRYPTED" in key_path.read_bytes()
    manifest = tmp_path / "SIGEH-9.9.9-manifest.json"
    manifest.write_text('{"version":"9.9.9"}', encoding="utf-8")
    signature = release_signing.sign_manifest_file(manifest, key_path)
    assert signature.name == "SIGEH-9.9.9-manifest.json.sig"
    verify_manifest_signature(manifest.read_bytes(), signature.read_text(), (public,))


def test_keygen_refuses_paths_inside_repository_and_overwrites(tmp_path):
    inside = release_signing._REPOSITORY_ROOT / "release-key.pem"
    with pytest.raises(SignatureError, match="fuera del repositorio"):
        release_signing.generate_keypair(inside)
    assert not inside.exists()
    existing = tmp_path / "existing.pem"
    existing.write_text("keep")
    with pytest.raises(SignatureError, match="no se sobrescribe"):
        release_signing.generate_keypair(existing)
    assert existing.read_text() == "keep"


def test_packaging_refuses_a_key_the_application_does_not_trust(tmp_path, trusted_key):
    from release_packaging import _sign_manifest

    foreign = tmp_path / "foreign.pem"
    release_signing.generate_keypair(foreign)
    manifest = tmp_path / "SIGEH-9.9.9-manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    with pytest.raises(SignatureError):
        _sign_manifest(manifest, foreign)


def test_production_ships_no_private_key_material():
    for path in release_signing._REPOSITORY_ROOT.glob("*.pem"):
        pytest.fail(f"Clave en el repositorio: {path.name}")
