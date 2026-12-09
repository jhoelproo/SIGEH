"""TLS trust and failure diagnosis for the SIGEH update channel.

Some hospital stations could not check for updates although the browser
reached GitHub. Two trust stores were in play and each one missed roots
the other had:

* ``urllib`` (release metadata) trusted only the roots already installed in
  the Windows store. Windows fetches missing roots on demand for its own
  clients, but Python never triggers that download, so a station whose store
  lacked GitHub's root failed with CERTIFICATE_VERIFY_FAILED.
* ``requests`` (package download) trusted only certifi, so a station behind
  an inspecting proxy, whose root lives only in the Windows store, failed.

Both now trust the union of the Windows store and certifi. Failures are
classified into stable codes that are logged and shown without any URL,
header or credential.
"""

from __future__ import annotations

import socket
import ssl
import tempfile
import urllib.error
from functools import lru_cache
from pathlib import Path

RATE_LIMIT = "RATE_LIMIT"
TIMEOUT = "TIMEOUT"
DNS = "DNS"
TLS_CERTIFICATE = "TLS_CERTIFICATE"
TLS = "TLS"
PROXY_AUTH = "PROXY_AUTH"
CONNECTION = "CONNECTION"
UNKNOWN = "UNKNOWN"

# Winsock / errno values for refused, reset, unreachable and timed-out sockets.
_TIMEOUT_CODES = {10060, 110}
_CONNECTION_CODES = {10050, 10051, 10053, 10054, 10061, 10065, 111, 104, 113}

USER_HINTS = {
    RATE_LIMIT: (
        "GitHub limitó temporalmente las consultas desde la red del hospital. "
        "SIGEH lo intentará de nuevo más tarde."
    ),
    TIMEOUT: (
        "La conexión a GitHub tardó demasiado. Revise la red o el firewall del "
        "hospital y vuelva a intentarlo."
    ),
    DNS: (
        "Este equipo no pudo resolver github.com. Revise el DNS o la conexión "
        "a internet."
    ),
    TLS_CERTIFICATE: (
        "No se pudo validar el certificado de GitHub. Revise que la fecha y la "
        "hora del equipo sean correctas."
    ),
    TLS: "La conexión segura con GitHub se interrumpió. Vuelva a intentarlo.",
    PROXY_AUTH: (
        "El proxy de la red pide autenticación. Consulte con el área de "
        "informática para permitir github.com."
    ),
    CONNECTION: (
        "La red bloqueó o cortó la conexión con GitHub. Revise el firewall o el "
        "proxy del hospital."
    ),
}


def user_hint(code: str) -> str:
    """Actionable Spanish explanation for a failure code (empty when unknown)."""
    if str(code).startswith("HTTP_"):
        return f"GitHub respondió con el error {code[5:]}. Vuelva a intentarlo más tarde."
    return USER_HINTS.get(code, "")


def _windows_store_pems() -> list[str]:
    enum = getattr(ssl, "enum_certificates", None)
    if enum is None:
        return []
    pems = []
    for store in ("ROOT", "CA"):
        try:
            entries = enum(store)
        except (OSError, PermissionError):
            continue
        for der, encoding, trust in entries:
            # Keep only X.509 certificates trusted for server authentication.
            if encoding != "x509_asn":
                continue
            if trust is not True and "1.3.6.1.5.5.7.3.1" not in trust:
                continue
            pems.append(ssl.DER_cert_to_PEM_cert(der))
    return pems


def _certifi_path() -> str:
    try:
        import certifi
    except ImportError:
        return ""
    return certifi.where()


@lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    """Default verification (Windows store) plus certifi's public roots."""
    context = ssl.create_default_context()
    certifi_path = _certifi_path()
    if certifi_path:
        try:
            context.load_verify_locations(cafile=certifi_path)
        except (OSError, ssl.SSLError):
            pass
    return context


def ca_bundle_path(directory: Path | None = None) -> str | bool:
    """PEM file with certifi plus the Windows store, for ``requests``.

    Returns True (requests' default verification) if the file cannot be
    written: trust is never disabled.
    """
    parts = []
    certifi_path = _certifi_path()
    if certifi_path:
        try:
            parts.append(Path(certifi_path).read_text(encoding="ascii"))
        except OSError:
            pass
    parts.extend(_windows_store_pems())
    if not parts:
        return True
    target_dir = Path(directory) if directory else Path(tempfile.gettempdir())
    target = target_dir / "sigeh-ca-bundle.pem"
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        content = "\n".join(parts)
        if not target.is_file() or target.read_text(encoding="ascii") != content:
            temporary = target.with_suffix(".tmp")
            temporary.write_text(content, encoding="ascii")
            temporary.replace(target)
    except (OSError, UnicodeError):
        return certifi_path or True
    return str(target)


def _reason(error: BaseException) -> BaseException:
    reason = getattr(error, "reason", None)
    return reason if isinstance(reason, BaseException) else error


def classify_network_error(error: BaseException) -> str:
    """Stable code for a failed HTTP call; never includes the error text."""
    if isinstance(error, urllib.error.HTTPError):
        headers = error.headers or {}
        if error.code == 407:
            return PROXY_AUTH
        if error.code == 429 or (
            error.code == 403 and str(headers.get("X-RateLimit-Remaining", "")) == "0"
        ):
            return RATE_LIMIT
        return f"HTTP_{error.code}"
    status = getattr(getattr(error, "response", None), "status_code", None)
    if isinstance(status, int):
        if status == 407:
            return PROXY_AUTH
        if status in (403, 429):
            return RATE_LIMIT if status == 429 or _remaining_zero(error) else f"HTTP_{status}"
        return f"HTTP_{status}"
    cause = _reason(error)
    for candidate in (cause, getattr(cause, "__cause__", None), getattr(cause, "__context__", None)):
        code = _classify_builtin(candidate)
        if code:
            return code
    text = str(cause).casefold()
    if "timed out" in text or "timeout" in text:
        return TIMEOUT
    if "certificate" in text:
        return TLS_CERTIFICATE
    if "getaddrinfo" in text or "name resolution" in text or "nameresolution" in text:
        return DNS
    if "proxy" in text and "407" in text:
        return PROXY_AUTH
    return UNKNOWN


def _remaining_zero(error) -> bool:
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    return str(headers.get("X-RateLimit-Remaining", "")) == "0"


def _classify_builtin(error) -> str:
    if error is None:
        return ""
    if isinstance(error, ssl.SSLCertVerificationError):
        return TLS_CERTIFICATE
    if isinstance(error, (TimeoutError, socket.timeout)):
        return TIMEOUT
    if isinstance(error, socket.gaierror):
        return DNS
    if isinstance(error, ssl.SSLError):
        return TLS
    if isinstance(error, OSError):
        codes = {error.errno, getattr(error, "winerror", None)}
        if codes & _TIMEOUT_CODES:
            return TIMEOUT
        if codes & _CONNECTION_CODES or isinstance(error, ConnectionError):
            return CONNECTION
    return ""
