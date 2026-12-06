"""Central account protections and the minimum client version (audit S3 and M1, v1.3.18).

- Five failed attempts lock the login and the security-question recovery for 15 minutes.
- New passwords need at least 10 characters.
- ``sigeh_client_policy.minimum_version`` blocks older clients at login. Once
  every station runs 1.3.19 or later, new password hashes use the current PBKDF2
  cost instead of the legacy format older clients understand.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

PASSWORD_MIN_LENGTH = 10
LOCK_THRESHOLD = 5
LOCK_MINUTES = 15
# Clients from this version on read the versioned PBKDF2 format.
CURRENT_HASH_MIN_CLIENT = "1.3.19"
SCHEMA_LOCK_KEY = "sigeh-client-security-schema-v1"

READY_SQL = """
SELECT to_regclass('public.sigeh_client_policy') IS NOT NULL
 AND EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass('public.users')
            AND attname='failed_login_count' AND NOT attisdropped)
 AND EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass('public.users')
            AND attname='locked_until' AND NOT attisdropped)
"""

SCHEMA_SQL = """
ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_login_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS sigeh_client_policy(
 singleton SMALLINT PRIMARY KEY CHECK(singleton=1),
 minimum_version TEXT NOT NULL DEFAULT '0.0.0'
   CHECK(minimum_version ~ '^[0-9]+\\.[0-9]+\\.[0-9]+$'),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 updated_by TEXT NOT NULL DEFAULT 'SISTEMA');
INSERT INTO sigeh_client_policy(singleton) VALUES(1) ON CONFLICT DO NOTHING;
"""


class ClientVersionRejected(PermissionError):
    """This station runs a client older than the hospital allows."""


class AccountLocked(PermissionError):
    """Too many failed attempts; the account is temporarily locked."""


def version_tuple(value: Any) -> tuple[int, int, int]:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(value or "").strip().lstrip("vV"))
    if not match:
        raise ValueError(f"Versión no válida: {value!r}")
    return tuple(int(part) for part in match.groups())


def schema_ready(con) -> bool:
    row = con.execute(READY_SQL).fetchone()
    return bool(row and row[0])


def ensure_schema(con) -> bool:
    if schema_ready(con):
        return False
    con.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (SCHEMA_LOCK_KEY,))
    if schema_ready(con):
        return False
    con.execute(SCHEMA_SQL)
    return True


def minimum_client_version(con) -> str:
    """The policy minimum, or 0.0.0 when the policy table is not installed yet."""
    present = con.execute("SELECT to_regclass('public.sigeh_client_policy') IS NOT NULL AS ok").fetchone()
    if not present or not present["ok"]:
        return "0.0.0"
    row = con.execute(
        "SELECT minimum_version FROM sigeh_client_policy WHERE singleton=1"
    ).fetchone()
    return str(row["minimum_version"]) if row else "0.0.0"


def enforce_client_version(con, app_version: str) -> None:
    minimum = minimum_client_version(con)
    if version_tuple(app_version) < version_tuple(minimum):
        raise ClientVersionRejected(
            f"Esta estación usa SIGEH {app_version} y el hospital exige al menos "
            f"la versión {minimum}. Actualice SIGEH antes de iniciar sesión."
        )


def legacy_password_format_required(con) -> bool:
    """True while clients that only read the legacy hash format may still log in."""
    try:
        minimum = minimum_client_version(con)
        return version_tuple(minimum) < version_tuple(CURRENT_HASH_MIN_CLIENT)
    except Exception:  # noqa: BLE001 - when unsure, stay readable by every client
        return True


def set_minimum_client_version(con, version: str, *, admin_username: str, app_version: str) -> str:
    """Raise the minimum; refuse a version newer than the client applying it."""
    normalized = ".".join(str(part) for part in version_tuple(version))
    if version_tuple(normalized) > version_tuple(app_version):
        raise ValueError("No se puede exigir una versión más nueva que la de esta estación.")
    con.execute(
        """UPDATE sigeh_client_policy
              SET minimum_version=%s,updated_at=NOW(),updated_by=%s
            WHERE singleton=1""",
        (normalized, admin_username),
    )
    return normalized


def require_password_strength(password: str) -> None:
    if len(str(password or "")) < PASSWORD_MIN_LENGTH:
        raise ValueError(
            f"La contraseña debe tener al menos {PASSWORD_MIN_LENGTH} caracteres."
        )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _has_lock_columns(row) -> bool:
    return row is not None and "failed_login_count" in dict(row).keys()


def assert_not_locked(row, *, now: datetime | None = None) -> None:
    if not _has_lock_columns(row):
        return
    locked_until = dict(row).get("locked_until")
    if locked_until is None:
        return
    if isinstance(locked_until, str):
        locked_until = datetime.fromisoformat(locked_until)
    if locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    remaining = locked_until - (now or _now())
    if remaining.total_seconds() > 0:
        minutes = max(1, int(remaining.total_seconds() // 60) + 1)
        raise AccountLocked(
            "La cuenta está bloqueada temporalmente por intentos fallidos. "
            f"Intente de nuevo en {minutes} min o pida a un administrador que restablezca la contraseña."
        )


def record_failed_attempt(con, row) -> None:
    if not _has_lock_columns(row):
        return
    con.execute(
        """UPDATE users
              SET failed_login_count=failed_login_count+1,
                  locked_until=CASE WHEN failed_login_count+1>=%s
                                    THEN NOW()+make_interval(mins=>%s)
                                    ELSE locked_until END
            WHERE id=%s""",
        (LOCK_THRESHOLD, LOCK_MINUTES, row["id"]),
    )


def clear_failed_attempts(con, row) -> None:
    if not _has_lock_columns(row):
        return
    if int(dict(row).get("failed_login_count") or 0) or dict(row).get("locked_until"):
        con.execute(
            "UPDATE users SET failed_login_count=0,locked_until=NULL WHERE id=%s",
            (row["id"],),
        )
