"""Admission cannot void an attention that Billing invoiced or reserved (audit A2, v1.3.18).

Disposable PostgreSQL from the existing fixture; synthetic UUIDs; never production.
"""

import json
import uuid

import psycopg2
import pytest
from psycopg2.extras import DictCursor

import admission_hybrid
from admission_hybrid import (
    POSTGRES_HYBRID_SCHEMA,
    AdmissionCloudRepository,
    SyncConflict,
    SyncEvent,
)
from tests import test_billing_consistency_postgres as pg

server = pg.server
SESSION = str(uuid.uuid4())
SOURCE = str(uuid.uuid4())
DEVICE = "PC-ADMISION"


class Connection:
    def __init__(self, dsn):
        self.raw = psycopg2.connect(dsn)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_args):
        try:
            self.raw.rollback() if exc_type else self.raw.commit()
        finally:
            self.raw.close()

    def execute(self, sql, params=None):
        cursor = self.raw.cursor(cursor_factory=DictCursor)
        cursor.execute(sql, params)
        return cursor


def sync_event_ddl():
    statements = (part.strip() for part in POSTGRES_HYBRID_SCHEMA.split(";"))
    return [
        sql
        for sql in statements
        if sql.startswith(
            ("CREATE TABLE IF NOT EXISTS admission_sync_events(",
             "CREATE TABLE IF NOT EXISTS admission_operational_turn_intervals(",
             "ALTER TABLE admission_sync_events ")
        )
    ]


@pytest.fixture
def central(server, monkeypatch):
    with Connection(server) as con:
        con.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        for statement in sync_event_ddl():
            con.execute(statement)
        con.execute(
            """CREATE TABLE admission_operational_sessions(
                 operational_session_id UUID PRIMARY KEY, active_username TEXT,
                 generation INT, status TEXT, turn_id BIGINT,
                 operational_source_id UUID, updated_at TIMESTAMPTZ DEFAULT NOW());
               CREATE TABLE admission_operational_devices(
                 operational_session_id UUID, device_id TEXT, station_role TEXT);
               CREATE TABLE admission_attention_projection(
                 global_attention_id UUID PRIMARY KEY, attention_id INT,
                 source_instance_id TEXT, server_revision INT DEFAULT 1,
                 is_deleted BOOLEAN DEFAULT FALSE);
               CREATE TABLE recibos(
                 id SERIAL PRIMARY KEY, is_deleted INT DEFAULT 0,
                 admission_global_attention_id UUID, admission_atencion_id INT,
                 admission_source_instance_id TEXT);
               CREATE TABLE admission_billing_claims(
                 source_instance_id TEXT, attention_id INT, receipt_id INT,
                 processed_at TIMESTAMPTZ, expires_at TIMESTAMPTZ);"""
        )
        con.execute(
            "INSERT INTO admission_operational_sessions VALUES(%s,'ADMISION',1,'ACTIVE',77,%s)",
            (SESSION, SOURCE),
        )
        con.execute(
            "INSERT INTO admission_operational_devices VALUES(%s,%s,'PRIMARY')",
            (SESSION, DEVICE),
        )
    # The projection write is not under test; only the guard before it is.
    monkeypatch.setattr(
        AdmissionCloudRepository, "_materialize_attention", lambda *_a, **_k: None
    )
    return lambda: Connection(server)


def attention(central, attention_id):
    global_id = str(uuid.uuid4())
    with central() as con:
        con.execute(
            "INSERT INTO admission_attention_projection VALUES(%s,%s,'SRC-1',1,FALSE)",
            (global_id, attention_id),
        )
    return global_id


def delete_event(global_id):
    return SyncEvent(
        event_uuid=str(uuid.uuid4()),
        entity_type="attention",
        entity_uuid=global_id,
        operation="DELETE",
        payload={"source_status": "ANULADA", "is_deleted": True},
        operational_session_id=SESSION,
        generation=1,
        device_id=DEVICE,
        created_at="2026-12-06T08:00:00+00:00",
        base_version=1,
    )


