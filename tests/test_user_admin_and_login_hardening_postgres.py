"""Account administration and login hardening (audit S2, S3 and M1, v1.3.18).

Disposable PostgreSQL from the existing fixture; synthetic users; never production.
"""

import psycopg2
import pytest
from psycopg2.extras import DictCursor

import CALCULOS_QT as app
import client_security
from password_secrets import ITERATIONS, hash_secret, needs_rehash
from tests import test_billing_consistency_postgres as pg

server = pg.server
GOOD = "Clave-Sintetica-01"


class Connection:
    def __init__(self, dsn):
        self.con = psycopg2.connect(dsn)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_args):
        try:
            self.con.rollback() if exc_type else self.con.commit()
        finally:
            self.con.close()

    def execute(self, sql, params=None):
        cursor = self.con.cursor(cursor_factory=DictCursor)
        cursor.execute(sql, params)
        return cursor


@pytest.fixture
def accounts(server, monkeypatch):
    with Connection(server) as con:
        con.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        con.execute(
            """CREATE TABLE users(
                 id SERIAL PRIMARY KEY, full_name TEXT, username TEXT UNIQUE, role TEXT,
                 password_hash TEXT, password_salt TEXT, security_question TEXT,
                 security_answer_hash TEXT, security_answer_salt TEXT,
                 is_active INT DEFAULT 1, created_at TEXT, last_login TEXT,
                 permission_overrides JSONB DEFAULT '{}'::jsonb)"""
        )
        client_security.ensure_schema(con)
    monkeypatch.setattr(app, "db_connect", lambda: Connection(server))
    logouts = []
    monkeypatch.setattr(
        app, "request_remote_logout",
        lambda username, by, reason="", **kw: logouts.append((username, by, kw)),
    )
    app.create_user("Admin", "adm.demo", GOOD, "Q", "respuesta")  # first user
    with Connection(server) as con:
        con.execute("UPDATE users SET role=%s WHERE username='adm.demo'", (app.ROLE_ADMIN,))
    app.create_user("Aux", "aux.demo", GOOD, "Q", "respuesta")
    return {"connect": lambda: Connection(server), "logouts": logouts}


ADMIN = {"username": "adm.demo", "role": app.ROLE_ADMIN, "is_active": 1}
AUX = {"username": "aux.demo", "role": app.ROLE_AUX, "is_active": 1}


def user_row(accounts, username):
    with accounts["connect"]() as con:
        return dict(con.execute("SELECT * FROM users WHERE username=%s", (username,)).fetchone())


# S2 ---------------------------------------------------------------------

def test_deactivated_admin_is_not_an_administrator():
    assert not app.user_is_admin({"username": "x", "role": app.ROLE_ADMIN, "is_active": 0})
    assert app.user_is_admin({"username": "x", "role": app.ROLE_ADMIN, "is_active": 1})


def test_session_snapshot_cannot_outlive_central_deactivation(accounts):
    app.set_user_active("adm.demo", False, actor=ADMIN)
    # The stale dict still says admin/active; the server re-reads the actor.
    with pytest.raises(PermissionError):
        app.set_user_active("adm.demo", True, actor=ADMIN)
    assert user_row(accounts, "adm.demo")["is_active"] == 0


@pytest.mark.parametrize(
    "operation",
    [
        lambda actor: app.update_user_role("aux.demo", app.ROLE_ADMIN, actor=actor),
        lambda actor: app.set_user_active("adm.demo", False, actor=actor),
        lambda actor: app.admin_reset_password("adm.demo", GOOD + "x", actor=actor),
        lambda actor: app.delete_user_db("adm.demo", actor=actor),
        lambda actor: app.create_user("N", "nuevo.admin", GOOD, "Q", "A", app.ROLE_ADMIN, actor=actor),
    ],
    ids=["role", "deactivate", "reset", "delete", "create-admin"],
)
def test_non_admin_cannot_administer_accounts(accounts, operation):
    for actor in (AUX, None, {"username": "aux.demo", "role": app.ROLE_ADMIN}):
        with pytest.raises(PermissionError):
            operation(actor)
    assert user_row(accounts, "aux.demo")["role"] == app.ROLE_AUX
    assert user_row(accounts, "adm.demo")["is_active"] == 1


def test_deactivation_closes_open_sessions(accounts):
    app.set_user_active("aux.demo", False, actor=ADMIN)
    assert accounts["logouts"] == [
        ("aux.demo", "adm.demo", {"close_all": True, "missing_ok": True})
    ]


