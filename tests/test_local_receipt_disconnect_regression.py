"""A lost connection must keep a local receipt retryable (audit H2, v1.3.18).

Synthetic receipts in a temporary SQLite store; no central database.
"""

from unittest.mock import Mock

import psycopg2
import pytest

import receipt_continuity
from admission_hybrid import is_temporary_connection_error
from local_receipts import LocalReceiptStore, LocalReceiptSynchronizer
from tests.test_local_receipts import receipt_job

SSL_DROP = "SSL connection has been closed unexpectedly"
DISCONNECTS = [
    psycopg2.OperationalError(SSL_DROP),
    psycopg2.OperationalError(
        "could not receive data from server: Connection reset by peer"
    ),
    psycopg2.OperationalError("terminating connection due to administrator command"),
    psycopg2.InterfaceError("connection already closed"),
]
PERMANENT = [
    psycopg2.OperationalError('password authentication failed for user "sigeh"'),
    psycopg2.OperationalError('database "sigeh" does not exist'),
    ValueError("La atención local necesita revisión en Admisión."),
    PermissionError("Tu rol no puede facturar pacientes sin seguro."),
]


def local_store(tmp_path):
    store = LocalReceiptStore(tmp_path / "receipts.db")
    identity = store.enqueue(receipt_job())
    return store, identity


def states(store):
    return [row["state"] for row in store.rows("demo")]


def error_id(error):
    return f"{type(error).__name__}-{str(error)[:28]}"


@pytest.mark.parametrize("error", DISCONNECTS, ids=error_id)
def test_disconnect_is_classified_as_temporary(error):
    assert is_temporary_connection_error(error)


@pytest.mark.parametrize("error", PERMANENT, ids=error_id)
def test_configuration_and_business_errors_are_not_temporary(error):
    assert not is_temporary_connection_error(error)


def test_synchronizer_keeps_receipt_pending_after_disconnect(tmp_path):
    store, _identity = local_store(tmp_path)
    publish = Mock(side_effect=psycopg2.OperationalError(SSL_DROP))
    LocalReceiptSynchronizer(store, publish, is_temporary_connection_error).run("demo")
    assert states(store) == ["PENDING"]


def test_online_save_disconnect_falls_back_to_local_copy(tmp_path, monkeypatch):
    import CALCULOS_QT as app

    store, identity = local_store(tmp_path)
    monkeypatch.setattr(receipt_continuity, "local_receipt_store", lambda: store)
    worker = app.PDFDatabaseWorker(username="demo")
    monkeypatch.setattr(worker, "_save_local_receipt", Mock())
    handled = worker._handle_local_failure(
        receipt_job(), identity, psycopg2.OperationalError(SSL_DROP)
    )
    assert (handled, states(store)) == (True, ["PENDING"])


def test_receipt_parked_in_review_by_an_old_disconnect_is_published(tmp_path):
    store, identity = local_store(tmp_path)
    store.record_failure(identity, psycopg2.OperationalError(SSL_DROP), review=True)
    publish = Mock(return_value=(10, 5001))
    result = LocalReceiptSynchronizer(
        store, publish, is_temporary_connection_error
    ).run("demo")
    assert (result["confirmed"], states(store)) == (1, ["SYNCED"])


def test_business_rejection_stays_in_review(tmp_path):
    store, _identity = local_store(tmp_path)
    publish = Mock(
        side_effect=ValueError("La atención local necesita revisión en Admisión.")
    )
    synchronizer = LocalReceiptSynchronizer(
        store, publish, is_temporary_connection_error
    )
    synchronizer.run("demo")
    publish.side_effect = None
    publish.return_value = (10, 5001)
    second_run = synchronizer.run("demo")
    assert publish.call_count == 1
    assert second_run["confirmed"] == 0
    assert states(store) == ["REVIEW"]
