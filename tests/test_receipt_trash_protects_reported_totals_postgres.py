"""Trash must not hide invoiced or paid receipts (audit F1, v1.3.18).

Disposable PostgreSQL from the existing fixture; synthetic receipts; never production.
"""

import psycopg2
import pytest
from psycopg2.extras import RealDictCursor

import CALCULOS_QT as app
from tests import test_billing_consistency_postgres as pg

server = pg.server
AUDITOR = {"username": "auditor.demo", "role": app.ROLE_AUDIT, "is_active": 1}

SCHEMA = """
CREATE TABLE recibos(
  id BIGINT PRIMARY KEY, numero INT, nombre TEXT, fecha TEXT, total NUMERIC(14,2),
  estado_facturacion TEXT, is_deleted INT DEFAULT 0, deleted_at TEXT,
  deleted_by TEXT, deleted_reason TEXT);
CREATE TABLE receipt_self_pay(
  receipt_id BIGINT PRIMARY KEY REFERENCES recibos(id),
  coverage TEXT, payment_status TEXT, paid_at TIMESTAMPTZ);
CREATE TABLE billing_batches(id INT PRIMARY KEY, status TEXT);
CREATE TABLE billing_batch_receipts(batch_id INT, recibo_id BIGINT, included INT);
CREATE TABLE action_history(username TEXT, action TEXT, details TEXT, created_at TEXT);
"""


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

    def execute(self, sql, params=()):
        cursor = self.con.cursor(cursor_factory=RealDictCursor)
        cursor.execute(sql, params)
        return cursor


@pytest.fixture
def billing(server, monkeypatch):
    with Connection(server) as con:
        con.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        con.execute(SCHEMA)
    monkeypatch.setattr(app, "db_connect", lambda: Connection(server))
    monkeypatch.setattr(app, "get_user", lambda _username: dict(AUDITOR))
    return lambda: Connection(server)


def insert_receipt(con, receipt_id, status, payment_status=None):
    con.execute(
        "INSERT INTO recibos(id,numero,nombre,fecha,total,estado_facturacion) "
        "VALUES(%s,%s,'PACIENTE SINTETICO','2026-12-01',1500,%s)",
        (receipt_id, receipt_id, status),
    )
    if payment_status:
        con.execute(
            "INSERT INTO receipt_self_pay VALUES(%s,'NO_ASEGURADO',%s,NOW())",
            (receipt_id, payment_status),
        )


def test_control_pending_receipt_can_be_trashed(billing):
    with billing() as con:
        insert_receipt(con, 1, app.BILLING_PENDING)
    assert [row["id"] for row in app.move_receipts_to_trash([1], AUDITOR, "duplicado")] == [1]


def test_invoiced_receipt_cannot_be_trashed_with_pending_permission(billing):
    with billing() as con:
        insert_receipt(con, 2, app.BILLING_INVOICED)
    with pytest.raises(ValueError):
        app.move_receipts_to_trash([2], AUDITOR, "duplicado")


def test_paid_self_pay_receipt_cannot_leave_cash_closure_silently(billing):
    with billing() as con:
        insert_receipt(con, 3, app.BILLING_PENDING, payment_status="PAGADO")
    with pytest.raises(ValueError):
        app.move_receipts_to_trash([3], AUDITOR, "")


def test_rejected_batch_leaves_every_receipt_in_place(billing):
    with billing() as con:
        insert_receipt(con, 4, app.BILLING_PENDING)
        insert_receipt(con, 5, app.BILLING_INVOICED)
    with pytest.raises(ValueError, match="facturado"):
        app.move_receipts_to_trash([4, 5], AUDITOR, "duplicado")
    with billing() as con:
        flags = con.execute("SELECT id,is_deleted FROM recibos ORDER BY id").fetchall()
    assert [(row["id"], row["is_deleted"]) for row in flags] == [(4, 0), (5, 0)]


def test_exonerated_self_pay_receipt_can_still_be_trashed(billing):
    with billing() as con:
        insert_receipt(con, 6, app.BILLING_PENDING)
        con.execute(
            "INSERT INTO receipt_self_pay VALUES(6,'NO_ASEGURADO','EXONERADO',NULL)"
        )
    assert [row["id"] for row in app.move_receipts_to_trash([6], AUDITOR, "error")] == [6]