def test_admin_cannot_delete_own_account(accounts):
    with pytest.raises(PermissionError):
        app.delete_user_db("adm.demo", actor=ADMIN)


# S3 ---------------------------------------------------------------------

def test_short_passwords_are_rejected_everywhere(accounts):
    with pytest.raises(ValueError, match="10 caracteres"):
        app.create_user("C", "corto", "abc123", "Q", "A")
    with pytest.raises(ValueError, match="10 caracteres"):
        app.admin_reset_password("aux.demo", "abc123", actor=ADMIN)
    with pytest.raises(ValueError, match="10 caracteres"):
        app.reset_password_by_security("aux.demo", "respuesta", "abc123")


def test_five_failed_logins_lock_the_account(accounts):
    for _ in range(client_security.LOCK_THRESHOLD):
        assert app.authenticate_user("aux.demo", "incorrecta") is None
    with pytest.raises(client_security.AccountLocked):
        app.authenticate_user("aux.demo", GOOD)


def test_successful_login_resets_the_failure_counter(accounts):
    for _ in range(client_security.LOCK_THRESHOLD - 1):
        app.authenticate_user("aux.demo", "incorrecta")
    assert app.authenticate_user("aux.demo", GOOD)["username"] == "aux.demo"
    assert user_row(accounts, "aux.demo")["failed_login_count"] == 0


def test_security_question_shares_the_lockout(accounts):
    for _ in range(client_security.LOCK_THRESHOLD):
        assert not app.reset_password_by_security("aux.demo", "otra", GOOD + "x")
    with pytest.raises(client_security.AccountLocked):
        app.reset_password_by_security("aux.demo", "respuesta", GOOD + "x")


def test_admin_reset_unlocks_the_account(accounts):
    for _ in range(client_security.LOCK_THRESHOLD):
        app.authenticate_user("aux.demo", "incorrecta")
    app.admin_reset_password("aux.demo", GOOD + "x", actor=ADMIN)
    assert app.authenticate_user("aux.demo", GOOD + "x")["username"] == "aux.demo"


def set_minimum(accounts, version):
    with accounts["connect"]() as con:
        con.execute("UPDATE sigeh_client_policy SET minimum_version=%s", (version,))


def test_hashes_stay_legacy_while_old_clients_are_allowed(accounts):
    assert needs_rehash(user_row(accounts, "aux.demo")["password_hash"])
    app.authenticate_user("aux.demo", GOOD)
    assert needs_rehash(user_row(accounts, "aux.demo")["password_hash"])


def test_login_upgrades_hash_once_old_clients_are_retired(accounts, monkeypatch):
    monkeypatch.setattr(app, "SIGEH_VERSION", client_security.CURRENT_HASH_MIN_CLIENT)
    set_minimum(accounts, client_security.CURRENT_HASH_MIN_CLIENT)
    assert app.authenticate_user("aux.demo", GOOD)
    stored = user_row(accounts, "aux.demo")["password_hash"]
    assert not needs_rehash(stored) and f"${ITERATIONS}$" in stored
    assert app.authenticate_user("aux.demo", GOOD)  # the upgraded hash still verifies


# M1 ---------------------------------------------------------------------

def test_client_below_minimum_version_cannot_log_in(accounts, monkeypatch):
    monkeypatch.setattr(app, "SIGEH_VERSION", "1.3.18")
    set_minimum(accounts, "1.3.19")
    with pytest.raises(client_security.ClientVersionRejected, match="1.3.19"):
        app.authenticate_user("aux.demo", GOOD)


def test_client_at_minimum_version_logs_in(accounts, monkeypatch):
    monkeypatch.setattr(app, "SIGEH_VERSION", "1.3.19")
    set_minimum(accounts, "1.3.19")
    assert app.authenticate_user("aux.demo", GOOD)["username"] == "aux.demo"


def test_minimum_cannot_exceed_the_version_applying_it(accounts):
    with accounts["connect"]() as con:
        with pytest.raises(ValueError):
            client_security.set_minimum_client_version(
                con, "9.0.0", admin_username="adm.demo", app_version="1.3.19"
            )
        assert client_security.set_minimum_client_version(
            con, "1.3.19", admin_username="adm.demo", app_version="1.3.19"
        ) == "1.3.19"


def test_schema_install_is_idempotent(accounts):
    with accounts["connect"]() as con:
        assert client_security.ensure_schema(con) is False
        assert client_security.minimum_client_version(con) == "0.0.0"


def test_new_hash_format_round_trips():
    digest, salt = hash_secret(GOOD)
    assert not needs_rehash(digest)
