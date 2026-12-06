"""An event committed late must still reach every replica (audit A1, v1.3.18).

Disposable PostgreSQL from the existing fixture; synthetic UUIDs; never production.
"""

import json
import threading
import uuid

import psycopg2
import pytest
from psycopg2.extras import RealDictCursor

from admission_hybrid import POSTGRES_HYBRID_SCHEMA, AdmissionCloudRepository
from event_stream_order import (
    ATTENTION_EVENTS,
    PATIENT_DIRECTORY_EVENTS,
    install_commit_ordered_sequences,
)
from patient_directory import POSTGRES_PATIENT_DIRECTORY_SCHEMA
from tests import test_billing_consistency_postgres as pg

server = pg.server
SESSION = str(uuid.uuid4())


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
        cursor = self.raw.cursor(cursor_factory=RealDictCursor)
        cursor.execute(sql, params)
        return cursor


def table_ddl(schema, table):
    """Production statements for one event table, taken verbatim from the schema."""
    statements = (part.strip() for part in schema.split(";"))
    return [
        sql
        for sql in statements
        if sql.startswith(
            (f"CREATE TABLE IF NOT EXISTS {table}(", f"ALTER TABLE {table} ")
        )
    ]


@pytest.fixture
def central(server):
    with Connection(server) as con:
        con.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        for statement in table_ddl(POSTGRES_HYBRID_SCHEMA, ATTENTION_EVENTS):
            con.execute(statement)
        con.execute(
            "CREATE TABLE admission_patient_directory(global_patient_id UUID PRIMARY KEY)"
        )
        for statement in table_ddl(
            POSTGRES_PATIENT_DIRECTORY_SCHEMA, PATIENT_DIRECTORY_EVENTS
        ):
            con.execute(statement)
        install_commit_ordered_sequences(con)
        install_commit_ordered_sequences(con)  # second run must be a no-op
    return lambda: Connection(server)


def insert_event(con, label):
    """Same columns the push paths write."""
    con.execute(
        """INSERT INTO admission_sync_events(
               event_uuid,entity_type,entity_uuid,operation,payload_json,
               operational_session_id,generation,origin_device_id)
           VALUES(%s,'attention',%s,'CREATE',%s::jsonb,%s,1,%s)
           RETURNING sequence""",
        (str(uuid.uuid4()), str(uuid.uuid4()), json.dumps({"label": label}), SESSION, label),
    )


def insert_patient_event(con, label):
    patient = str(uuid.uuid4())
    con.execute("INSERT INTO admission_patient_directory VALUES(%s)", (patient,))
    con.execute(
        """INSERT INTO admission_patient_directory_events(
               event_uuid,global_patient_id,operation,server_revision,payload_json)
           VALUES(%s,%s,'UPSERT',1,%s::jsonb)""",
        (str(uuid.uuid4()), patient, json.dumps({"label": label})),
    )


def labels(rows):
    return [row["payload_json"]["label"] for row in rows]


def read_after(central, table, cursor):
    with central() as con:
        return con.execute(
            f"SELECT sequence,payload_json FROM {table} WHERE sequence>%s ORDER BY sequence",
            (cursor,),
        ).fetchall()


def test_trigger_installs_once_per_stream(central):
    with central() as con:
        rows = con.execute(
            "SELECT tgrelid::regclass::TEXT AS rel FROM pg_trigger "
            "WHERE tgname LIKE 'trg_%%_commit_order' ORDER BY 1"
        ).fetchall()
    assert sorted(row["rel"] for row in rows) == sorted(
        [ATTENTION_EVENTS, PATIENT_DIRECTORY_EVENTS]
    )


def test_sequential_events_are_all_delivered(central):
    cloud = AdmissionCloudRepository(central)
    with central() as station_a:
        insert_event(station_a, "estacion-A")
    with central() as station_b:
        insert_event(station_b, "estacion-B")
    assert labels(cloud.events_after(0)) == ["estacion-A", "estacion-B"]


def test_event_committed_after_a_later_insert_is_not_skipped(central):
    cloud = AdmissionCloudRepository(central)
    station_a = central()
    try:
        insert_event(station_a, "estacion-A")  # inserted first, still uncommitted
        with central() as station_b:
            insert_event(station_b, "estacion-B")  # inserted later, commits first
        first_pull = cloud.events_after(0)
        cursor = max(event["sequence"] for event in first_pull)
        station_a.raw.commit()
    finally:
        station_a.raw.close()
    delivered = labels(first_pull) + labels(cloud.events_after(cursor))
    assert delivered == ["estacion-B", "estacion-A"]


def test_patient_directory_event_committed_late_is_not_skipped(central):
    station_a = central()
    try:
        insert_patient_event(station_a, "estacion-A")
        with central() as station_b:
            insert_patient_event(station_b, "estacion-B")
        first_pull = read_after(central, PATIENT_DIRECTORY_EVENTS, 0)
        cursor = max(row["sequence"] for row in first_pull)
        station_a.raw.commit()
    finally:
        station_a.raw.close()
    delivered = labels(first_pull) + labels(
        read_after(central, PATIENT_DIRECTORY_EVENTS, cursor)
    )
    assert delivered == ["estacion-B", "estacion-A"]


def test_rolled_back_event_leaves_no_row(central):
    with pytest.raises(RuntimeError), central() as con:
        insert_event(con, "descartado")
        raise RuntimeError("abort")
    assert read_after(central, ATTENTION_EVENTS, 0) == []


def test_stream_lock_does_not_deadlock_with_entity_locks(central):
    """A inserts, then waits for the entity B holds; B inserts and commits.

    A lock taken at INSERT time would deadlock here; the commit-time lock must not.
    """
    b_holds_entity = threading.Event()
    a_inserted = threading.Event()
    errors = []

    def station_a():
        try:
            with central() as con:
                con.execute("SET lock_timeout='10s'")
                b_holds_entity.wait(10)
                insert_event(con, "estacion-A")
                a_inserted.set()
                con.execute("SELECT pg_advisory_xact_lock(hashtext('entity:demo'))")
        except Exception as error:  # noqa: BLE001 - collected for the assertion
            errors.append(error)

    def station_b():
        try:
            with central() as con:
                con.execute("SET lock_timeout='10s'")
                con.execute("SELECT pg_advisory_xact_lock(hashtext('entity:demo'))")
                b_holds_entity.set()
                a_inserted.wait(10)
                insert_event(con, "estacion-B")
        except Exception as error:  # noqa: BLE001 - collected for the assertion
            errors.append(error)

    threads = [threading.Thread(target=station_a), threading.Thread(target=station_b)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert errors == []
    assert labels(read_after(central, ATTENTION_EVENTS, 0)) == ["estacion-B", "estacion-A"]
