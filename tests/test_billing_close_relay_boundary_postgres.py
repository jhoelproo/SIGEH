"""A receipt at the relay boundary counts in exactly one closure (audit H1, v1.3.18).

Synthetic data on the disposable PostgreSQL fixture; never production.
created_at uses the station-clock format written by save_receipt_with_items.
"""

import json
from concurrent.futures import ThreadPoolExecutor, wait
from uuid import uuid4

from billing_close_store import load_close_snapshot
from tests import test_billing_consistency_postgres as pg
from tests.test_billing_close_store_postgres import close_database, commit_handoff

server = pg.server


def insert_receipt(con, receipt_id, created_at):
    con.execute(
        "INSERT INTO recibos(id,numero,created_at,total) VALUES(%s,%s,%s,100)",
        (receipt_id, receipt_id, created_at),
    )


def relay_turn_12_to_13(con):
    con.execute(
        """INSERT INTO admission_operational_turn_intervals VALUES
           ('test',3,12,'2026-09-25T08:00:00-04','2026-09-26T08:00:00-04',NULL)"""
    )
    details = {
        "status": "COMMITTED",
        "request": {
            "operational_source_id": pg.SOURCE,
            "transition_type": "PRIMARY_USER_HANDOFF",
        },
        "result": {"old_turn_id": 12, "new_turn_id": 13},
    }
    con.execute(
        """INSERT INTO admission_operational_audit
           (operational_session_id,event_type,details_json,transition_id)
           VALUES('test','TURN_HANDOFF_TRANSITION',%s::jsonb,%s)""",
        (json.dumps(details), str(uuid4())),
    )


def closures_after_next_relay(close_database):
    with close_database() as con:
        relay_turn_12_to_13(con)
        turn_11 = load_close_snapshot(con, pg.SOURCE, 11)["receipt_ids"]
        turn_12 = load_close_snapshot(con, pg.SOURCE, 12)["receipt_ids"]
    return turn_11, turn_12


def assert_counted_once(receipt_id, close_database):
    turn_11, turn_12 = closures_after_next_relay(close_database)
    appearances = [receipt_id in turn_11, receipt_id in turn_12].count(True)
    assert appearances == 1, f"turno 11={turn_11} turno 12={turn_12}"


def relay_from_primary(close_database):
    with close_database() as primary:
        commit_handoff(primary, str(uuid4()))


def test_control_receipt_committed_before_relay_counts_in_closing_turn(close_database):
    with close_database() as station:
        insert_receipt(station, 900, "2026-09-25 07:59:00")
    relay_from_primary(close_database)
    assert_counted_once("900", close_database)


def test_control_receipt_after_relay_counts_in_next_turn(close_database):
    relay_from_primary(close_database)
    with close_database() as station:
        insert_receipt(station, 903, "2026-09-25 08:01:00")
    assert_counted_once("903", close_database)


def test_h1_receipt_in_flight_during_relay_counts_in_one_closure(close_database):
    station_b = close_database()
    try:
        insert_receipt(station_b, 901, "2026-09-25 07:59:59")
        with ThreadPoolExecutor(max_workers=1) as pool:
            relay = pool.submit(relay_from_primary, close_database)
            wait((relay,), timeout=2)
            station_b.raw.commit()
            relay.result(timeout=30)
    finally:
        station_b.raw.close()
    assert_counted_once("901", close_database)


def test_h1_receipt_from_station_with_slow_clock_counts_in_one_closure(close_database):
    relay_from_primary(close_database)
    with close_database() as station_b:
        insert_receipt(station_b, 902, "2026-09-25 07:58:30")
    assert_counted_once("902", close_database)


def test_receipt_already_closed_is_not_carried_again(close_database):
    with close_database() as station:
        insert_receipt(station, 904, "2026-09-24 09:00:00")
    relay_from_primary(close_database)
    turn_11, turn_12 = closures_after_next_relay(close_database)
    assert ("904" in turn_11, "904" in turn_12) == (True, False)


def test_receipt_before_reporting_policy_is_not_carried(close_database):
    relay_from_primary(close_database)
    with close_database() as station:
        insert_receipt(station, 905, "2026-09-21 09:00:00")
    turn_11, turn_12 = closures_after_next_relay(close_database)
    assert "905" not in turn_11 + turn_12
