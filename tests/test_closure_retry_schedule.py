"""A closure that can never be recovered must not be queried every 30 seconds."""

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import CALCULOS_QT as app
import billing_closure_recovery as recovery
from billing_closure_recovery import ClosureRetrySchedule


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def test_delay_doubles_up_to_the_limit_and_resets_after_success():
    clock = Clock()
    retries = ClosureRetrySchedule(clock)
    delays = []
    for _ in range(8):
        assert retries.ready("source", 1)
        retries.failed("source", 1)
        start = clock.now
        while not retries.ready("source", 1):
            clock.now += 30
        delays.append(clock.now - start)
    assert delays == [60, 120, 240, 480, 960, 1800, 1800, 1800]
    retries.failed("source", 1)
    assert retries.ready("source", 2)
    retries.succeeded("source", 1)
    assert retries.ready("source", 1)


def _workspace(monkeypatch, capture):
    clock = Clock()
    monkeypatch.setattr(app, "db_connect", MagicMock())
    monkeypatch.setattr(app, "write_runtime_log", Mock())
    monkeypatch.setattr(app, "capture_shift_closure_snapshot", capture)
    monkeypatch.setattr(
        recovery,
        "pending_central_closures",
        lambda con: [
            {"turn": 1, "needs_snapshot": True},
            {"turn": 2, "needs_snapshot": True},
        ],
    )
    monkeypatch.setattr(
        recovery,
        "closure_from_interval",
        lambda row: SimpleNamespace(source_instance_id="source", turn_id=row["turn"]),
    )
    reads = Mock(return_value=[])
    monkeypatch.setattr(recovery, "closed_turn_attentions", reads)
    workspace = SimpleNamespace(_closure_retries=ClosureRetrySchedule(clock))
    return workspace, clock, reads


def test_one_hour_of_timer_ticks_limits_the_failing_closure(monkeypatch):
    attempts = []

    def capture(event, rows):
        attempts.append(event.turn_id)
        if event.turn_id == 1:
            raise RuntimeError("missing central capture")
        return {"snapshot_created": False}

    workspace, clock, reads = _workspace(monkeypatch, capture)
    for _ in range(120):
        result = app.EmergencyWorkspacePage._prepare_committed_closures(workspace)
        assert ("source", 2, False) in result
        clock.now += 30
    assert attempts.count(1) == 6
    assert attempts.count(2) == 120
    assert reads.call_count == 126


def test_a_closure_that_recovers_later_is_still_delivered(monkeypatch):
    available = []

    def capture(event, rows):
        if event.turn_id == 1 and not available:
            raise RuntimeError("missing central capture")
        return {"snapshot_created": True}

    workspace, clock, _reads = _workspace(monkeypatch, capture)
    prepare = app.EmergencyWorkspacePage._prepare_committed_closures
    assert prepare(workspace) == [("source", 2, True)]
    available.append(True)
    assert prepare(workspace) == [("source", 2, True)]
    clock.now += 60
    assert prepare(workspace) == [("source", 1, True), ("source", 2, True)]
