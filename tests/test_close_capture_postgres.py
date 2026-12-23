"""The capture that replaces the one of 1.3.29 stores the same closures, faster."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
from uuid import UUID

import pytest

import CALCULOS_QT as app
import billing_close_store
from billing_close_store import (
    CAPTURE_FUNCTION,
    CAPTURE_SQL,
    SLOW_CAPTURE_MARK,
    replace_slow_capture,
)
import pediatric_schema
from tests import test_billing_close_store_postgres as store
from tests import test_billing_consistency_postgres as pg
from tests import test_pediatric_area_postgres as area

server = pg.server
close_database = store.close_database
central = area.central

OLD_CAPTURE = (Path(__file__).parent / "fixtures/close_capture_1_3_29.sql").read_text(
    encoding="utf-8"
)
START = datetime(2026, 9, 25, 8, tzinfo=timezone(-timedelta(hours=4)))
SHIFT = timedelta(hours=12)
TURNS = 9


def insert(con, table, rows):
    con.execute(
        f"INSERT INTO {table}({','.join(rows[0])}) "
        f"SELECT {','.join(rows[0])} FROM jsonb_populate_recordset(NULL::{table},%s::jsonb)",
        (json.dumps(rows, default=str),),
    )


def attentions(rng, identity, start):
    return {
        "attention_id": identity,
        "source_instance_id": "LEGACY",
        "global_attention_id": UUID(int=identity) if rng.random() < 0.9 else None,
        "operational_source_id": pg.SOURCE,
        "turn_id": 100 + (start - START) // SHIFT,
        "created_at_effective_utc": start + rng.random() * SHIFT,
        "canonical_ars": rng.choice(["FUTURO", "HUMANO", "SENASA SUBSIDIADO"]),
        "service_type": rng.choice(["EMERGENCIA"] * 9 + ["CONSULTA"]),
        "coverage_status": rng.choice(["ASEGURADO"] * 9 + ["SIN_SEGURO_DECLARADO"]),
        "source_status": rng.choice(["ACTIVA"] * 9 + ["ANULADA"]),
        "is_deleted": rng.random() < 0.05,
    }


def receipt(rng, identity, stamp, known):
    link = rng.choice(known)
    kind = rng.choice(["global", "global", "legacy", "none"])
    return {
        "id": identity,
        "created_at": stamp.strftime("%Y-%m-%d %H:%M:%S%z"),
        "fecha": stamp.strftime("%Y-%m-%d"),
        "ars": link["canonical_ars"],
        "total": rng.randrange(100, 9000),
        "numero_autorizacion": rng.choice(["", "123456"]),
        "autorizacion_at": "",
        "is_deleted": int(rng.random() < 0.05),
        "estado_documento": rng.choice(["PRELIMINAR"] * 9 + ["ANULADO"]),
        "estado_facturacion": rng.choice(["PENDIENTE", "FACTURADO"]),
        "admission_global_attention_id": link["global_attention_id"]
        if kind == "global"
        else None,
        "admission_atencion_id": link["attention_id"] if kind == "legacy" else None,
        "admission_source_instance_id": None,
        "area": rng.choice(["GENERAL"] * 9 + ["PEDIATRIA"]),
    }


def hand_off(con, turn, start, transition):
    con.execute(
        "INSERT INTO admission_operational_turn_intervals VALUES('test',%s,%s,%s,%s,NULL)",
        (turn, turn, start, start + SHIFT),
    )
    details = {
        "status": "COMMITTED",
        "request": {
            "operational_source_id": pg.SOURCE,
            "transition_type": "PRIMARY_USER_HANDOFF",
        },
        "result": {"old_turn_id": turn, "new_turn_id": turn + 1},
    }
    con.execute(
        """INSERT INTO admission_operational_audit
           (operational_session_id,event_type,details_json,transition_id)
           VALUES('test','TURN_HANDOFF_TRANSITION',%s::jsonb,%s)""",
        (json.dumps(details), transition),
    )


def closures(con, capture, seed):
    """Nine turns; in each, some receipts arrive dated up to five days before."""
    rng = random.Random(seed)
    con.execute(
        "TRUNCATE billing_close_snapshots,recibos,receipt_self_pay,"
        "admission_attention_projection,admission_operational_audit,"
        "admission_operational_turn_intervals"
    )
    con.execute(capture)
    known, identity = [], 0
    for turn in range(TURNS):
        start = START + turn * SHIFT
        known += [attentions(rng, len(known) + n + 1, start) for n in range(15)]
        insert(con, "admission_attention_projection", known[-15:])
        stamps = [start + rng.random() * SHIFT for _ in range(14)]
        stamps += [start - rng.random() * timedelta(days=5) for _ in range(6)]
        rows = [receipt(rng, identity + n + 1, at, known) for n, at in enumerate(stamps)]
        identity += len(rows)
        insert(con, "recibos", rows)
        paid = rng.sample(rows, 2)
        insert(
            con,
            "receipt_self_pay",
            [
                {
                    "receipt_id": row["id"],
                    "coverage": "EXTRANJERO",
                    "payment_status": "PAGADO",
                    "recorded_by": "actor",
                    "tariff_ars": "SENASA CONTRIBUTIVO",
                    "updated_at": start,
                    "paid_at": start + rng.uniform(-1, 1) * SHIFT,
                    "exemption_reason": "",
                }
                for row in paid
            ],
        )
        hand_off(con, 100 + turn, start, str(UUID(int=seed * 1000 + turn + 1)))
    stored = con.execute(
        "SELECT turn_id,closed_at,dataset FROM billing_close_snapshots ORDER BY turn_id"
    ).fetchall()
    for row in stored:
        for rows in (row["dataset"]["receipts"], row["dataset"]["admissions"]):
            rows.sort(key=lambda item: str(item["id"]))
    return stored


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_closure_keeps_the_same_content(close_database, seed):
    with close_database() as con:
        before = closures(con, OLD_CAPTURE, seed)
        after = closures(con, CAPTURE_SQL, seed)
    assert len(before) == TURNS
    assert after == before
    carried = [
        sum(row["carried_over"] for row in stored["dataset"]["receipts"])
        for stored in before
    ]
    assert sum(carried) >= TURNS


def test_a_stored_closure_is_not_reopened_for_each_receipt(close_database):
    def readings(capture):
        with close_database() as con:
            closures(con, capture, 1)
        # A new connection: the server adds up the reads of the previous ones.
        with close_database() as con:
            start = START + TURNS * SHIFT
            hand_off(con, 100 + TURNS, start, str(UUID(int=9)))
            return con.execute(
                """SELECT seq_scan+COALESCE(idx_scan,0) AS n
                   FROM pg_stat_xact_user_tables
                   WHERE relname='billing_close_snapshots'"""
            ).fetchone()["n"]

    assert readings(OLD_CAPTURE) > 50
    assert readings(CAPTURE_SQL) <= 5


def captures(con):
    return {
        row[0]: row[1]
        for row in con.execute(
            """SELECT n.nspname,p.prosrc FROM pg_proc p
               JOIN pg_namespace n ON n.oid=p.pronamespace WHERE p.proname=%s""",
            (CAPTURE_FUNCTION,),
        ).fetchall()
    }


def test_stations_that_start_together_update_an_existing_server(central):
    with central() as con:
        expected = captures(con)
        con.executescript(OLD_CAPTURE)
        pediatric_schema.copy_area_function(con, CAPTURE_FUNCTION)
        slow = captures(con)
    assert set(slow) == {"public", "sigeh_pediatria"}
    assert all(SLOW_CAPTURE_MARK in text for text in slow.values())
    with ThreadPoolExecutor(max_workers=4) as stations:
        list(stations.map(lambda _: app.prepare_database_schema(), range(4)))
    with central() as con:
        assert captures(con) == expected
        assert not any(SLOW_CAPTURE_MARK in text for text in expected.values())
        assert replace_slow_capture(con) is False
        # A station still on 1.3.29 finds the area complete and installs nothing.
        assert pediatric_schema.is_current(con)


def test_closures_go_on_when_the_pediatrics_area_cannot_be_installed(
    central, monkeypatch
):
    """The update from 1.3.28, where receipts do not have an area yet."""
    area_line = "     AND r.area<>'PEDIATRIA' -- pediatric_schema replaces this line in its copy.\n"
    assert OLD_CAPTURE.count(area_line) == 1
    with central() as con:
        con.executescript(
            "DROP SCHEMA sigeh_pediatria CASCADE; ALTER TABLE recibos DROP COLUMN area;"
            + OLD_CAPTURE.replace(area_line, "")
        )
    with monkeypatch.context() as patch:
        patch.setattr(pediatric_schema, "install", lambda con: 1 / 0)
        app.prepare_database_schema()
    with central() as con:
        assert not pediatric_schema.is_current(con)
        assert SLOW_CAPTURE_MARK not in captures(con)["public"]
        session, start = str(UUID(int=3)), area.day_start() - timedelta(days=1)
        con.execute(
            "INSERT INTO sigeh_product_state VALUES(1,'SIGEH','t',gen_random_uuid(),"
            "'COMPLETED',NOW(),NULL,NOW()) ON CONFLICT DO NOTHING"
        )
        con.execute(
            "UPDATE billing_reporting_policy SET enabled_at='2026-01-01',baseline_at='2026-01-01'"
        )
        con.execute(
            """INSERT INTO admission_operational_sessions(
                 operational_session_id,active_username,primary_device_id,
                 primary_login_session_id,turn_id,operational_source_id)
               VALUES(%s,'g','A','L',900,%s)""",
            (session, area.GENERAL_SOURCE),
        )
        con.execute(
            """INSERT INTO admission_operational_turn_intervals(
                 operational_session_id,generation,turn_id,active_username,started_at,ended_at)
               VALUES(%s,1,900,'g',%s,%s)""",
            (session, start, start + timedelta(days=1)),
        )
        bill = area.receipt(con, at=start + timedelta(hours=1))["id"]
        con.execute(
            """INSERT INTO admission_operational_audit(
                 operational_session_id,event_type,transition_id,details_json)
               VALUES(%s,'TURN_HANDOFF_TRANSITION',gen_random_uuid(),%s::jsonb)""",
            (
                session,
                json.dumps(
                    {
                        "status": "COMMITTED",
                        "request": {
                            "operational_source_id": area.GENERAL_SOURCE,
                            "transition_type": "PRIMARY_USER_HANDOFF",
                        },
                        "result": {"old_turn_id": 900, "new_turn_id": 901},
                    }
                ),
            ),
        )
        stored = con.execute("SELECT dataset FROM billing_close_snapshots").fetchone()[0]
        assert [row["id"] for row in stored["receipts"]] == [bill]
    app.prepare_database_schema()
    with central() as con:
        assert pediatric_schema.is_current(con)
        assert set(captures(con)) == {"public", "sigeh_pediatria"}


def test_the_capture_of_a_later_version_is_left_alone(central):
    later = CAPTURE_SQL.replace("\nBEGIN\n", "\nBEGIN -- later version\n", 1)
    with central() as con:
        con.executescript(later)
        assert replace_slow_capture(con) is False
        assert "-- later version" in captures(con)["public"]
        con.executescript(CAPTURE_SQL)


def test_a_failed_replacement_does_not_stop_the_start(monkeypatch):
    events = []
    monkeypatch.setattr(app, "db_connect", lambda: open(__file__, encoding="utf-8"))
    monkeypatch.setattr(app, "write_main_app_log", lambda name, **_: events.append(name))
    monkeypatch.setattr(
        billing_close_store, "replace_slow_capture", lambda con: 1 / 0
    )
    app._replace_slow_close_capture()
    assert events == ["CLOSE_CAPTURE_NOT_REPLACED"]
