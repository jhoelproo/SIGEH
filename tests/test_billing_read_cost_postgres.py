"""The billing reads made faster after 1.3.29: same answers, without repeated work."""

import json
import random
from uuid import UUID

import CALCULOS_QT as app
from admission_billing_consistency import ars_enabled_sql
from admission_report_tools import load_billing_followup
from report_engine.data_service import PanelDataService
from report_engine.query import ANALYSIS_PRODUCTION
from tests import test_billing_consistency_postgres as pg
from tests import test_pediatric_area_postgres as area

server = pg.server
central = area.central
clean = area.clean

# The rule of 1.3.29, which looked for the ARS again for each patient.
FIRST_ENTRY_DECIDES = """COALESCE((
    SELECT ars.billing_enabled FROM ars
    WHERE UPPER(TRIM(ars.nombre))=UPPER(TRIM(p.canonical_ars))
    ORDER BY ars.id LIMIT 1),TRUE)"""


class Recorder:
    """A connection that remembers what it was asked."""

    def __init__(self, con):
        self.con, self.calls = con, []

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        return False

    def execute(self, query, params=()):
        self.calls.append((query, params))
        return self.con.execute(query, params)


def plan_nodes(con, query, params=()):
    (plan,), = con.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + query, params).fetchone()
    pending = [plan["Plan"]]
    while pending:
        node = pending.pop()
        pending.extend(node.get("Plans", ()))
        yield node


def insert(con, table, rows):
    con.execute(
        f"INSERT INTO {table}({','.join(rows[0])}) "
        f"SELECT {','.join(rows[0])} FROM jsonb_populate_recordset(NULL::{table},%s::jsonb)",
        (json.dumps(rows, default=str),),
    )


def linked_receipts(rng, patients, total):
    """Receipts linked by UUID, by number, by both, to other patients or to none."""
    used = set()
    for number in range(1, total + 1):
        patient = rng.choice(patients) if number % 10 == 0 else None
        identity = rng.choice([None, UUID(int=9_000_000 + number)])
        attention, source = 100_000 + number, rng.choice([None, "LEGACY", "ORIGIN"])
        if patient:
            other = rng.choice(patients)["global_attention_id"]
            identity = rng.choice([None, None, other] + [patient["global_attention_id"]] * 3)
            attention = rng.choice([None, patient["attention_id"], patient["attention_id"]])
        key = (source or "LEGACY", attention)
        repeated = attention is not None and key in used
        used.add(key)
        yield {
            "numero": number,
            "nombre": "PACIENTE SINTETICO",
            "admission_global_attention_id": identity,
            "admission_atencion_id": attention,
            "admission_source_instance_id": source,
            "is_deleted": int(repeated or rng.random() < 0.1),
            "area": "GENERAL",
        }


def test_followup_finds_the_same_receipts_without_reading_them_per_patient(central):
    rng = random.Random(29)
    patients = [
        {
            "source_instance_id": rng.choice(["LEGACY", "ORIGIN"]),
            "attention_id": number,
            "global_attention_id": UUID(int=number) if rng.random() < 0.8 else None,
        }
        for number in range(1, 61)
    ]
    receipts = list(linked_receipts(rng, patients, 3000))
    with central() as con:
        con.execute("SET LOCAL session_replication_role=replica")
        for patient in patients:
            area.admit(con, patient["attention_id"], at=area.now())
            con.execute(
                """UPDATE admission_attention_projection
                   SET source_instance_id=%s,global_attention_id=%s WHERE attention_id=%s""",
                (
                    patient["source_instance_id"],
                    str(patient["global_attention_id"] or "") or None,
                    patient["attention_id"],
                ),
            )
        insert(con, "recibos", receipts)
        con.execute("ANALYZE recibos; ANALYZE admission_attention_projection")
        expected = [
            tuple(row)
            for row in con.execute(
                f"""SELECT p.source_instance_id,p.attention_id,r.id
                    FROM admission_attention_projection p
                    LEFT JOIN recibos r
                      ON {app.admission_receipt_identity_sql("r", "p")} AND r.is_deleted=0
                    ORDER BY p.attention_id,r.id"""
            ).fetchall()
        ]
        recorder = Recorder(con)
        found = load_billing_followup(recorder, patients)
        ((query, params),) = recorder.calls
        discarded = sum(
            node["Actual Loops"]
            * (node.get("Rows Removed by Filter", 0) + node.get("Rows Removed by Join Filter", 0))
            for node in plan_nodes(con, query, params)
        )
    assert [
        (row["source_instance_id"], row["attention_id"], row["receipt_id"]) for row in found
    ] == expected
    assert sum(identity is not None for _source, _number, identity in expected) > 60
    # Comparing the 60 patients with the 3000 receipts discarded about 180,000 rows.
    assert discarded < 10_000


