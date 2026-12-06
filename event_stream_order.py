"""Commit-ordered sequences for the central Admission event streams.

Replicas read ``WHERE sequence > cursor`` and then advance the cursor. A
BIGSERIAL value is taken at INSERT, not at COMMIT, so a transaction that
commits late can publish a lower sequence than one a replica already passed.
That event would never reach the replica.

A deferred constraint trigger fixes this on the server, for every client
version. At COMMIT it takes one lock per stream and reassigns the row's
sequence. The lock is held until the commit is visible, so sequences grow in
commit order. Because the lock is taken only at COMMIT, after all of the
transaction's other locks, it cannot deadlock with the per-entity advisory locks.
"""

from __future__ import annotations

from typing import Any

ATTENTION_EVENTS = "admission_sync_events"
PATIENT_DIRECTORY_EVENTS = "admission_patient_directory_events"

_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION sigeh_commit_ordered_event_sequence()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  qualified TEXT := quote_ident(TG_TABLE_SCHEMA) || '.' || quote_ident(TG_TABLE_NAME);
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('sigeh-event-stream:' || qualified));
  EXECUTE 'UPDATE ' || qualified
       || ' SET sequence=nextval(pg_get_serial_sequence('
       || quote_literal(qualified) || ',''sequence'')) WHERE event_uuid=$1'
    USING NEW.event_uuid;
  RETURN NULL;
END $$
"""

_TRIGGER_SQL = """
DO $$
BEGIN
  IF to_regclass('public.{table}') IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM pg_trigger
     WHERE tgname='trg_{table}_commit_order'
       AND tgrelid='public.{table}'::regclass
  ) THEN
    CREATE CONSTRAINT TRIGGER trg_{table}_commit_order
      AFTER INSERT ON public.{table}
      DEFERRABLE INITIALLY DEFERRED
      FOR EACH ROW EXECUTE FUNCTION sigeh_commit_ordered_event_sequence();
  END IF;
END $$
"""


def install_commit_ordered_sequences(connection: Any, *tables: str) -> None:
    """Install the deferred trigger idempotently; each statement runs whole."""
    connection.execute(_FUNCTION_SQL)
    for table in tables or (ATTENTION_EVENTS, PATIENT_DIRECTORY_EVENTS):
        if table not in (ATTENTION_EVENTS, PATIENT_DIRECTORY_EVENTS):
            raise ValueError(f"Flujo de eventos desconocido: {table}")
        connection.execute(_TRIGGER_SQL.format(table=table))
