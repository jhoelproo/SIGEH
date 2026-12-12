"""One statement per refresh returns what the query itself returns, in its order."""

from contextlib import closing

import psycopg2
import psycopg2.extras
import pytest

from query_snapshot_cache import QuerySnapshotCache
from tests.test_billing_consistency_postgres import server as server

ROWS = 300
# The order comes from a hash, so it never matches the order the rows were stored in.
QUERIES = [
    ("SELECT id,label,born FROM queue ORDER BY md5(id::text) DESC", ()),
    ("SELECT id,label,born FROM queue ORDER BY md5(id::text) LIMIT %s OFFSET %s", (101, 100)),
    ("SELECT id,label,born FROM queue ORDER BY md5(id::text) LIMIT %s OFFSET %s", (101, 250)),
    (
        """WITH recent AS (SELECT id FROM queue WHERE id %% 3 = %s)
           SELECT q.label,q.id,q.amount,q.note
           FROM queue q JOIN recent USING (id)
           WHERE q.label LIKE 'P%%'
           ORDER BY q.amount DESC, md5(q.id::text) LIMIT 50""",
        (1,),
    ),
    ("SELECT id,label FROM queue WHERE id < %s ORDER BY id", (0,)),
]


@pytest.fixture
def queue(server):
    with closing(psycopg2.connect(server)) as connection, connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                DROP TABLE IF EXISTS queue;
                CREATE TABLE queue (
                    id bigint PRIMARY KEY, label text, born timestamptz,
                    amount numeric(12,2), note text
                );
                INSERT INTO queue
                SELECT n, 'PACIENTE ' || n, TIMESTAMPTZ '2026-09-07 08:00-04' + n * INTERVAL '7 min',
                       (n % 17) * 1.25, CASE WHEN n % 5 = 0 THEN NULL ELSE 'nota ' || n END
                FROM generate_series(1, {ROWS}) n;
                """
            )

    def change(sql, params=()):
        with closing(psycopg2.connect(server)) as connection, connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, params)

    return change


class Reader:
    def __init__(self, dsn, cursor_factory):
        self.dsn = dsn
        self.cursor_factory = cursor_factory
        self.statements = []
        self.rows_received = []

    def fetch_all(self, sql, params=(), **_options):
        self.statements.append(sql)
        with (
            closing(psycopg2.connect(self.dsn)) as connection,
            connection.cursor(cursor_factory=self.cursor_factory) as cursor,
        ):
            cursor.execute(sql, params)
            rows = cursor.fetchall()
        self.rows_received.append(len(rows))
        return rows, {"connection_ms": 0.0, "query_ms": 0.0, "elapsed_ms": 0.0}

    def direct(self, sql, params):
        """The query as SIGEH maps it: one plain mapping per row, columns in order."""
        with (
            closing(psycopg2.connect(self.dsn)) as connection,
            connection.cursor(cursor_factory=self.cursor_factory) as cursor,
        ):
            cursor.execute(sql, params)
            return [dict(row) for row in cursor.fetchall()]


FACTORIES = [psycopg2.extras.DictCursor, psycopg2.extras.RealDictCursor]


@pytest.mark.parametrize("cursor_factory", FACTORIES)
@pytest.mark.parametrize(("sql", "params"), QUERIES)
def test_snapshot_equals_the_direct_query_before_and_after_changes(
    server, queue, cursor_factory, sql, params
):
    reader = Reader(server, cursor_factory)
    cache = QuerySnapshotCache()

    def same_as_direct():
        expected = reader.direct(sql, params)
        rows, _timings = cache.fetch(reader.fetch_all, sql, params)
        assert [list(row.items()) for row in rows] == [
            list(row.items()) for row in expected
        ]
        return expected

    first = same_as_direct()
    assert same_as_direct() == first
    # The unchanged refresh brought the fingerprint alone.
    assert reader.rows_received[-1] == 1

    queue("UPDATE queue SET label = 'PX ' || id, amount = amount + 1 WHERE id %% 2 = 0")
    queue("DELETE FROM queue WHERE id %% 7 = 0")
    queue("INSERT INTO queue (id,label,born,amount) VALUES (9001,'PACIENTE NUEVO',NOW(),99)")
    same_as_direct()

    queue("DELETE FROM queue")
    assert same_as_direct() == []
    assert same_as_direct() == []

    # One statement per refresh, changed or not.
    assert len(reader.statements) == 5
    assert all(statement.count(sql) == 1 for statement in reader.statements)


def test_a_sort_only_change_reorders_the_snapshot(server, queue):
    sql = "SELECT id FROM queue ORDER BY born DESC, id LIMIT 5"
    reader = Reader(server, psycopg2.extras.DictCursor)
    cache = QuerySnapshotCache()
    assert [row["id"] for row in cache.fetch(reader.fetch_all, sql)[0]] == [
        300, 299, 298, 297, 296,
    ]
    queue("UPDATE queue SET born = born + INTERVAL '1 year' WHERE id IN (7, 3)")
    queue("UPDATE queue SET born = born + INTERVAL '1 hour' WHERE id = 3")
    assert [row["id"] for row in cache.fetch(reader.fetch_all, sql)[0]] == [
        3, 7, 300, 299, 298,
    ]


def test_the_query_runs_once_per_refresh(server, queue):
    """Counted by PostgreSQL itself: every execution of the query advances a sequence."""
    queue("CREATE SEQUENCE IF NOT EXISTS executions")
    queue("ALTER SEQUENCE executions RESTART")
    sql = (
        "SELECT q.id, tick.n FROM queue q"
        " CROSS JOIN (SELECT nextval('executions') AS n) tick"
        " WHERE q.id <= %s ORDER BY q.id DESC"
    )
    reader = Reader(server, psycopg2.extras.DictCursor)
    cache = QuerySnapshotCache()
    first, _ = cache.fetch(reader.fetch_all, sql, (3,))
    assert [(row["id"], row["n"]) for row in first] == [(3, 1), (2, 1), (1, 1)]
    second, _ = cache.fetch(reader.fetch_all, sql, (3,))
    assert [(row["id"], row["n"]) for row in second] == [(3, 2), (2, 2), (1, 2)]
