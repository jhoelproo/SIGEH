"""The suite may only open PostgreSQL connections to this computer."""

import socket
import subprocess
import sys

import conftest
import psycopg2
import pytest
from psycopg2.pool import ThreadedConnectionPool

import CALCULOS_QT as app

EXTERNAL = "postgresql://qa:synthetic@db.example.invalid:5432/qa"


@pytest.fixture
def blocked(monkeypatch):
    """Keep the deliberate attempts below out of the end-of-run report."""
    attempts = []
    monkeypatch.setattr(conftest, "blocked_connections", attempts)
    return attempts


@pytest.fixture
def closed_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        yield probe.getsockname()[1]


@pytest.mark.parametrize(
    "dsn",
    [
        EXTERNAL,
        "host=203.0.113.7 dbname=qa",
        "host=127.0.0.1,db.example.invalid dbname=qa",
        "host=localhost hostaddr=203.0.113.7 dbname=qa",
        "host=127.0.0.1 service=central",
        "host=localhost.example.invalid dbname=qa",
        "dbname=qa",
    ],
)
def test_external_server_is_rejected(blocked, dsn):
    with pytest.raises(RuntimeError, match="no es local") as error:
        psycopg2.connect(dsn)
    assert dsn not in str(error.value)
    assert len(blocked) == 1
    assert "test_external_server_is_rejected" in blocked[0]


def test_external_server_is_rejected_through_keywords_and_pools(blocked):
    with pytest.raises(RuntimeError, match="no es local"):
        psycopg2.connect(host="db.example.invalid", dbname="qa")
    with pytest.raises(RuntimeError, match="no es local"):
        ThreadedConnectionPool(1, 2, EXTERNAL)


def test_application_pool_cannot_reach_an_external_server(blocked, monkeypatch):
    monkeypatch.setattr(app, "DB_URL", EXTERNAL)
    monkeypatch.setattr(app, "db_pool", None)
    with pytest.raises(RuntimeError, match="no es local"):
        app.init_pool()
    assert app.db_pool is None


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_local_server_is_allowed(blocked, closed_port, host):
    # Nothing listens there: "connection refused" proves the guard let it through.
    with pytest.raises(psycopg2.OperationalError):
        psycopg2.connect(f"postgresql://qa@{host}:{closed_port}/qa", connect_timeout=3)
    assert blocked == []


def test_child_processes_stay_on_this_computer(closed_port):
    code = (
        "import psycopg2\n"
        "try:\n"
        f"    psycopg2.connect(host='db.example.invalid', port={closed_port},"
        " dbname='qa', user='qa', connect_timeout=3)\n"
        "except psycopg2.OperationalError as error:\n"
        "    print(error)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30
    )
    assert "127.0.0.1" in result.stdout, result.stderr
    assert "could not translate host name" not in result.stdout
