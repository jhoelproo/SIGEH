"""Pediatrics against the full central schema on a disposable PostgreSQL."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest

import CALCULOS_QT as app
from admission_report_tools import load_billing_followup
from admission_turn_history import adjacent_turn, search_turns
from billing_inheritance_scope import HOSPITAL_TIMEZONE
import pediatric_schema
import service_area
from tests import test_billing_consistency_postgres as pg

server = pg.server
LOCAL = HOSPITAL_TIMEZONE
GENERAL_SOURCE = "11111111-1111-4111-8111-111111111111"
PEDIATRIC = service_area.PEDIATRICS


@pytest.fixture(scope="module")
def central(server):
    """The schema a real installation has, built by the application itself."""
    patch = pytest.MonkeyPatch()
    patch.setattr(app, "DB_URL", server_url(server))
    patch.setattr(app, "db_pool", None)
    patch.setattr(app, "write_main_app_log", lambda *a, **k: events.append((a, k)))
    events = []
    with pg.Connection(server) as con:
        con.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        con.execute("DROP SCHEMA IF EXISTS sigeh_pediatria CASCADE;")
    app.db_init()
    app.prepare_database_schema()
    failed = [entry for entry in events if entry[0][0] == "PEDIATRIC_AREA_NOT_READY"]
    assert not failed, failed
    yield app.db_connect
    app.reset_database_pool()
    patch.undo()


def server_url(dsn):
    values = dict(part.split("=") for part in dsn.split())
    return "postgresql://{user}@{host}:{port}/{dbname}".format(**values)


@pytest.fixture(autouse=True)
def clean(central):
    with central() as con:
        tables = [f"public.{name}" for name in pediatric_schema.AREA_TABLES]
        tables += [
            f"sigeh_pediatria.{name}"
            for name in pediatric_schema.AREA_TABLES
            if name != "admission_operational_identity"
        ]
        con.execute(
            "TRUNCATE " + ",".join(tables) + ",sigeh_pediatria.mirror_errors,"
            "public.recibos CASCADE"
        )
        con.execute(
            "INSERT INTO sigeh_product_state VALUES(1,'SIGEH','t',gen_random_uuid(),"
            "'COMPLETED',NOW(),NULL,NOW()) ON CONFLICT DO NOTHING"
        )
        con.execute(
            "UPDATE billing_reporting_policy SET enabled_at='2026-01-01',baseline_at='2026-01-01'"
        )
    yield
    service_area.use_session_area(service_area.GENERAL)


def admit(con, number, *, at, specialty="PEDIATRÍA", source=GENERAL_SOURCE, turn=900):
    attention = str(uuid4())
    con.execute(
        """INSERT INTO admission_attention_projection(
             source_instance_id,attention_id,patient_id,turn_id,service_date,patient_name,
             coverage_status,canonical_ars,service_type,specialty,source_status,readiness,
             snapshot_hash,contract_version,synced_at,global_attention_id,
             operational_source_id,created_at_effective_utc,server_revision,latest_payload_json)
           VALUES(%s,%s,%s,%s,%s,'PACIENTE SINTETICO','ASEGURADO_VALIDADO',
                  'FUTURO','EMERGENCIA',%s,'ACTIVA','LISTA','h',1,'',%s,%s,%s,1,
                  '{"detail_sheet":"PEDIATRIA"}')""",
        (source, number, number, turn, at.strftime("%Y-%m-%d"), specialty, attention,
         source, at),
    )
    return attention


def receipt(con, attention=None, at=None, number=[0]):
    number[0] += 1
    return con.execute(
        """INSERT INTO recibos(numero,nombre,ars,total,created_at,estado_documento,
                               admission_global_attention_id)
           VALUES(%s,'PACIENTE '||%s,'FUTURO',100,%s,'PRELIMINAR',%s)
           RETURNING id,area""",
        (number[0], number[0], (at or now()).strftime("%Y-%m-%d %H:%M:%S%z"), attention),
    ).fetchone()


def now():
    return datetime.now(LOCAL)


def day_start(moment=None):
    moment = moment or now()
    day = (moment - timedelta(hours=8)).date()
    return datetime(day.year, day.month, day.day, 8, tzinfo=LOCAL)


def copies(con):
    return {
        str(row["global_attention_id"]): dict(row)
        for row in con.execute(
            "SELECT * FROM sigeh_pediatria.admission_attention_projection"
        ).fetchall()
    }


def open_turn(con, moment=None, user="pediatra"):
    return con.execute(
        "SELECT open_turn('7',%s,%s,COALESCE(%s,NOW()))", (user, user.upper(), moment)
    ).fetchone()[0]


def test_children_of_the_general_system_count_in_pediatrics_only_one_way(central):
    with central() as con:
        child = admit(con, 1, at=now())
        admit(con, 2, at=now(), specialty="EMERGENCIOLOGÍA")
    with service_area.area_scope(PEDIATRIC), central() as con:
        source = con.execute(
            "SELECT operational_source_id FROM admission_operational_identity"
        ).fetchone()[0]
        own = admit(con, 1, at=now(), source=source, turn=open_turn(con))
        seen = copies(con)
        assert set(seen) == {child, own}
        assert {row["operational_source_id"] for row in seen.values()} == {source}
        assert len({row["turn_id"] for row in seen.values()}) == 1
        assert seen[child]["mirrored"] and not seen[own]["mirrored"]
        event = con.execute("SELECT * FROM admission_sync_events").fetchall()
        assert [str(row["entity_uuid"]) for row in event] == [child]
        assert event[0]["payload_json"]["registered_area"] == "GENERAL"
    with central() as con:
        rows = con.execute("SELECT global_attention_id FROM admission_attention_projection")
        assert own not in {str(row[0]) for row in rows.fetchall()}


def test_general_changes_follow_and_never_touch_general_receipts(central):
    with central() as con:
        child = admit(con, 1, at=now())
        bill = receipt(con, child)
        assert bill["area"] == "GENERAL"
    with central() as con:
        con.execute(
            "UPDATE admission_attention_projection SET patient_name='CORREGIDO',server_revision=2"
        )
    with central() as con:
        copy = copies(con)[child]
        assert (copy["patient_name"], copy["server_revision"]) == ("CORREGIDO", 2)
        con.execute("UPDATE admission_attention_projection SET specialty='GINECOLOGÍA'")
    with central() as con:
        assert copies(con)[child]["is_deleted"]
        assert con.execute("SELECT is_deleted FROM recibos").fetchone()[0] == 0
        operations = con.execute(
            "SELECT operation FROM sigeh_pediatria.admission_sync_events ORDER BY sequence"
        ).fetchall()
        assert [row[0] for row in operations] == ["RECONCILE", "RECONCILE", "DELETE"]
        con.execute("UPDATE admission_attention_projection SET specialty='PEDIATRÍA'")
    with central() as con:
        assert not copies(con)[child]["is_deleted"]
        con.execute(
            "UPDATE admission_attention_projection SET is_deleted=TRUE,source_status='ANULADA'"
        )
    with central() as con:
        assert copies(con)[child]["is_deleted"]
        assert con.execute("SELECT is_deleted FROM recibos").fetchone()[0] == 1


def test_a_failed_copy_never_blocks_the_general_admission(central):
    with central() as con:
        con.execute("ALTER TABLE sigeh_pediatria.admission_sync_events RENAME TO broken")
    try:
        with central() as con:
            child = admit(con, 1, at=now())
        with central() as con:
            assert con.execute(
                "SELECT COUNT(*) FROM admission_attention_projection"
            ).fetchone()[0] == 1
            assert con.execute(
                "SELECT COUNT(*) FROM sigeh_pediatria.mirror_errors"
            ).fetchone()[0] == 1
            assert not copies(con)
    finally:
        with central() as con:
            con.execute("ALTER TABLE sigeh_pediatria.broken RENAME TO admission_sync_events")
    with service_area.area_scope(PEDIATRIC), central() as con:
        open_turn(con)
        assert set(copies(con)) == {child}
        assert con.execute("SELECT COUNT(*) FROM mirror_errors").fetchone()[0] == 0


def test_each_area_closes_only_its_own_receipts(central):
    start = day_start() - timedelta(days=1)
    with central() as con:
        con.execute(
            """INSERT INTO admission_operational_sessions(
                 operational_session_id,active_username,primary_device_id,
                 primary_login_session_id,turn_id,operational_source_id)
               VALUES('22222222-2222-4222-8222-222222222222','g','A','L',900,%s)""",
            (GENERAL_SOURCE,),
        )
        con.execute(
            """INSERT INTO admission_operational_turn_intervals(
                 operational_session_id,generation,turn_id,active_username,started_at,ended_at)
               VALUES('22222222-2222-4222-8222-222222222222',1,900,'g',%s,%s)""",
            (start, start + timedelta(days=1)),
        )
        night = admit(con, 1, at=start + timedelta(hours=12))
        general_bill = receipt(con, night, start + timedelta(hours=12))["id"]
    with service_area.area_scope(PEDIATRIC), central() as con:
        turn = open_turn(con, start + timedelta(hours=1))
        source = con.execute(
            "SELECT operational_source_id FROM admission_operational_identity"
        ).fetchone()[0]
        own = admit(con, 1, at=start + timedelta(hours=2), source=source, turn=turn)
        bill = receipt(con, own, start + timedelta(hours=2))
        assert bill["area"] == "PEDIATRIA"
        assert con.execute("SELECT COUNT(*) FROM recibos").fetchone()[0] == 2
    with service_area.area_scope(PEDIATRIC), central() as con:
        assert open_turn(con) != turn
        closed = con.execute("SELECT turn_id,dataset FROM billing_close_snapshots").fetchone()
    assert closed["turn_id"] == turn
    assert {row["id"] for row in closed["dataset"]["admissions"]} == {night, own}
    assert {row["id"] for row in closed["dataset"]["receipts"]} == {bill["id"], general_bill}
    with central() as con:
        con.execute(
            """INSERT INTO admission_operational_audit(
                 operational_session_id,event_type,transition_id,details_json)
               VALUES('22222222-2222-4222-8222-222222222222','TURN_HANDOFF_TRANSITION',
                 gen_random_uuid(),jsonb_build_object('status','COMMITTED',
                 'request',jsonb_build_object('transition_type','PRIMARY_USER_HANDOFF',
                   'operational_source_id',%s),
                 'result',jsonb_build_object('old_turn_id',900,'new_turn_id',901)))""",
            (GENERAL_SOURCE,),
        )
        dataset = con.execute("SELECT dataset FROM billing_close_snapshots").fetchone()[0]
    assert [row["id"] for row in dataset["receipts"]] == [general_bill]
    assert [row["id"] for row in dataset["admissions"]] == [night]


def test_the_daily_cut_is_at_eight_and_covers_days_without_a_biller(central):
    first = datetime(2026, 12, 11, 9, tzinfo=LOCAL)
    with service_area.area_scope(PEDIATRIC), central() as con:
        assert open_turn(con, first) == 20261211
        assert open_turn(con, first.replace(day=12, hour=7, minute=59)) == 20261211
        assert open_turn(con, first.replace(day=14, hour=8), user="otra") == 20261214
        rows = con.execute(
            "SELECT turn_id,active_username,started_at,ended_at "
            "FROM admission_operational_turn_intervals ORDER BY generation"
        ).fetchall()
        session = con.execute("SELECT * FROM admission_operational_sessions").fetchone()
        assert con.execute("SELECT COUNT(*) FROM billing_close_snapshots").fetchone()[0] == 3
    assert [row["turn_id"] for row in rows] == [20261211, 20261212, 20261213, 20261214]
    assert [row["active_username"] for row in rows] == [
        "pediatra", "SIN FACTURADOR", "SIN FACTURADOR", "otra",
    ]
    for previous, following in zip(rows, rows[1:]):
        assert previous["ended_at"] == following["started_at"]
        assert following["started_at"].astimezone(LOCAL).hour == 8
    assert (session["turn_id"], session["generation"]) == (20261214, 4)


def test_a_long_absence_is_not_replayed_day_by_day(central):
    with service_area.area_scope(PEDIATRIC), central() as con:
        open_turn(con, datetime(2026, 1, 5, 9, tzinfo=LOCAL))
        assert open_turn(con, datetime(2026, 12, 14, 9, tzinfo=LOCAL)) == 20261214
        count = con.execute(
            "SELECT COUNT(*) FROM admission_operational_turn_intervals"
        ).fetchone()[0]
    assert count == 33


def test_the_path_lasts_one_transaction_and_never_reaches_schema_changes(central):
    service_area.use_session_area(PEDIATRIC)
    with central() as con:
        assert con.execute("SELECT current_schema()").fetchone()[0] == "sigeh_pediatria"
    with central() as con, con.con.cursor() as raw:
        raw.execute("SELECT current_schema()")
        assert raw.fetchone()[0] == "sigeh_pediatria"
    with central() as con:
        con.execute("CREATE TABLE IF NOT EXISTS recibos(id INT)")
        con.execute("CREATE TABLE area_probe(id INT)")
        assert con.execute("SELECT to_regclass('public.area_probe')").fetchone()[0]
        con.execute("DROP TABLE public.area_probe")
    service_area.use_session_area(service_area.GENERAL)
    with central() as con:
        assert con.execute("SELECT current_schema()").fetchone()[0] == "public"


def test_turn_search_and_followup_open_in_pediatrics(central):
    """Their queries are composed with psycopg2.sql instead of plain text."""
    with service_area.area_scope(PEDIATRIC):
        with central() as con:
            source = con.execute(
                "SELECT operational_source_id FROM admission_operational_identity"
            ).fetchone()[0]
            earlier = open_turn(con, day_start() - timedelta(days=1))
            current = open_turn(con, day_start())
            child = admit(con, 1, at=now(), source=source, turn=current)
        first, last = day_start() - timedelta(days=3), day_start() + timedelta(days=2)
        # Each connection starts with the composed query, as the report does.
        with central() as con:
            turns = search_turns(con, first, last)
        assert [row["turn_id"] for row in turns] == [current, earlier]
        with central() as con:
            assert adjacent_turn(con, turns[0], "previous")["turn_id"] == earlier
        with central() as con:
            (row,) = load_billing_followup(con, [{"global_attention_id": child}])
        assert row["global_attention_id"] == child and row["receipt_id"] is None


def test_installing_again_keeps_data_and_adds_new_columns(central):
    with central() as con:
        admit(con, 1, at=now())
    with central() as con:
        con.execute(
            "ALTER TABLE admission_attention_projection ADD COLUMN later TEXT DEFAULT 'x'"
        )
    try:
        with central() as con:
            identity = "SELECT operational_source_id FROM sigeh_pediatria.admission_operational_identity"
            before = con.execute(identity).fetchone()[0]
            assert not pediatric_schema.is_current(con)
            pediatric_schema.install(con)
            assert pediatric_schema.is_current(con)
            assert con.execute(identity).fetchone()[0] == before
            assert [row["later"] for row in copies(con).values()] == ["x"]
    finally:
        with central() as con:
            for schema in ("public", "sigeh_pediatria"):
                con.execute(
                    f"ALTER TABLE {schema}.admission_attention_projection DROP COLUMN later"
                )
