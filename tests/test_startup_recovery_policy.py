import errno
import socket
import ssl

import pytest

from startup_connection_recovery import (
    bootstrap_failure_details,
    connection_failure_message,
    connection_retry_delay,
)


class DatabaseError(Exception):
    def __init__(self, state, message="Database error", *, attribute="pgcode"):
        super().__init__(message)
        setattr(self, attribute, state)


@pytest.mark.parametrize(
    "error,reason",
    [
        (TimeoutError(), "timeout"),
        (socket.gaierror(), "dns"),
        (ConnectionResetError(), "connection"),
        (ssl.SSLEOFError(), "connection"),
        (OSError(errno.ENETUNREACH, "unreachable"), "connection"),
        (DatabaseError("08006"), "connection"),
        (DatabaseError("08006", attribute="sqlstate"), "connection"),
        (DatabaseError("53300"), "unavailable"),
        (DatabaseError("57P01"), "unavailable"),
        (DatabaseError("57P02"), "unavailable"),
        (DatabaseError("57P03"), "unavailable"),
        (RuntimeError("timeout expired"), "timeout"),
        (RuntimeError("could not translate host name"), "dns"),
        (RuntimeError("connection already closed"), "connection"),
        (RuntimeError("SSL SYSCALL error: EOF detected"), "connection"),
    ],
)
def test_network_failures_are_recoverable_in_later_startup_stages(error, reason):
    failure = bootstrap_failure_details(error, "DB_POOL_READY")
    assert failure == {"code": "DB-PROD-001", "reason": reason, "retryable": True}


@pytest.mark.parametrize(
    "error,reason",
    [
        (DatabaseError("28P01"), "credentials"),
        (RuntimeError("password authentication failed"), "credentials"),
        (DatabaseError("3D000"), "configuration"),
        (DatabaseError("3F000"), "configuration"),
        (RuntimeError("DATABASE_URL no es válida"), "configuration"),
        (ssl.SSLCertVerificationError("invalid certificate"), "tls"),
        (RuntimeError("certificate verify failed"), "tls"),
        (DatabaseError("40P01", "deadlock detected"), "initialization"),
        (
            DatabaseError("57014", "canceling statement due to statement timeout"),
            "initialization",
        ),
        (PermissionError(errno.EACCES, "denied"), "initialization"),
        (FileNotFoundError("local file"), "initialization"),
        (ValueError("invalid value"), "initialization"),
    ],
)
def test_other_failures_do_not_trigger_automatic_reconnection(error, reason):
    assert bootstrap_failure_details(error, "DB_SCHEMA_CHECK") == {
        "code": "DB-PROD-002",
        "reason": reason,
        "retryable": False,
    }


def test_missing_configuration_keeps_its_specific_message():
    failure = bootstrap_failure_details(ValueError("Missing"), "DB_CONFIG_RESOLVED")
    assert failure == {
        "code": "DB-PROD-001",
        "reason": "configuration",
        "retryable": False,
    }
    assert "configuración válida" in connection_failure_message(failure)


@pytest.mark.parametrize("stage", ["DB_CONFIG_RESOLVED", "DB_NETWORK_PROBE"])
def test_initial_connection_errors_keep_the_existing_failure_code(stage):
    failure = bootstrap_failure_details(ValueError("invalid"), stage)
    assert failure["code"] == "DB-PROD-001"
    assert failure["retryable"] is False


def test_cancelled_startup_is_never_retried():
    assert bootstrap_failure_details(
        TimeoutError(), "DB_POOL_READY", cancelled=True
    ) == {"code": "DB-PROD-CANCELLED", "reason": "cancelled", "retryable": False}


@pytest.mark.parametrize("relation", ["__cause__", "__context__"])
def test_wrapped_network_errors_remain_recoverable(relation):
    wrapped = RuntimeError("Could not use DATABASE_URL")
    setattr(wrapped, relation, TimeoutError())
    assert bootstrap_failure_details(wrapped, "DATA_SERVICES_INIT")["retryable"] is True


def test_terminal_credentials_take_precedence_over_outer_timeout_text():
    wrapped = RuntimeError("connection timed out")
    wrapped.__cause__ = DatabaseError("28P01")
    assert (
        bootstrap_failure_details(wrapped, "DB_POOL_READY")["reason"] == "credentials"
    )


def test_cyclic_exception_chains_are_bounded():
    error = RuntimeError("invalid")
    error.__cause__ = error
    assert bootstrap_failure_details(error, "DB_SCHEMA_CHECK")["retryable"] is False


def test_schema_errors_are_not_hidden_by_an_outer_connection_message():
    wrapped = RuntimeError("connection already closed")
    wrapped.__cause__ = DatabaseError("42P01", "missing table")
    failure = bootstrap_failure_details(wrapped, "DB_SCHEMA_CHECK")
    assert failure["code"] == "DB-PROD-002"
    assert failure["retryable"] is False


def test_windows_network_error_numbers_are_supported():
    error = OSError("unreachable")
    error.winerror = 10060
    assert bootstrap_failure_details(error, "DATA_SERVICES_INIT")["retryable"] is True


@pytest.mark.parametrize(
    "attempt,delay", [(-1, None), (0, None), (1, 1500), (2, 3000), (3, None), (4, None)]
)
def test_automatic_retries_are_bounded_and_use_backoff(attempt, delay):
    assert connection_retry_delay({"retryable": True}, attempt) == delay
    assert connection_retry_delay({"retryable": False}, attempt) is None


@pytest.mark.parametrize(
    "reason",
    [
        "configuration",
        "credentials",
        "tls",
        "dns",
        "timeout",
        "connection",
        "unavailable",
        "initialization",
        "unknown",
        "",
    ],
)
def test_user_messages_are_specific_without_including_secrets(reason):
    message = connection_failure_message(
        {"reason": reason, "exception_message": "password=secret"}
    )
    assert message and "secret" not in message
