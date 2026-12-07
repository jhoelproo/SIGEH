"""When api.github.com fails, the public release page still finds the update."""

from __future__ import annotations

import base64
import email.message
import json
import urllib.error
from unittest.mock import Mock

import pytest

import sigeh_product
from sigeh_product import APP_VERSION, GITHUB_REPOSITORY, PRODUCT_ID
from sigeh_update import (
    LATEST_RELEASE_API,
    LATEST_RELEASE_PAGE,
    UpdateError,
    get_latest_release,
    release_asset_names,
    release_from_tag,
    resolve_release_payload,
)

TAG_URL = f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v9.9.9"
DOWNLOAD = f"https://github.com/{GITHUB_REPOSITORY}/releases/download/v9.9.9/"


@pytest.fixture
def sign(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from release_signing import public_key_text

    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(sigeh_product, "UPDATE_SIGNING_PUBLIC_KEYS", (public_key_text(key),))
    return lambda payload: base64.b64encode(key.sign(payload))


class _Response:
    def __init__(self, payload=b"", url=""):
        self.payload, self.url = payload, url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload

    def geturl(self):
        return self.url


def _rate_limited():
    headers = email.message.Message()
    headers["X-RateLimit-Remaining"] = "0"
    return urllib.error.HTTPError(LATEST_RELEASE_API, 403, "rate limit", headers, None)


def _channel(monkeypatch, *, api, page, files=None):
    """Fake network: ``api`` and ``page`` are a response or an exception."""
    seen = []

    def urlopen(request, timeout, context=None):
        seen.append((request.full_url, context))
        url = request.full_url
        outcome = {LATEST_RELEASE_API: api, LATEST_RELEASE_PAGE: page}.get(url)
        if outcome is None:
            outcome = _Response((files or {})[url])
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return seen


def test_rate_limited_api_falls_back_to_the_release_page(monkeypatch):
    seen = _channel(monkeypatch, api=_rate_limited(), page=_Response(url=TAG_URL))
    release = get_latest_release()
    assert release.version == "9.9.9"
    assert release.archive_url == DOWNLOAD + release_asset_names("9.9.9")[0]
    assert release.manifest_url == DOWNLOAD + release_asset_names("9.9.9")[2]
    assert release.signature_url == release.manifest_url + ".sig"
    assert release.html_url == TAG_URL
    # Both calls use the combined trust store, never an unverified context.
    assert [url for url, _ in seen] == [LATEST_RELEASE_API, LATEST_RELEASE_PAGE]
    assert all(context is not None for _, context in seen)


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.URLError("timed out"),
        urllib.error.URLError(ConnectionResetError(10054, "reset")),
    ],
)
def test_blocked_api_host_falls_back_to_github_com(monkeypatch, failure):
    _channel(monkeypatch, api=failure, page=_Response(url=TAG_URL))
    assert get_latest_release().version == "9.9.9"


@pytest.mark.parametrize(
    "final_url",
    [
        "https://evil.example/jhoelproo/SIGEH/releases/tag/v9.9.9",
        f"https://github.com/other/SIGEH/releases/tag/v9.9.9",
        f"https://github.com/{GITHUB_REPOSITORY}/releases",  # no release published
        f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v9.9.9-beta",
        f"{TAG_URL}/../../evil",
    ],
)
def test_page_fallback_rejects_any_other_destination(monkeypatch, final_url):
    _channel(monkeypatch, api=_rate_limited(), page=_Response(url=final_url))
    with pytest.raises(UpdateError) as caught:
        get_latest_release()
    assert caught.value.code == "RATE_LIMIT"


def test_untrusted_api_data_does_not_fall_back(monkeypatch):
    seen = _channel(monkeypatch, api=_Response(b"not-json"), page=_Response(url=TAG_URL))
    with pytest.raises(UpdateError, match="información inválida"):
        get_latest_release()
    assert [url for url, _ in seen] == [LATEST_RELEASE_API]


def test_both_routes_failing_reports_the_api_cause(monkeypatch):
    _channel(
        monkeypatch,
        api=_rate_limited(),
        page=urllib.error.URLError("timed out"),
    )
    with pytest.raises(UpdateError, match="canal SIGEH") as caught:
        get_latest_release()
    assert caught.value.code == "RATE_LIMIT"
    assert "Respaldo github.com" in str(caught.value)


def _manifest(release, **extra):
    return {
        "product": PRODUCT_ID,
        "version": release.version,
        "asset": release.archive_name,
        "sha256": "a" * 64,
        "entrypoint": "SIGEH.exe",
        "updater": "SIGEH_Updater.exe",
        "published_at": "2026-12-06T00:00:00Z",
        "minimum_supported_version": "1.0.0",
        **extra,
    }


def test_fallback_release_is_still_trusted_only_through_the_signed_manifest(
    monkeypatch, sign
):
    release = release_from_tag("v9.9.9")
    payload = json.dumps(_manifest(release)).encode()
    files = {
        release.manifest_url: payload,
        release.signature_url: b"A" * 88,  # not signed by the pinned key
        release.checksum_url: f"{'a' * 64} *{release.archive_name}\n".encode(),
    }
    _channel(monkeypatch, api=_rate_limited(), page=_Response(url=TAG_URL), files=files)
    with pytest.raises(UpdateError):
        resolve_release_payload(get_latest_release())
    files[release.signature_url] = sign(payload)
    verified = resolve_release_payload(get_latest_release())
    assert verified.sha256 == "a" * 64
    assert verified.delta is None  # the manifest lists no delta


def test_fallback_delta_is_used_only_when_the_signed_manifest_lists_it(monkeypatch, sign):
    release = release_from_tag("v9.9.9")
    delta_name = f"SIGEH-9.9.9-from-{APP_VERSION}-delta.zip"
    manifest = _manifest(
        release,
        deltas=[
            {"from_version": APP_VERSION, "asset": delta_name, "sha256": "c" * 64, "size": 10}
        ],
    )
    payload = json.dumps(manifest).encode()
    files = {
        release.manifest_url: payload,
        release.signature_url: sign(payload),
        release.checksum_url: f"{'a' * 64} *{release.archive_name}\n".encode(),
    }
    _channel(monkeypatch, api=_rate_limited(), page=_Response(url=TAG_URL), files=files)
    verified = resolve_release_payload(get_latest_release())
    assert verified.delta is not None
    assert verified.delta.url == DOWNLOAD + delta_name
    assert verified.delta.sha256 == "c" * 64


def test_manual_check_logs_and_explains_the_failure(monkeypatch):
    import update_controls

    monkeypatch.setattr(
        update_controls,
        "get_latest_release",
        Mock(side_effect=UpdateError("detalle privado", code="RATE_LIMIT")),
    )
    worker = update_controls.UpdateCheckWorker()
    failed = Mock()
    worker.failed.connect(failed)
    worker.run()
    failed.assert_called_once_with("RATE_LIMIT")

    from PySide6.QtWidgets import QWidget

    shown = []
    monkeypatch.setattr(
        update_controls.QMessageBox,
        "information",
        lambda _parent, _title, text: shown.append(text),
    )
    log = Mock()
    parent = QWidget()
    control = update_controls.UpdateCheckControl(parent, log=log)
    control._failed("RATE_LIMIT")
    log.assert_called_once_with("UPDATE_CHECK_FAILED code=RATE_LIMIT")
    assert "GitHub limitó" in shown[0]
    assert "Código: RATE_LIMIT" in shown[0]
    assert "detalle privado" not in shown[0]
    parent.deleteLater()
