"""Caché local, ligada al dispositivo, para login de contingencia offline."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from user_permissions import overrides_for
from password_secrets import ITERATIONS, offline_verifier_matches

# Offline login stays valid this long after the last online login on the device.
OFFLINE_LOGIN_VALID_HOURS = 72
OFFLINE_LOGIN_VALID_DAYS = OFFLINE_LOGIN_VALID_HOURS // 24
# A clock set further back than this before the last online login is rejected.
CLOCK_ROLLBACK_TOLERANCE = timedelta(minutes=5)
PBKDF2_ITERATIONS = ITERATIONS


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def default_offline_auth_path() -> Path:
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return local / "HospitalProvincial" / "FacturacionMedica" / "offline_auth.sqlite3"


def _aware(value: datetime | None) -> datetime:
    instant = value or _utc_now()
    return instant if instant.tzinfo else instant.replace(tzinfo=timezone.utc)


def _parse_instant(text: Any) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(str(text)))
    except ValueError:
        return None


def offline_expiry(row: Mapping[str, Any]) -> datetime | None:
    """Earlier of the stored expiry and 72 h after the last online login."""
    stored = _parse_instant(row["offline_valid_until"])
    last_online = _parse_instant(row["last_online_auth_at"])
    if stored is None or last_online is None:
        return None
    return min(stored, last_online + timedelta(hours=OFFLINE_LOGIN_VALID_HOURS))


def offline_window_open(row: Mapping[str, Any], instant: datetime) -> bool:
    expiry = offline_expiry(row)
    last_online = _parse_instant(row["last_online_auth_at"])
    if expiry is None or last_online is None:
        return False
    return last_online - CLOCK_ROLLBACK_TOLERANCE <= instant <= expiry


def _derive(password: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256",
        str(password or "").encode("utf-8"),
        salt,
        max(120_000, int(iterations)),
    )


class OfflineAuthCache:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or default_offline_auth_path())

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as con:
            con.execute(
                """CREATE TABLE IF NOT EXISTS offline_auth_cache(
                       user_id TEXT NOT NULL,
                       username TEXT NOT NULL COLLATE NOCASE,
                       full_name TEXT NOT NULL DEFAULT '',
                       role_snapshot TEXT NOT NULL,
                       password_verifier BLOB NOT NULL,
                       password_salt BLOB NOT NULL,
                       verifier_iterations INTEGER NOT NULL,
                       device_id TEXT NOT NULL,
                       last_online_auth_at TEXT NOT NULL,
                       offline_valid_until TEXT NOT NULL,
                       PRIMARY KEY(username,device_id)
                   )"""
            )

            columns = {
                row[1] for row in con.execute("PRAGMA table_info(offline_auth_cache)")
            }
            if "permission_overrides" not in columns:
                con.execute(
                    "ALTER TABLE offline_auth_cache ADD COLUMN permission_overrides TEXT NOT NULL DEFAULT '{}'"
                )
            if "credential_fingerprint" not in columns:
                con.execute(
                    "ALTER TABLE offline_auth_cache ADD COLUMN credential_fingerprint TEXT NOT NULL DEFAULT ''"
                )

    def forget(self, username: str, device_id: str) -> None:
        """Drop the offline verifier after the central server rejects the login."""
        self.initialize()
        with sqlite3.connect(self.path) as con:
            con.execute(
                "DELETE FROM offline_auth_cache WHERE username=? AND device_id=?",
                (str(username or "").strip(), str(device_id or "").strip()),
            )

    def refresh_permissions(self, username, device_id, user):
        self.initialize()
        with sqlite3.connect(self.path) as con:
            if not user.get("is_active", True):
                con.execute(
                    "DELETE FROM offline_auth_cache WHERE username=? AND device_id=?",
                    (username, device_id),
                )
                return
            con.execute(
                """UPDATE offline_auth_cache SET role_snapshot=?,permission_overrides=?
                   WHERE username=? AND device_id=? AND (role_snapshot<>? OR permission_overrides<>?)""",
                (
                    user["role"],
                    json.dumps(overrides_for(user), sort_keys=True),
                    username,
                    device_id,
                    user["role"],
                    json.dumps(overrides_for(user), sort_keys=True),
                ),
            )

    def store_online_auth(
        self,
        user: Mapping[str, Any],
        password: str,
        device_id: str,
        *,
        now: datetime | None = None,
        valid_hours: int = OFFLINE_LOGIN_VALID_HOURS,
    ) -> None:
        username = str(user.get("username") or "").strip()
        role = str(user.get("role") or "").strip()
        if not username or not role or not password or not str(device_id or "").strip():
            raise ValueError("Usuario, rol, contraseña y dispositivo son obligatorios.")
        instant = _aware(now)
        salt = secrets.token_bytes(16)
        verifier = _derive(password, salt)
        hours = min(max(1, int(valid_hours)), OFFLINE_LOGIN_VALID_HOURS)
        valid_until = instant + timedelta(hours=hours)
        self.initialize()
        with sqlite3.connect(self.path) as con:
            con.execute(
                """INSERT INTO offline_auth_cache(
                       user_id,username,full_name,role_snapshot,password_verifier,
                       password_salt,verifier_iterations,device_id,
                       last_online_auth_at,offline_valid_until,permission_overrides,
                       credential_fingerprint
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(username,device_id) DO UPDATE SET
                       user_id=excluded.user_id,full_name=excluded.full_name,
                       role_snapshot=excluded.role_snapshot,
                       password_verifier=excluded.password_verifier,
                       password_salt=excluded.password_salt,
                       verifier_iterations=excluded.verifier_iterations,
                       last_online_auth_at=excluded.last_online_auth_at,
                       offline_valid_until=excluded.offline_valid_until,
                       permission_overrides=excluded.permission_overrides,
                       credential_fingerprint=excluded.credential_fingerprint""",
                (
                    str(user.get("id", user.get("user_id", "")) or ""),
                    username,
                    str(user.get("full_name", user.get("display_name", "")) or ""),
                    role,
                    verifier,
                    salt,
                    PBKDF2_ITERATIONS,
                    str(device_id),
                    instant.isoformat(),
                    valid_until.isoformat(),
                    json.dumps(overrides_for(user), sort_keys=True),
                    str(user.get("_credential_fingerprint") or ""),
                ),
            )

    def authenticate(
        self,
        username: str,
        password: str,
        device_id: str,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        self.initialize()
        with sqlite3.connect(self.path) as con:
            con.row_factory = sqlite3.Row
            row = con.execute(
                """SELECT * FROM offline_auth_cache
                   WHERE username=? AND device_id=?""",
                (str(username or "").strip(), str(device_id or "").strip()),
            ).fetchone()
        if not row or not offline_window_open(row, _aware(now)):
            return None
        if not offline_verifier_matches(
            password,
            row["password_salt"],
            row["password_verifier"],
            row["verifier_iterations"],
        ):
            return None
        self._upgrade_verifier(row, password)
        return {
            "id": str(row["user_id"]),
            "user_id": str(row["user_id"]),
            "username": str(row["username"]),
            "full_name": str(row["full_name"]),
            "role": str(row["role_snapshot"]),
            "permission_overrides": json.loads(str(row["permission_overrides"])),
            "is_active": 1,
            "_offline_login": True,
            "_offline_valid_until": offline_expiry(row).isoformat(),
            "_credential_fingerprint": str(row["credential_fingerprint"] or ""),
        }

    def _upgrade_verifier(self, row, password):
        if int(row["verifier_iterations"]) >= PBKDF2_ITERATIONS:
            return
        salt = secrets.token_bytes(16)
        verifier = _derive(password, salt)
        with sqlite3.connect(self.path) as con:
            con.execute(
                """UPDATE offline_auth_cache
                   SET password_verifier=?,password_salt=?,verifier_iterations=?
                   WHERE username=? AND device_id=? AND password_verifier=?""",
                (
                    verifier,
                    salt,
                    PBKDF2_ITERATIONS,
                    row["username"],
                    row["device_id"],
                    row["password_verifier"],
                ),
            )

    def list_valid_usernames(
        self,
        device_id: str,
        *,
        now: datetime | None = None,
    ) -> list[str]:
        self.initialize()
        instant = _aware(now)
        with sqlite3.connect(self.path) as con:
            con.row_factory = sqlite3.Row
            rows = con.execute(
                """SELECT username,offline_valid_until,last_online_auth_at
                   FROM offline_auth_cache WHERE device_id=?
                   ORDER BY username COLLATE NOCASE""",
                (str(device_id or "").strip(),),
            ).fetchall()
        return [str(row["username"]) for row in rows if offline_window_open(row, instant)]

    def contains_plaintext_password(self, password: str) -> bool:
        """Diagnóstico de seguridad para pruebas; no expone el verificador."""
        if not self.path.exists() or not password:
            return False
        return str(password).encode("utf-8") in self.path.read_bytes()


__all__ = [
    "OFFLINE_LOGIN_VALID_DAYS",
    "OFFLINE_LOGIN_VALID_HOURS",
    "OfflineAuthCache",
    "default_offline_auth_path",
]
