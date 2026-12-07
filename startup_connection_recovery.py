"""Classify startup failures without confusing a temporary outage with schema errors."""

import errno
import socket
import ssl
from collections.abc import Iterator, Mapping

_TRANSIENT_STATES = {"53300", "57P01", "57P02", "57P03"}
_INITIAL_CONNECTION_STAGES = {"DB_CONFIG_RESOLVED", "DB_NETWORK_PROBE"}
_NETWORK_ERROR_CODES = {
    errno.ECONNABORTED,
    errno.ECONNREFUSED,
    errno.ECONNRESET,
    errno.ENETDOWN,
    errno.ENETUNREACH,
    errno.EHOSTUNREACH,
    errno.ETIMEDOUT,
    10051,
    10054,
    10060,
    10061,
    11001,
}
_TERMINAL_MESSAGES = (
    (
        "credentials",
        (
            "password authentication failed",
            "no password supplied",
            "authentication failed",
            "no pg_hba.conf entry",
        ),
    ),
    (
        "configuration",
        (
            "database_url está vacía",
            "database_url no es válida",
            "no existe database_url",
            "database does not exist",
        ),
    ),
    (
        "tls",
        (
            "certificate verify failed",
            "certificate_verify_failed",
            "sslmode",
            "server does not support ssl",
        ),
    ),
)
_TRANSIENT_MESSAGES = (
    ("timeout", ("timeout expired", "timed out", "connect timeout")),
    (
        "dns",
        (
            "could not translate host name",
            "name or service not known",
            "no such host is known",
            "temporary failure in name resolution",
        ),
    ),
    (
        "connection",
        (
            "connection refused",
            "connection reset",
            "network is unreachable",
            "server closed the connection",
            "connection already closed",
            "connection not open",
            "ssl connection has been closed unexpectedly",
            "ssl syscall error: eof detected",
        ),
    ),
)
_RETRYABLE_REASONS = {"timeout", "dns", "connection", "unavailable"}
_RETRY_DELAYS_MS = (1500, 3000)


def _error_chain(error: BaseException) -> Iterator[BaseException]:
    seen = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _sqlstate(error: BaseException) -> str:
    return str(getattr(error, "pgcode", "") or getattr(error, "sqlstate", "") or "")


def _message_reason(
    error: BaseException, groups: tuple[tuple[str, tuple[str, ...]], ...]
) -> str:
    text = str(error).casefold()
    for reason, markers in groups:
        if any(marker in text for marker in markers):
            return reason
    return ""


def _terminal_reason(error: BaseException) -> str:
    state = _sqlstate(error)
    if state.startswith("28"):
        return "credentials"
    if state in {"3D000", "3F000"}:
        return "configuration"
    if state and not state.startswith("08") and state not in _TRANSIENT_STATES:
        return "initialization"
    if isinstance(error, ssl.SSLCertVerificationError):
        return "tls"
    return _message_reason(error, _TERMINAL_MESSAGES)


def _builtin_reason(error: BaseException) -> str:
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, socket.gaierror):
        return "dns"
    if isinstance(error, (ConnectionError, ssl.SSLEOFError)):
        return "connection"
    if isinstance(error, OSError):
        if {error.errno, getattr(error, "winerror", None)} & _NETWORK_ERROR_CODES:
            return "connection"
    return ""


def _transient_reason(error: BaseException) -> str:
    state = _sqlstate(error)
    if state.startswith("08"):
        return "connection"
    if state in _TRANSIENT_STATES:
        return "unavailable"
    return _builtin_reason(error) or _message_reason(error, _TRANSIENT_MESSAGES)


def _failure_reason(error: BaseException, stage: str) -> str:
    chain = tuple(_error_chain(error))
    for classify in (_terminal_reason, _transient_reason):
        for current in chain:
            reason = classify(current)
            if reason:
                return reason
    return "configuration" if stage == "DB_CONFIG_RESOLVED" else "initialization"


def bootstrap_failure_details(
    error: BaseException, stage: str, *, cancelled: bool = False
) -> dict[str, object]:
    if cancelled:
        return {"code": "DB-PROD-CANCELLED", "reason": "cancelled", "retryable": False}
    reason = _failure_reason(error, stage)
    retryable = reason in _RETRYABLE_REASONS
    code = (
        "DB-PROD-001"
        if retryable or stage in _INITIAL_CONNECTION_STAGES
        else "DB-PROD-002"
    )
    return {"code": code, "reason": reason, "retryable": retryable}


def connection_retry_delay(failure: Mapping[str, object], attempt: int) -> int | None:
    if not failure.get("retryable") or not 1 <= attempt <= len(_RETRY_DELAYS_MS):
        return None
    return _RETRY_DELAYS_MS[attempt - 1]


def connection_failure_message(failure: Mapping[str, object]) -> str:
    messages = {
        "configuration": "No está disponible una configuración válida para conectar este equipo con la base central.",
        "credentials": "El servidor rechazó las credenciales de conexión configuradas en este equipo.",
        "tls": "No se pudo verificar la conexión segura con el servidor de datos.",
        "dns": "No se pudo localizar el servidor de datos. Verifica la conexión de red.",
        "timeout": "El servidor de datos no respondió a tiempo. Puedes volver a intentar la conexión.",
        "connection": "Se interrumpió la conexión con la base central. Puedes volver a conectarte.",
        "unavailable": "El servidor de datos no está disponible temporalmente.",
    }
    return messages.get(
        str(failure.get("reason") or ""),
        "No fue posible preparar los servicios de datos del sistema.",
    )
