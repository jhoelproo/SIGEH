"""Query snapshots must preserve edits, permissions, order and failure semantics."""

from copy import deepcopy
import hashlib
import json

import pytest

from query_snapshot_cache import QuerySnapshotCache

SQL = "SELECT attention_id,patient_name FROM queue WHERE owner=%s ORDER BY attention_id"
TIMINGS = {"connection_ms": 1.0, "query_ms": 2.0, "elapsed_ms": 3.0}


def fingerprint_of(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def answer_for(rows, known):
    """What the single statement returns: rows only when the fingerprint differs."""
    fingerprint = fingerprint_of(rows)
    if not rows or fingerprint == known:
        return [{"snapshot_position": None, "snapshot_fingerprint": fingerprint}]
    return [
        {
            **row,
            "snapshot_position": position,
            "snapshot_fingerprint": fingerprint if position == 1 else None,
        }
        for position, row in enumerate(deepcopy(rows), start=1)
    ]


class Reader:
    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.calls = []
        self.downloads = 0
        self.fail = False

    def fetch_all(self, sql, params=(), **options):
        self.calls.append((sql, params, options))
        if self.fail:
            raise RuntimeError("Unavailable")
        answer = answer_for(self.rows, params[-1])
        self.downloads += answer[0]["snapshot_position"] is not None
        return answer, dict(TIMINGS)


def test_unchanged_queue_downloads_details_only_once_and_returns_independent_rows():
    reader = Reader([{"attention_id": 1, "patient_name": "SYNTHETIC"}])
    cache = QuerySnapshotCache()
    rows, _ = cache.fetch(reader.fetch_all, SQL, ("owner",), operation="queue")
    rows[0]["patient_name"] = "LOCAL MUTATION"
    refreshed, _ = cache.fetch(reader.fetch_all, SQL, ("owner",), operation="queue")
    assert refreshed == reader.rows
    assert reader.downloads == 1


@pytest.mark.parametrize(
    "changed", [[], [{"attention_id": 2}], [{"attention_id": 1, "nss": "001"}]]
)
def test_changed_queue_and_empty_transitions_download_fresh_details(changed):
    reader = Reader([{"attention_id": 1}])
    cache = QuerySnapshotCache()
    cache.fetch(reader.fetch_all, SQL, ("owner",))
    reader.rows = changed
    assert cache.fetch(reader.fetch_all, SQL, ("owner",))[0] == changed
    assert cache.fetch(reader.fetch_all, SQL, ("owner",))[0] == changed
    assert reader.downloads == 1 + bool(changed)


def test_every_refresh_runs_the_query_exactly_once_even_when_the_queue_changed():
    reader = Reader([{"attention_id": 1}])
    cache = QuerySnapshotCache()
    for rows in ([{"attention_id": 1}], [{"attention_id": 2}], [], [{"attention_id": 3}]):
        reader.rows = rows
        assert cache.fetch(reader.fetch_all, SQL, ("owner",))[0] == rows
    assert len(reader.calls) == 4
    assert all(call[0].count(SQL) == 1 for call in reader.calls)


def test_empty_snapshot_is_cached():
    reader = Reader()
    cache = QuerySnapshotCache()
    for _ in range(3):
        assert cache.fetch(reader.fetch_all, SQL, ("owner",))[0] == []
    assert reader.downloads == 0
    empty = fingerprint_of([])
    assert [call[1][-1] for call in reader.calls] == ["", empty, empty]


def test_different_parameters_query_or_explicit_clear_never_reuse_a_snapshot():
    reader = Reader([{"attention_id": 1}])
    cache = QuerySnapshotCache()
    cache.fetch(reader.fetch_all, SQL, ("a",))
    cache.fetch(reader.fetch_all, SQL, ("b",))
    cache.fetch(reader.fetch_all, SQL + " LIMIT 1", ("b",))
    cache.clear()
    cache.fetch(reader.fetch_all, SQL + " LIMIT 1", ("b",))
    assert reader.downloads == 4
    assert [call[1][-1] for call in reader.calls] == ["", "", "", ""]


def test_reordering_invalidates_snapshot():
    reader = Reader([{"attention_id": 1}, {"attention_id": 2}])
    cache = QuerySnapshotCache()
    cache.fetch(reader.fetch_all, SQL, ("owner",))
    reader.rows.reverse()
    assert cache.fetch(reader.fetch_all, SQL, ("owner",))[0] == reader.rows
    assert reader.downloads == 2


def test_failures_propagate_and_do_not_replace_the_previous_snapshot():
    reader = Reader([{"attention_id": 1}])
    cache = QuerySnapshotCache()
    cache.fetch(reader.fetch_all, SQL, ("owner",))
    reader.rows = [{"attention_id": 2}]
    reader.fail = True
    with pytest.raises(RuntimeError, match="Unavailable"):
        cache.fetch(reader.fetch_all, SQL, ("owner",))
    reader.fail = False
    assert cache.fetch(reader.fetch_all, SQL, ("owner",))[0] == reader.rows


def test_statement_preserves_bound_parameters_and_query_options():
    reader = Reader()
    cache = QuerySnapshotCache()
    params = ("O'Brien",)
    options = {
        "operation": "queue",
        "sql_stage": "ELIGIBILITY_QUERY",
        "current_user": {"role": "admin"},
    }
    cache.fetch(reader.fetch_all, SQL, params, **options)
    statement = reader.calls[0][0]
    assert "O'Brien" not in statement
    assert statement.count("%s") == len(params) + 1
    assert statement.index(SQL) < statement.rindex("%s")
    assert reader.calls[0][1:] == (params + ("",), options)


def test_returned_rows_hold_only_the_columns_of_the_query_in_their_order():
    reader = Reader([{"b": 2, "a": 1}, {"b": 4, "a": 3}])
    rows, _ = QuerySnapshotCache().fetch(reader.fetch_all, SQL, ("owner",))
    assert [list(row.items()) for row in rows] == [
        [("b", 2), ("a", 1)],
        [("b", 4), ("a", 3)],
    ]


FIRST = [{"attention_id": 1}]
SAME = fingerprint_of(FIRST)


@pytest.mark.parametrize(
    "answer",
    [
        [],
        [{}],
        [{"snapshot_position": None, "snapshot_fingerprint": None}],
        [{"snapshot_position": None, "snapshot_fingerprint": ""}],
        [{"snapshot_position": 1, "snapshot_fingerprint": None, "attention_id": 9}],
        # Rows although the fingerprint did not change.
        [{"snapshot_position": 1, "snapshot_fingerprint": SAME, "attention_id": 9}],
        [
            {"snapshot_position": None, "snapshot_fingerprint": SAME},
            {"snapshot_position": None, "snapshot_fingerprint": None},
        ],
        # A changed fingerprint with a missing, repeated or misplaced row.
        [{"snapshot_position": 2, "snapshot_fingerprint": "NEW", "attention_id": 9}],
        [
            {"snapshot_position": 1, "snapshot_fingerprint": "NEW", "attention_id": 9},
            {"snapshot_position": 3, "snapshot_fingerprint": None, "attention_id": 8},
        ],
        [
            {"snapshot_position": 1, "snapshot_fingerprint": "NEW", "attention_id": 9},
            {"snapshot_position": 1, "snapshot_fingerprint": None, "attention_id": 8},
        ],
        [
            {"snapshot_position": 1, "snapshot_fingerprint": "NEW", "attention_id": 9},
            {"snapshot_position": None, "snapshot_fingerprint": None},
        ],
    ],
)
def test_invalid_answer_is_refused_and_never_replaces_the_snapshot(answer):
    reader = Reader(FIRST)
    cache = QuerySnapshotCache()
    assert cache.fetch(reader.fetch_all, SQL, ("owner",))[0] == FIRST
    with pytest.raises(ValueError):
        cache.fetch(lambda *_args, **_options: (answer, {}), SQL, ("owner",))
    assert cache.fetch(reader.fetch_all, SQL, ("owner",))[0] == FIRST
    assert reader.downloads == 1


def test_timings_are_those_of_the_single_query_changed_or_not():
    reader = Reader([{"attention_id": 1}])
    cache = QuerySnapshotCache()
    assert cache.fetch(reader.fetch_all, SQL, ("owner",))[1] == TIMINGS
    assert cache.fetch(reader.fetch_all, SQL, ("owner",))[1] == TIMINGS
