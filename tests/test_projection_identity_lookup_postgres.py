"""Identity lookups on disposable PostgreSQL: same rows as before, through an index."""

from uuid import uuid4

import pytest

import CALCULOS_QT as app
from admission_projection_identity import projection_identity_filter
from tests.test_billing_consistency_postgres import server as server
from tests.test_receipt_optional_uuid_postgres import receipts as receipts

FORMER_FILTER = """((%s<>'' AND global_attention_id::TEXT=%s)
             OR (%s='' AND attention_id=%s AND source_instance_id=%s))"""
CENTRAL = str(uuid4())
OTHER_CENTRAL = str(uuid4())
SELECT = (
    "SELECT source_instance_id,attention_id FROM admission_attention_projection WHERE "
)


@pytest.fixture
def projection(receipts):
    rows = [
        ("ORIGIN", 1, CENTRAL),
        ("LEGACY", 2, None),
        ("OTHER", 1, OTHER_CENTRAL),
    ]
    with app.db_connect() as con:
        for source, attention, central in rows:
            con.execute(
                """INSERT INTO admission_attention_projection(source_instance_id,attention_id,
                patient_id,turn_id,service_date,patient_name,coverage_status,canonical_ars,
                source_status,service_type,readiness,snapshot_hash,contract_version,synced_at,
                global_attention_id)
                VALUES(%s,%s,1,566,'2026-09-05','PACIENTE SINTETICO','ASEGURADO_VALIDADO',
                'FUTURO','ACTIVA','EMERGENCIA','LISTA','test',1,'2026-09-05',%s)""",
                (source, attention, central),
            )


def former_rows(con, central, attention, source):
    return sorted(
        tuple(row)
        for row in con.execute(
            SELECT + FORMER_FILTER, (central, central, central, attention, source)
        ).fetchall()
    )


def indexed_rows(con, central, attention, source):
    lookup = projection_identity_filter(central, attention, source)
    if lookup is None:
        return []
    return sorted(tuple(row) for row in con.execute(SELECT + lookup[0], lookup[1]).fetchall())


@pytest.mark.parametrize(
    ("central", "attention", "source", "expected"),
    [
        (CENTRAL, 1, "ORIGIN", [("ORIGIN", 1)]),
        (CENTRAL, 99, "MISSING", [("ORIGIN", 1)]),
        (OTHER_CENTRAL, 1, "ORIGIN", [("OTHER", 1)]),
        (str(uuid4()), 1, "ORIGIN", []),
        (CENTRAL.upper(), 1, "ORIGIN", []),
        (CENTRAL.replace("-", ""), 1, "ORIGIN", []),
        ("{" + CENTRAL + "}", 1, "ORIGIN", []),
        ("no-es-un-uuid", 1, "ORIGIN", []),
        ("", 1, "ORIGIN", [("ORIGIN", 1)]),
        ("", 2, "LEGACY", [("LEGACY", 2)]),
        ("", 1, "MISSING", []),
        ("", None, "LEGACY", []),
    ],
)
def test_indexed_lookup_returns_what_the_text_comparison_returned(
    projection, central, attention, source, expected
):
    with app.db_connect() as con:
        assert former_rows(con, central, attention, source) == expected
        assert indexed_rows(con, central, attention, source) == expected


def plan(con, where, params):
    con.execute("SET LOCAL enable_seqscan=off")
    return "\n".join(row[0] for row in con.execute("EXPLAIN " + SELECT + where, params).fetchall())


def test_the_text_comparison_had_no_index_condition_and_the_new_one_does(projection):
    with app.db_connect() as con:
        former = plan(con, FORMER_FILTER, (CENTRAL, CENTRAL, CENTRAL, 1, "ORIGIN"))
        central_sql, central_params = projection_identity_filter(CENTRAL, 1, "ORIGIN")
        central = plan(con, central_sql, central_params)
        legacy_sql, legacy_params = projection_identity_filter("", 2, "LEGACY")
        legacy = plan(con, legacy_sql, legacy_params)

    # Before: every row is read and compared as text; no index condition on the UUID.
    assert "(global_attention_id)::text = " in former
    assert "Index Cond: (global_attention_id = " not in former
    # Now: the UUID and the local identity are index conditions.
    assert "Index Cond: (global_attention_id = " in central
    assert "::text" not in central
    assert "Seq Scan" not in legacy
    assert "Index Cond: " in legacy and "attention_id = 2" in legacy


def test_receipt_edit_reaches_its_linked_attention(projection):
    import receipt_patient_correction

    with app.db_connect() as con:
        receipt_id = con.execute(
            """INSERT INTO recibos(numero,nombre,fecha,dx,ars,sala,total,pdf_filename,username,
            created_at,admission_global_attention_id,admission_atencion_id,
            admission_source_instance_id)
            VALUES(1,'PACIENTE SINTETICO','2026-09-05','DX','FUTURO',0,0,'x.pdf','uuid_test',
            '2026-09-05 10:00:00',%s,1,'ORIGIN') RETURNING id""",
            (CENTRAL,),
        ).fetchone()[0]
        row = receipt_patient_correction.lock_metadata_attention(con, receipt_id)

    assert (row["source_instance_id"], row["attention_id"]) == ("ORIGIN", 1)
    assert str(row["global_attention_id"]) == CENTRAL
