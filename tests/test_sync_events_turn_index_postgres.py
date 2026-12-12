"""The next turn number comes from an index instead of reading every sync event."""

from contextlib import closing
from pathlib import Path

import psycopg2
import psycopg2.extras
import pytest

from admission_hybrid import OperationalSessionService
from tests.test_billing_consistency_postgres import server as server

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "supabase/migrations/20261212162000_index_sync_events_turn.sql"
)
INDEX = "idx_admission_sync_events_turn"
EVENTS = 6000
HIGHEST_EVENT_TURN = 190 + EVENTS // 50


class _Connection:
    """The allocator calls connection.execute(sql).fetchone() and reads a mapping."""

    def __init__(self, cursor):
        self.cursor = cursor
        self.statements = []

    def execute(self, sql):
        self.statements.append(sql)
        self.cursor.execute(sql)
        return self.cursor


def _next_turn(cursor):
    connection = _Connection(cursor)
    turn = OperationalSessionService._allocate_next_central_turn_id(connection)
    return turn, connection.statements[0]


def _plan(cursor, sql):
    cursor.execute("EXPLAIN (COSTS OFF) " + sql)
    return "\n".join(row["QUERY PLAN"] for row in cursor.fetchall())


@pytest.fixture
def cursor(server):
    with (
        closing(psycopg2.connect(server)) as connection,
        connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor,
    ):
        cursor.execute(
            """
            CREATE TABLE public.admission_operational_sessions (turn_id bigint);
            CREATE TABLE public.admission_operational_turn_intervals (turn_id bigint);
            CREATE TABLE public.admission_attention_projection (turn_id bigint);
            CREATE TABLE public.admission_sync_events (
                sequence bigserial PRIMARY KEY, turn_id bigint, payload_json jsonb
            );
            """
        )
        yield cursor
        # Nothing is committed: each test starts from an empty database.
        connection.rollback()


def test_turn_index_is_idempotent_and_used_without_changing_the_next_turn(cursor):
    migration = MIGRATION.read_text(encoding="utf8")
    cursor.execute(
        f"""
        INSERT INTO public.admission_operational_sessions VALUES (200);
        INSERT INTO public.admission_operational_turn_intervals VALUES (201), (NULL);
        INSERT INTO public.admission_attention_projection VALUES (202);
        INSERT INTO public.admission_sync_events (turn_id, payload_json)
        SELECT CASE WHEN n % 13 = 0 THEN NULL ELSE 190 + n / 50 END,
               jsonb_build_object('relleno', repeat(md5(n::text), 20))
        FROM generate_series(1, {EVENTS}) n;
        ANALYZE public.admission_sync_events;
        """
    )
    before, statement = _next_turn(cursor)
    assert before == HIGHEST_EVENT_TURN + 1
    former_plan = _plan(cursor, statement)
    assert "Seq Scan on admission_sync_events" in former_plan
    assert INDEX not in former_plan

    for _ in range(2):
        cursor.execute(migration)
    cursor.execute("ANALYZE public.admission_sync_events")

    after, _statement = _next_turn(cursor)
    assert after == before
    plan = _plan(cursor, statement)
    assert INDEX in plan
    assert "Seq Scan on admission_sync_events" not in plan

    # A turn that only another table knows still wins, and so does a newer event.
    cursor.execute("INSERT INTO public.admission_attention_projection VALUES (900)")
    assert _next_turn(cursor)[0] == 901
    cursor.execute(
        "INSERT INTO public.admission_sync_events (turn_id, payload_json)"
        " VALUES (950, '{}'::jsonb)"
    )
    assert _next_turn(cursor)[0] == 951


def test_turn_index_keeps_the_first_turn_when_there_are_no_events(cursor):
    cursor.execute(MIGRATION.read_text(encoding="utf8"))
    assert _next_turn(cursor)[0] == 1
    cursor.execute("INSERT INTO public.admission_sync_events (turn_id) VALUES (NULL)")
    assert _next_turn(cursor)[0] == 1