def test_the_first_catalog_entry_decides_if_an_ars_is_billed(central):
    catalog = [
        ("FUTURO", False),
        (" futuro ", True),
        ("APS", True),
        ("aps", False),
        ("", False),
        ("UNIVERSAL", False),
        ("Humano", True),
    ]
    billed = {
        "FUTURO": False,
        " Futuro": False,
        "aps ": True,
        "universal": False,
        "HUMANO": True,
        "FUERA DEL CATALOGO": True,
        "": False,
        "   ": False,
        None: True,
    }
    names = list(billed) * 50
    with central() as con:
        con.execute("TRUNCATE ars CASCADE")
        for name, enabled in catalog:
            con.execute(
                "INSERT INTO ars(nombre,sala_emergencia,billing_enabled) VALUES(%s,0,%s)",
                (name, enabled),
            )
        query = f"""SELECT p.canonical_ars,{ars_enabled_sql()} AS billed,
                           {FIRST_ENTRY_DECIDES} AS billed_before
                    FROM unnest(%s::text[]) AS p(canonical_ars)"""
        rows = con.execute(query, (names,)).fetchall()
        assert {row["canonical_ars"]: row["billed"] for row in rows} == billed
        assert all(row["billed"] is row["billed_before"] for row in rows)
        query = f"SELECT {ars_enabled_sql()} FROM unnest(%s::text[]) AS p(canonical_ars)"
        reads = [
            node["Actual Loops"]
            for node in plan_nodes(con, query, (names,))
            if node.get("Relation Name") == "ars"
        ]
    assert reads == [1]


def test_the_report_adds_up_each_group_reading_the_receipts_once(central):
    receipts = [
        # number, date, service, ARS, coverage, total, room
        (1, "2026-11-10", "EMERGENCIA", "HUMANO", "ASEGURADO", 100, 10),
        (2, "2026-11-10", "EMERGENCIA", "FUTURO", "ASEGURADO", 300, 20),
        (3, "2026-11-12", "EMERGENCIA", None, "NO_ASEGURADO", 50, 5),
        (4, "2026-11-12", "EMERGENCIA", "HUMANO", "NO_ASEGURADO", 20, 0),
        (5, "2026-11-11", "CONSULTA", "HUMANO", "ASEGURADO", 80, 0),
        (6, "2026-11-11", "CONSULTA", "APS", "ASEGURADO", 90, 0),
        (7, "2026-11-08", "EMERGENCIA", "HUMANO", "ASEGURADO", 70, 7),
        (8, "2026-11-10", "EMERGENCIA", "SENASA SUBSIDIADO", "ASEGURADO", 999, 0),
    ]
    with central() as con:
        for number, day, service, ars, coverage, total, room in receipts:
            identity = con.execute(
                """INSERT INTO recibos(numero,nombre,fecha,created_at,service_type,ars,
                                       tipo_cobertura,total,sala)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (number, f"PACIENTE {number}", day, day + " 10:00:00", service, ars, coverage, total, room),
            ).fetchone()[0]
            con.execute(
                """INSERT INTO recibo_items(recibo_id,categoria,nombre,precio_unit,cantidad,total)
                   VALUES(%s,'Medicamentos','SUERO',%s,2,%s)""",
                (identity, (total - room) / 2, total - room),
            )
        recorder = Recorder(con)
        report = PanelDataService(lambda: recorder).load(
            "2026-11-10",
            "2026-11-12",
            compare_previous=True,
            analysis_type=ANALYSIS_PRODUCTION,
        )
        uninsured = PanelDataService(lambda: recorder).load(
            "2026-11-10",
            "2026-11-12",
            coverage="No asegurados",
            analysis_type=ANALYSIS_PRODUCTION,
        )
        empty = PanelDataService(lambda: recorder).load("2025-01-01", "2025-01-02")

    def totals(rows):
        return [(row["label"], row["receipts"], row["total"]) for row in rows]

    assert report["summary"] == {"receipts": 4, "total": 470, "average": 117.5, "room": 35}
    assert report["previous"] == {"receipts": 1, "total": 70, "average": 70, "room": 7}
    assert totals(report["trend"]) == [
        ("2026-11-10", 2, 400),
        ("2026-11-11", 0, 0),
        ("2026-11-12", 2, 70),
    ]
    assert totals(report["ars"]) == [("FUTURO", 1, 300), ("HUMANO", 1, 100)]
    assert [(row["average"], row["room"]) for row in report["coverage"]] == [(200, 30), (35, 5)]
    assert totals(report["coverage"]) == [("Asegurados", 2, 400), ("No asegurados", 2, 70)]
    assert report["consultation_summary"] == {"receipts": 2, "total": 170}
    assert totals(report["consultations"]) == [("APS", 1, 90), ("HUMANO", 1, 80)]
    assert totals(report["categories"]) == [
        ("Medicamentos", 4, 435),
        ("Sala de Emergencia", 4, 35),
    ]
    assert [(row["receipt"], row["ars"], row["quantity"], row["total"]) for row in report["details"]] == [
        (1, "HUMANO", 2, 90),
        (2, "FUTURO", 2, 280),
        (3, "", 2, 45),
        (4, "HUMANO", 2, 20),
    ]
    assert uninsured["ars"] == [] and uninsured["summary"]["receipts"] == 2
    assert empty["summary"] == {"receipts": 0, "total": 0, "average": 0, "room": 0}
    assert (empty["ars"], empty["coverage"], empty["consultations"]) == ([], [], [])
    # Totals, consultations, previous period, two category lists and the detail.
    # They were ten readings of the same receipts.
    assert len(recorder.calls) == 6 + 4 + 4
