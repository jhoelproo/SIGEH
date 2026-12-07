"""Regression tests for stations that could not reach the update channel."""

from __future__ import annotations

import email.message
import socket
import ssl
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

import network_trust
from network_trust import (
    CONNECTION,
    DNS,
    PROXY_AUTH,
    RATE_LIMIT,
    TIMEOUT,
    TLS,
    TLS_CERTIFICATE,
    UNKNOWN,
    ca_bundle_path,
    classify_network_error,
    ssl_context,
    user_hint,
)


def _http_error(code, **headers):
    message = email.message.Message()
    for name, value in headers.items():
        message[name] = value
    return urllib.error.HTTPError("https://api.github.com/x", code, "x", message, None)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_http_error(403, **{"X-RateLimit-Remaining": "0"}), RATE_LIMIT),
        (_http_error(429), RATE_LIMIT),
        (_http_error(407), PROXY_AUTH),
        (_http_error(403), "HTTP_403"),
        (_http_error(502), "HTTP_502"),
        (urllib.error.URLError(ssl.SSLCertVerificationError(1, "verify failed")), TLS_CERTIFICATE),
        (urllib.error.URLError(socket.timeout("timed out")), TIMEOUT),
        (urllib.error.URLError("timed out"), TIMEOUT),
        (TimeoutError("timed out"), TIMEOUT),
        (urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")), DNS),
        (urllib.error.URLError(ssl.SSLError(1, "EOF occurred in violation of protocol")), TLS),
        (urllib.error.URLError(ConnectionResetError(10054, "reset")), CONNECTION),
        (urllib.error.URLError(ConnectionRefusedError(10061, "refused")), CONNECTION),
        (OSError("synthetic private detail"), UNKNOWN),
    ],
)
def test_network_failures_get_a_stable_code(error, expected):
    assert classify_network_error(error) == expected


def test_requests_failures_are_classified_from_the_response():
    limited = SimpleNamespace(
        response=SimpleNamespace(status_code=403, headers={"X-RateLimit-Remaining": "0"})
    )
    proxy = SimpleNamespace(response=SimpleNamespace(status_code=407, headers={}))
    missing = SimpleNamespace(response=SimpleNamespace(status_code=404, headers={}))
    assert classify_network_error(limited) == RATE_LIMIT
    assert classify_network_error(proxy) == PROXY_AUTH
    assert classify_network_error(missing) == "HTTP_404"


def test_codes_never_carry_the_error_text():
    error = urllib.error.URLError("postgresql://user:secret@host/db timed out")
    code = classify_network_error(error)
    assert code == TIMEOUT
    assert "secret" not in code and "secret" not in user_hint(code)


def test_every_code_has_an_actionable_spanish_hint():
    for code in (RATE_LIMIT, TIMEOUT, DNS, TLS_CERTIFICATE, TLS, PROXY_AUTH, CONNECTION):
        assert user_hint(code)
    assert "503" in user_hint("HTTP_503")
    assert user_hint(UNKNOWN) == ""


def test_ssl_context_verifies_and_adds_certifi_roots():
    import certifi

    ssl_context.cache_clear()
    context = ssl_context()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    default = ssl.create_default_context()
    default.load_verify_locations(cafile=certifi.where())
    # Same roots as default + certifi: the union, never fewer than either.
    assert context.cert_store_stats()["x509_ca"] >= default.cert_store_stats()["x509_ca"]
    assert context.cert_store_stats()["x509_ca"] > 0


def test_ca_bundle_contains_certifi_and_windows_roots(tmp_path, monkeypatch):
    import certifi

    windows_root = "-----BEGIN CERTIFICATE-----\nU1lOVEhFVElD\n-----END CERTIFICATE-----\n"
    monkeypatch.setattr(network_trust, "_windows_store_pems", lambda: [windows_root])
    bundle = ca_bundle_path(tmp_path)
    content = Path(bundle).read_text(encoding="ascii")
    assert Path(certifi.where()).read_text(encoding="ascii") in content
    assert windows_root in content
    assert ca_bundle_path(tmp_path) == bundle  # rewritten only when it changes


def test_ca_bundle_never_disables_verification(tmp_path, monkeypatch):
    blocked = tmp_path / "file-not-directory"
    blocked.write_text("x")
    monkeypatch.setattr(network_trust, "_windows_store_pems", lambda: ["pem"])
    assert ca_bundle_path(blocked) not in (False, None, "")
    monkeypatch.setattr(network_trust, "_certifi_path", lambda: "")
    monkeypatch.setattr(network_trust, "_windows_store_pems", lambda: [])
    assert ca_bundle_path(tmp_path) is True


def test_windows_store_only_keeps_server_authentication_roots(monkeypatch):
    der = ssl.PEM_cert_to_DER_cert(
        "-----BEGIN CERTIFICATE-----\nU1lOVEhFVElD\n-----END CERTIFICATE-----\n"
    )
    entries = {
        "ROOT": [
            (der, "x509_asn", True),
            (der, "x509_asn", {"1.3.6.1.5.5.7.3.3"}),  # code signing only
            (der, "pkcs_7_asn", True),
        ],
        "CA": [(der, "x509_asn", {"1.3.6.1.5.5.7.3.1"})],
    }
    monkeypatch.setattr(ssl, "enum_certificates", lambda store: entries[store], raising=False)
    assert len(network_trust._windows_store_pems()) == 2


def test_update_download_uses_the_combined_trust(monkeypatch):
    import update_download

    calls = []
    monkeypatch.setattr(network_trust, "ca_bundle_path", lambda: "bundle.pem")
    monkeypatch.setattr(
        update_download.requests, "get", lambda url, **kw: calls.append(kw) or "ok"
    )
    assert update_download._trusted_get("https://github.com/x", timeout=5) == "ok"
    assert calls == [{"verify": "bundle.pem", "timeout": 5}]
