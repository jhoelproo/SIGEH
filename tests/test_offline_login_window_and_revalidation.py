"""Offline login is bounded to 72 h and revalidated before publishing (audit S1, v1.3.18).

Synthetic users and temporary SQLite files; no central database.
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import psycopg2

from admission_hybrid import is_temporary_connection_error
from local_receipts import LocalReceiptStore, LocalReceiptSynchronizer
from offline_auth import OFFLINE_LOGIN_VALID_HOURS, OfflineAuthCache
from password_secrets import credential_fingerprint, hash_secret
from tests.test_local_receipts import receipt_job

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
USER = {
    "id": 7,
    "username": "aux.demo",
    "role": "auxiliar",
    "is_active": 1,
    "_credential_fingerprint": "f" * 64,
}


def cache_with_login(tmp_path, password="Pass#1"):
    cache = OfflineAuthCache(tmp_path / "auth.sqlite3")
    cache.store_online_auth(USER, password, "device-b", now=NOW)
    return cache


def login(cache, at, password="Pass#1"):
    return cache.authenticate("aux.demo", password, "device-b", now=at)


def test_offline_login_works_inside_the_window(tmp_path):
    user = login(cache_with_login(tmp_path), NOW + timedelta(hours=71))
    assert user["_offline_login"] is True
    assert user["_credential_fingerprint"] == "f" * 64


def test_offline_login_expires_after_72_hours(tmp_path):
    cache = cache_with_login(tmp_path)
    assert OFFLINE_LOGIN_VALID_HOURS == 72
    assert login(cache, NOW + timedelta(hours=72, minutes=1)) is None
    assert cache.list_valid_usernames("device-b", now=NOW + timedelta(hours=73)) == []


def test_cache_written_by_older_version_is_capped_at_72_hours(tmp_path):
    cache = cache_with_login(tmp_path)
    with sqlite3.connect(cache.path) as con:  # 1.3.18 stored a 30-day expiry
        con.execute(
            "UPDATE offline_auth_cache SET offline_valid_until=?",
            ((NOW + timedelta(days=30)).isoformat(),),
        )
    assert login(cache, NOW + timedelta(days=10)) is None


def test_clock_set_back_before_last_online_login_is_rejected(tmp_path):
    assert login(cache_with_login(tmp_path), NOW - timedelta(days=1)) is None


def test_forget_removes_the_offline_verifier(tmp_path):
    cache = cache_with_login(tmp_path)
    cache.forget("aux.demo", "device-b")
    assert login(cache, NOW + timedelta(hours=1)) is None


def test_server_rejection_at_login_retires_offline_copy(tmp_path, monkeypatch):
    import CALCULOS_QT as app

    cache = cache_with_login(tmp_path)
    monkeypatch.setattr(app, "_OFFLINE_AUTH_CACHE", cache)
    monkeypatch.setattr(app, "CENTRAL_OFFLINE_BOOT", False)
    monkeypatch.setattr(app, "_local_device_identity", lambda: ("device-b", "B"))
    monkeypatch.setattr(app, "_run_with_fresh_pool_after_read_only", lambda *_a, **_k: None)
    assert app.authenticate_user_for_login("aux.demo", "Pass#1") is None
    assert login(cache, NOW + timedelta(hours=1)) is None


def test_fingerprint_changes_when_the_password_is_reset():
    old_hash, old_salt = hash_secret("Pass#1")
    new_hash, new_salt = hash_secret("Pass#2")
    old = credential_fingerprint({"password_hash": old_hash, "password_salt": old_salt})
    new = credential_fingerprint({"password_hash": new_hash, "password_salt": new_salt})
    assert old != new and len(old) == 64


def central_user(monkeypatch, *, password="Pass#1", active=1):
    import CALCULOS_QT as app

    digest, salt = hash_secret(password)
    row = {"username": "aux.demo", "is_active": active,
           "password_hash": digest, "password_salt": salt}
    monkeypatch.setattr(app, "get_user", lambda _name: dict(row))
    return app, credential_fingerprint(row)


def test_central_check_accepts_unchanged_credential(monkeypatch):
    app, fingerprint = central_user(monkeypatch)
    assert app.offline_credential_still_valid("aux.demo", fingerprint)


def test_central_check_rejects_reset_password(monkeypatch):
    app, _current = central_user(monkeypatch, password="Pass#2")
    old_hash, old_salt = hash_secret("Pass#1")
    stale = credential_fingerprint({"password_hash": old_hash, "password_salt": old_salt})
    assert not app.offline_credential_still_valid("aux.demo", stale)


def test_central_check_rejects_deactivated_user(monkeypatch):
    app, fingerprint = central_user(monkeypatch, active=0)
    assert not app.offline_credential_still_valid("aux.demo", fingerprint)


def test_central_check_rejects_cache_without_fingerprint(monkeypatch):
    app, _fingerprint = central_user(monkeypatch)
    assert not app.offline_credential_still_valid("aux.demo", "")


def local_queue(tmp_path):
    store = LocalReceiptStore(tmp_path / "receipts.db")
    store.enqueue(receipt_job())
    return store


def states(store):
    return [row["state"] for row in store.rows("demo")]


def test_revoked_offline_session_publishes_nothing_and_keeps_receipts(tmp_path):
    store = local_queue(tmp_path)
    publish = Mock(return_value=(10, 5001))
    sync = LocalReceiptSynchronizer(
        store, publish, is_temporary_connection_error, revalidate=lambda _u: False
    )
    assert sync.run("demo")["revoked"] == 1
    assert sync.run("demo")["revoked"] == 1
    assert (publish.call_count, states(store)) == (0, ["PENDING"])


def test_confirmed_offline_session_publishes(tmp_path):
    store = local_queue(tmp_path)
    revalidate = Mock(return_value=True)
    sync = LocalReceiptSynchronizer(
        store, Mock(return_value=(10, 5001)), is_temporary_connection_error,
        revalidate=revalidate,
    )
    assert sync.run("demo")["confirmed"] == 1
    assert states(store) == ["SYNCED"]
    sync.run("demo")
    assert revalidate.call_count == 1


def test_revalidation_waits_while_central_is_unreachable(tmp_path):
    store = local_queue(tmp_path)
    publish = Mock(return_value=(10, 5001))
    sync = LocalReceiptSynchronizer(
        store, publish, is_temporary_connection_error,
        revalidate=Mock(side_effect=psycopg2.OperationalError("could not connect")),
    )
    assert sync.run("demo")["deferred"] == 1
    assert (publish.call_count, states(store)) == (0, ["PENDING"])
