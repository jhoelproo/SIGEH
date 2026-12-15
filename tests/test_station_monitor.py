import pytest
import test_billing_consistency_postgres as pg

import station_monitor as monitor
from station_metrics import Measurements

server = pg.server


def test_metrics_limit_and_failures():
    times = Measurements()
    assert times.snapshot() == {}
    for n in range(100):
        times.record("pdf", n)
    assert times.snapshot()["pdf"] == {"samples": 64, "p95": 96}
    with pytest.raises(ValueError):
        times.record("paciente", 5)
    with pytest.raises(ValueError):
        times.record("pdf", -1)


def test_heartbeat_is_throttled_and_optional(monkeypatch):
    calls = []

    def offline():
        calls.append(1)
        raise OSError

    worker = monitor.Reporter()
    for now in [0, 1, 119, 120, 121]:
        worker.publish(offline, lambda: ("id", "test"), 5, now=now)
    assert len(calls) == 2


def test_stations_postgres(server, monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    def connect():
        return pg.Connection(server)

    with connect() as db:
        db.execute(
            "CREATE TABLE active_sessions(device_id TEXT,device_name TEXT,last_seen TEXT)"
        )
        db.execute(
            "INSERT INTO active_sessions VALUES('old','OLD','2025-01-01 00:00:00')"
        )
    worker = monitor.Reporter()
    worker.publish(connect, lambda: ("id", "NEW"), 20, now=0)
    worker.publish(connect, lambda: ("id", "NEW"), 32, now=120)
    rows = monitor.list_stations(connect)
    assert len(rows) == 2
    current, legacy = sorted(rows, key=lambda row: row["name"])
    assert current["latency"] == 32 and current["recent"]
    assert current["version"] and current["channel"] == "stable"
    assert legacy["version"] is None
    with pytest.raises(RuntimeError), connect() as db:
        db.execute("DELETE FROM public.sigeh_station_status")
        raise RuntimeError
    assert len(monitor.list_stations(connect)) == 2