def push_delete(central, global_id):
    return AdmissionCloudRepository(central).push_event(delete_event(global_id))


def reason(error):
    return json.loads(str(error.value))["reason_code"]


def stored_events(central):
    with central() as con:
        return con.execute("SELECT COUNT(*) FROM admission_sync_events").fetchone()[0]


def test_unbilled_attention_can_be_voided(central):
    assert push_delete(central, attention(central, 1)) > 0
    assert stored_events(central) == 1


def test_attention_with_linked_receipt_cannot_be_voided(central):
    global_id = attention(central, 2)
    with central() as con:
        con.execute("INSERT INTO recibos(admission_global_attention_id) VALUES(%s)", (global_id,))
    with pytest.raises(SyncConflict) as error:
        push_delete(central, global_id)
    assert reason(error) == "ATTENTION_BILLED"
    assert stored_events(central) == 0


def test_legacy_receipt_link_also_blocks_the_void(central):
    global_id = attention(central, 3)
    with central() as con:
        con.execute(
            "INSERT INTO recibos(admission_atencion_id,admission_source_instance_id) VALUES(3,'SRC-1')"
        )
    with pytest.raises(SyncConflict) as error:
        push_delete(central, global_id)
    assert reason(error) == "ATTENTION_BILLED"


def test_receipt_in_trash_does_not_block_the_void(central):
    global_id = attention(central, 4)
    with central() as con:
        con.execute(
            "INSERT INTO recibos(is_deleted,admission_global_attention_id) VALUES(1,%s)",
            (global_id,),
        )
    assert push_delete(central, global_id) > 0


def test_attention_reserved_by_billing_cannot_be_voided(central):
    global_id = attention(central, 5)
    with central() as con:
        con.execute(
            "INSERT INTO admission_billing_claims VALUES('SRC-1',5,NULL,NULL,NOW()+INTERVAL '20 minutes')"
        )
    with pytest.raises(SyncConflict) as error:
        push_delete(central, global_id)
    assert reason(error) == "ATTENTION_CLAIMED_BY_BILLING"


def test_expired_reservation_does_not_block_the_void(central):
    global_id = attention(central, 6)
    with central() as con:
        con.execute(
            "INSERT INTO admission_billing_claims VALUES('SRC-1',6,NULL,NULL,NOW()-INTERVAL '1 minute')"
        )
    assert push_delete(central, global_id) > 0


def test_offline_delete_from_an_old_generation_is_also_rejected(central):
    global_id = attention(central, 7)
    with central() as con:
        con.execute("INSERT INTO recibos(admission_global_attention_id) VALUES(%s)", (global_id,))
        con.execute("UPDATE admission_operational_sessions SET generation=2")
    with pytest.raises(SyncConflict) as error:
        push_delete(central, global_id)
    assert reason(error) == "ATTENTION_BILLED"


def test_online_cancellation_shows_a_readable_message(monkeypatch):
    repository = AdmissionCloudRepository(lambda: None)
    current = {"server_revision": 1, "event": {"payload_json": {}}}
    monkeypatch.setattr(repository, "get_attention_by_global_id", lambda *_a, **_k: current)
    conflict = SyncConflict(json.dumps({
        "reason_code": "ATTENTION_BILLED",
        "message": admission_hybrid.BILLED_ATTENTION_REASONS["ATTENTION_BILLED"],
    }))
    monkeypatch.setattr(repository, "push_event", lambda _event: (_ for _ in ()).throw(conflict))
    session = admission_hybrid.OperationalSession(
        operational_session_id=SESSION, active_username="ADMISION", active_user_id="7",
        active_user_display_name="Admisión", primary_device_id=DEVICE,
        primary_login_session_id="login", turn_id=77, operational_source_id=SOURCE,
        status="ACTIVE", generation=1,
    )
    with pytest.raises(ValueError, match="recibo vinculado"):
        repository.cancel_attention(
            str(uuid.uuid4()),
            current_user={"id": 7, "username": "ADMISION", "role": "administrador"},
            reason="Registro duplicado",
            operational_session=session,
            device_id=DEVICE,
        )
