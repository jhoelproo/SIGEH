"""Searching the Admission history by NSS, cédula, attention or receipt number."""

import re

import pytest

import CALCULOS_QT as app
import service_area
from tests import test_admission_history_index_postgres as listing
from tests.test_admission_history_index_postgres import attentions, history, rows_read

server = listing.server
central = listing.central
clean = listing.clean

SCOPES = {service_area.GENERAL: "public", service_area.PEDIATRICS: "sigeh_pediatria"}


def identified(con):
    """Numbers shared by several people, written with symbols, missing, and receipts
    linked by global or by local number, replaced, deleted or of the same number."""
    attentions(con)
    con.execute(
        "UPDATE sigeh_pediatria.admission_attention_projection"
        " SET source_instance_id='PEDIATRIA'"
    )
    for area, (scope, schema) in enumerate(SCOPES.items()):
        projection = f"{schema}.admission_attention_projection"
        con.execute(
            f"""INSERT INTO {projection}(
                  source_instance_id,attention_id,patient_id,turn_id,service_date,
                  patient_name,coverage_status,service_type,source_status,readiness,
                  snapshot_hash,contract_version,synced_at,global_attention_id,
                  operational_source_id,created_at_effective_utc)
                SELECT 'OTRO EQUIPO',attention_id,patient_id,turn_id,service_date,
                       'REPETIDA '||attention_id,coverage_status,service_type,
                       source_status,readiness,snapshot_hash,1,'',gen_random_uuid(),
                       operational_source_id,NOW()-INTERVAL '1 hour'
                FROM {projection} WHERE attention_id<=40"""
        )
        con.execute(
            f"""UPDATE {projection} SET
                  nss_snapshot=CASE attention_id%10 WHEN 0 THEN NULL WHEN 1 THEN ''
                    WHEN 2 THEN '12-'||attention_id ELSE '5000'||attention_id%90 END,
                  cedula_snapshot=CASE attention_id%4 WHEN 0 THEN '5000'||attention_id%70
                    WHEN 1 THEN '001-'||attention_id END"""
        )
        con.execute(
            f"""INSERT INTO public.recibos(numero,nombre,ars,total,created_at,is_deleted,
                  estado_documento,area,admission_global_attention_id,
                  admission_atencion_id,admission_source_instance_id)
                SELECT 3006+%s-attention_id,'X','FUTURO',1,'2026-12-01 10:00:00',
                       CASE WHEN attention_id%%90=0 THEN 1 ELSE 0 END,'PRELIMINAR',%s,
                       CASE WHEN attention_id%%12=0 THEN global_attention_id END,
                       CASE WHEN attention_id%%12>0 OR global_attention_id IS NULL
                            THEN attention_id END,
                       NULLIF(source_instance_id,'LEGACY')
                FROM {projection}
                WHERE attention_id%%6=0 AND source_instance_id<>'OTRO EQUIPO'
                UNION ALL
                SELECT 10000+%s+attention_id,'X','FUTURO',1,'2026-12-02 10:00:00',0,
                       'PRELIMINAR',%s,global_attention_id,NULL,NULL
                FROM {projection}
                WHERE attention_id%%60=0 AND global_attention_id IS NOT NULL""",
            (area, scope, area, scope),
        )
        con.execute(f"ANALYZE {projection}")
    con.execute("ANALYZE public.recibos")


TYPED = (
    "50008", "500 08", "12", "13", "12-32", "001-41", "36", "0", "0036", "2946", "2947",
    "10060", "10061", "7777777", "9223372036854775807", "9223372036854775808", "9" * 40,
)


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.parametrize("role", [app.ROLE_ADMIN, app.ROLE_AUX])
def test_a_number_finds_the_same_attentions(central, scope, role):
    with central() as con:
        identified(con)

    def listed(**filters):
        return [row for page in history(role, **filters) for row in page]

    with service_area.area_scope(scope):
        rows = listed()
        found = 0
        for typed in TYPED:
            digits = re.sub(r"\D", "", typed)
            expected = [
                row for row in rows
                if digits in (
                    row["nss_snapshot"], row["cedula_snapshot"],
                    str(row["attention_id"]), str(row["receipt_number"] or 0),
                )
            ]
            assert listed(identifier=typed) == expected, typed
            found += bool(expected)
        assert found >= 8


@pytest.mark.parametrize("scope", SCOPES)
def test_a_number_reads_only_its_attentions(central, monkeypatch, scope):
    """The list is resolved once, before any join, whatever PostgreSQL estimates:
    joining it with the inherited ones used to go through it once per attention."""
    with central() as con:
        identified(con)
    asked = []
    fetch_all = app.CentralAdmissionReader.fetch_all

    def record(self, query, params=(), **options):
        asked.append((query, params))
        return fetch_all(self, query, params, **options)

    monkeypatch.setattr(app.CentralAdmissionReader, "fetch_all", record)
    with service_area.area_scope(scope), central() as con:
        for typed in ("50008", "36", "2946", "7777777"):
            for turn in ("TODOS", "HEREDADO", "ACTUAL"):
                asked.clear()
                app.list_admission_history(
                    current_user={"username": "u", "role": app.ROLE_ADMIN},
                    identifier=typed, turn_filter=turn,
                )
                assert rows_read(con, *asked[-1]) < 250, (typed, turn)
                plan = "\n".join(
                    row[0] for row in con.execute("EXPLAIN " + asked[-1][0], asked[-1][1])
                )
                assert "Tid Scan on admission_attention_projection p" in plan, (typed, turn)
