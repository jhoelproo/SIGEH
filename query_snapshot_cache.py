"""Reuse a bounded query result while its centrally computed fingerprint matches."""

from copy import deepcopy
from threading import RLock
from typing import Any, Callable

from psycopg2.sql import SQL

QueryResult = tuple[list[Any], dict[str, float]]

FINGERPRINT = "snapshot_fingerprint"
POSITION = "snapshot_position"

# One statement runs the query once, fingerprints what it produced and sends the
# rows back only when the caller's fingerprint is out of date. The rows are
# numbered as the query hands them over, before anything else touches them, so
# the query's own ORDER BY decides the numbers and the numbers decide the order
# of the answer. An unchanged or empty result is a single row without a position.
_SNAPSHOT_SQL = SQL(
    "WITH sigeh_queue AS MATERIALIZED ("
    "SELECT sigeh_rows.*, ROW_NUMBER() OVER () AS snapshot_position "
    "FROM ({query}) AS sigeh_rows"
    "), sigeh_print AS ("
    "SELECT md5(COALESCE(jsonb_agg(sigeh_queue ORDER BY snapshot_position),"
    "'[]'::jsonb)::text) AS snapshot_fingerprint FROM sigeh_queue"
    ") SELECT sigeh_queue.*, "
    "CASE WHEN COALESCE(sigeh_queue.snapshot_position,1)=1 "
    "THEN sigeh_print.snapshot_fingerprint END AS snapshot_fingerprint "
    "FROM sigeh_print LEFT JOIN sigeh_queue "
    "ON sigeh_print.snapshot_fingerprint IS DISTINCT FROM %s "
    "ORDER BY sigeh_queue.snapshot_position"
)


class QuerySnapshotCache:
    """Keep one result in RAM; every refresh still runs the authoritative query."""

    def __init__(self):
        self._lock = RLock()
        self._identity: tuple | None = None
        self._fingerprint: str | None = None
        self._rows: list[Any] = []

    def clear(self):
        with self._lock:
            self._identity = None
            self._fingerprint = None
            self._rows = []

    def fetch(
        self, fetch_all: Callable[..., QueryResult], sql: str, params=(), **options
    ) -> QueryResult:
        with self._lock:
            return self._fetch(fetch_all, sql, tuple(params), options)

    def _fetch(self, fetch_all, sql, params, options) -> QueryResult:
        identity = (sql, params)
        known = self._fingerprint if identity == self._identity else None
        statement = _SNAPSHOT_SQL.format(query=SQL(sql)).as_string(None)
        answer, timings = fetch_all(statement, params + (known or "",), **options)
        fingerprint = self._read_fingerprint(answer)
        if fingerprint == known:
            self._require_no_rows(answer)
        else:
            self._rows = self._read_rows(answer)
            self._identity = identity
            self._fingerprint = fingerprint
        return deepcopy(self._rows), timings

    @staticmethod
    def _read_fingerprint(answer) -> str:
        if not answer:
            raise ValueError("La comprobación central no devolvió una huella única.")
        fingerprint = answer[0].get(FINGERPRINT)
        if not isinstance(fingerprint, str) or not fingerprint:
            raise ValueError("La comprobación central devolvió una huella inválida.")
        return fingerprint

    @staticmethod
    def _require_no_rows(answer) -> None:
        if len(answer) != 1 or answer[0].get(POSITION) is not None:
            raise ValueError("La comprobación central devolvió filas sin cambio de huella.")

    @staticmethod
    def _read_rows(answer) -> list[dict]:
        """The query's own columns, in the query's own order."""
        if len(answer) == 1 and answer[0].get(POSITION) is None:
            return []
        rows = []
        for expected, row in enumerate(answer, start=1):
            if row.get(POSITION) != expected:
                raise ValueError("La comprobación central devolvió filas incompletas.")
            rows.append(
                {
                    column: row[column]
                    for column in row.keys()
                    if column not in (FINGERPRINT, POSITION)
                }
            )
        return rows
