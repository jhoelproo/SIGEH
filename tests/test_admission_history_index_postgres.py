"""The index that lets the Admission history open without sorting every attention."""

from concurrent.futures import ThreadPoolExecutor
import re

import pytest

import CALCULOS_QT as app
from database_schema import add_admission_history_index
import service_area
from tests import test_billing_consistency_postgres as pg
from tests import test_pediatric_area_postgres as area

server = pg.server
central = area.central
clean = area.clean

BOTH = {"public": 1, "sigeh_pediatria": 1}


def indexes(con):
    return con.execute(
        """SELECT schemaname,indexname FROM pg_indexes
           WHERE tablename='admission_attention_projection'
             AND position('COALESCE(created_at_effective_utc' IN indexdef)>0"""
    ).fetchall()


def counted(con):
    found = {}
    for schema, _name in indexes(con):
        found[schema] = found.get(schema, 0) + 1
    return found


def as_1_3_29_left_it(con):
    for schema, name in indexes(con):
        con.execute(f"DROP INDEX {schema}.{name}")
    assert counted(con) == {}


def test_a_new_server_gets_one_index_per_area(central):
    with central() as con:
        assert counted(con) == BOTH


def test_stations_that_start_together_add_it_once(central):
    with central() as con:
        as_1_3_29_left_it(con)
    with ThreadPoolExecutor(max_workers=4) as stations:
        list(stations.map(lambda _: app.prepare_database_schema(), range(4)))
    with central() as con:
        assert counted(con) == BOTH
        assert add_admission_history_index(con) == []


def test_a_station_starts_while_another_one_is_registering(central):
    with central() as con:
        as_1_3_29_left_it(con)
        area.admit(con, 1, at=area.now())
    with central() as registering:
        registering.execute("UPDATE admission_attention_projection SET patient_name='X'")
        assert app.prepare_database_schema() == "ALREADY_COMPATIBLE"
        assert counted(registering) == {}
    app.prepare_database_schema()
    with central() as con:
        assert counted(con) == BOTH


def attentions(con):
    """Attentions with repeated, missing and recent times, cancelled and deleted ones."""
    con.execute("SET LOCAL session_replication_role=replica")
    for schema in BOTH:
        con.execute(
            f"""INSERT INTO {schema}.admission_attention_projection(
                  source_instance_id,attention_id,patient_id,turn_id,service_date,
                  patient_name,coverage_status,canonical_ars,service_type,specialty,
                  source_status,readiness,snapshot_hash,contract_version,synced_at,
                  global_attention_id,operational_source_id,created_at_effective_utc,
                  origin_device_id,device_local_sequence,is_deleted)
                SELECT 'LEGACY',n,n,900,'2026-12-14','PACIENTE '||n,'ASEGURADO_VALIDADO',
                       'FUTURO','EMERGENCIA','PEDIATRÍA',
                       CASE WHEN n%%11=0 THEN 'ANULADA' ELSE 'ACTIVA' END,'LISTA','h',1,'',
                       CASE WHEN n%%7>0 THEN gen_random_uuid() END,%s::UUID,
                       CASE WHEN n%%50>0 THEN NOW()-(n/3)*INTERVAL '20 minutes' END,
                       CASE WHEN n%%5>0 THEN 'EQUIPO '||n%%3 END,n%%9,n%%13=0
                FROM generate_series(1,3000) n""",
            (area.GENERAL_SOURCE,),
        )
        con.execute(f"ANALYZE {schema}.admission_attention_projection")
        con.execute(
            f"""INSERT INTO {schema}.admission_operational_sessions(
                  operational_session_id,active_username,primary_device_id,
                  primary_login_session_id,turn_id,operational_source_id,status,
                  production_epoch_id)
                SELECT gen_random_uuid(),'u','A','L',900,%s,'ACTIVE',production_epoch_id
                FROM sigeh_product_state""",
            (area.GENERAL_SOURCE,),
        )


def history(role, **filters):
    pages, cursor = [], None
    while cursor or not pages:
        page = app.list_admission_history(
            current_user={"username": "u", "role": role}, limit=100, cursor=cursor,
            **filters,
        )
        pages.append(page["rows"])
        cursor = page["next_cursor"]
    return pages


def rows_read(con, query, params):
    (plan,), = con.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + query, params).fetchone()
    pending, read = [plan["Plan"]], 0
    while pending:
        node = pending.pop()
        pending.extend(node.get("Plans", ()))
        if node.get("Relation Name") == "admission_attention_projection":
            read += (
                node["Actual Rows"] + node.get("Rows Removed by Filter", 0)
            ) * node["Actual Loops"]
    return read


@pytest.mark.parametrize("scope", [service_area.GENERAL, service_area.PEDIATRICS])
@pytest.mark.parametrize("role", [app.ROLE_ADMIN, app.ROLE_AUX])
def test_the_history_is_the_same_and_reads_only_the_newest(
    central, monkeypatch, scope, role
):
    with central() as con:
        as_1_3_29_left_it(con)
        attentions(con)
    with service_area.area_scope(scope):
        before = history(role)
    with central() as con:
        assert add_admission_history_index(con) == list(BOTH)

    asked = []
    fetch_all = app.CentralAdmissionReader.fetch_all

    def record(self, query, params=(), **options):
        asked.append((query, params))
        return fetch_all(self, query, params, **options)

    monkeypatch.setattr(app.CentralAdmissionReader, "fetch_all", record)
    with service_area.area_scope(scope):
        assert history(role) == before
        with central() as con:
            assert rows_read(con, *asked[0]) < 300
            assert rows_read(con, *asked[1]) < 300
    listed = [row["attention_id"] for page in before for row in page]
    assert len(listed) == len(set(listed)) > (2700 if role == app.ROLE_ADMIN else 300)


NAMES = ("MAPFRE/PALIC", "Mapfre - Palic", "FUTURO", "SENASA CONTRIBUTIVO", "", "--", None)
TYPED = ("mapfre palic", "Futuro", "Fut", "senasa  contributivo", "--", "NINGUNA")


@pytest.mark.parametrize("scope", [service_area.GENERAL, service_area.PEDIATRICS])
def test_the_insurer_filter_still_ignores_case_and_symbols(central, scope):
    with central() as con:
        attentions(con)
        for schema in BOTH:
            con.execute(
                f"UPDATE {schema}.admission_attention_projection"
                " SET canonical_ars=(%s::TEXT[])[1+attention_id%%7]",
                (list(NAMES),),
            )

    def listed(**filters):
        return [row for page in history(app.ROLE_ADMIN, **filters) for row in page]

    with service_area.area_scope(scope):
        rows = listed()
        assert {row["canonical_ars"] for row in rows} == set(NAMES)
        for typed in TYPED:
            key = app.medication_ars_key(typed)
            expected = [
                row for row in rows
                if re.sub("[^A-Za-z0-9]+", "", row["canonical_ars"] or "").upper() == key
            ]
            assert listed(ars=typed) == expected, typed
            assert bool(expected) == (typed not in ("Fut", "NINGUNA")), typed
