"""Date reports include earlier operational sources and DD/MM/YYYY service dates."""

from datetime import datetime
from uuid import uuid4

import pytest

import CALCULOS_QT as app
from admission_v15_adapter import _HybridDatabaseProxy
from tests.test_billing_consistency_postgres import SOURCE
from tests.test_billing_consistency_postgres import server as server, database as database
from tests.test_receipt_optional_uuid_postgres import receipts as receipts
from tests.test_inherited_receipt_save import inherited as inherited
from tests.test_receipt_ars_correction_postgres import linked as linked

EARLIER = "44444444-4444-4444-8444-444444444444"


def _attention(connection, attention_id, source, service_date, **values):
    columns = {
        "attention_id": attention_id,
        "global_attention_id": str(uuid4()),
        "operational_source_id": source,
        "service_date": service_date,
        "turn_id": 7,
        **values,
    }
    connection.execute(
        "INSERT INTO admission_attention_projection(%s) VALUES(%s)"
        % (",".join(columns), ",".join(["%s"] * len(columns))),
        tuple(columns.values()),
    )


def _report(connection, *, turn_id=None):
    return _HybridDatabaseProxy._query_statistical_report_records(
        connection,
        operational_source_id=SOURCE,
        turn_id=turn_id,
        start_at=datetime(2026, 9, 1, 8),
        end_at=datetime(2026, 9, 2, 8),
    )


def test_date_report_reads_every_source_and_day_month_dates(database):
    with database() as connection:
        connection.execute("DELETE FROM admission_attention_projection")
        _attention(connection, 1, SOURCE, "2026-09-01")
        _attention(connection, 2, EARLIER, "2026-09-01")
        _attention(connection, 3, SOURCE, "01/09/2026")
        _attention(connection, 4, EARLIER, "02/09/2026")
        _attention(connection, 5, SOURCE, "15/09/2026")
        _attention(connection, 6, EARLIER, "2026-09-20")
        _attention(connection, 7, EARLIER, "2026-09-01", is_deleted=True)
        _attention(connection, 8, EARLIER, "2026-09-01", source_status="ANULADA")
        _attention(connection, 9, SOURCE, "fecha mala")
        assert sorted(row["id"] for row in _report(connection)) == [1, 2, 3, 4]
        assert sorted(row["id"] for row in _report(connection, turn_id=7)) == [1, 3, 5, 9]


def test_report_dataset_places_day_month_rows_in_the_operational_day():
    from admission_statistical_reports import _record_datetime

    parsed = _record_datetime(
        {"service_date": "01/09/2026", "service_time": "02:10 PM"}
    )
    assert parsed == datetime(2026, 9, 1, 14, 10)


def test_linked_receipt_correction_stores_iso_service_date(linked):
    from admission_demographics import _correct_snapshot

    _identity, _attention_id, patient = linked
    with app.db_connect() as connection:
        row = dict(
            connection.execute(
                "SELECT * FROM admission_attention_projection FOR UPDATE"
            ).fetchone()
        )
        _correct_snapshot(
            connection,
            row,
            {"global_patient_id": patient, "server_revision": row["server_revision"]},
            "2026-10-08 10:00:00",
            attention_patch={"service_date": "06/09/2026"},
        )
        current = connection.execute(
            "SELECT service_date, latest_payload_json FROM admission_attention_projection"
        ).fetchone()
        event = connection.execute(
            "SELECT payload_json FROM admission_sync_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()[0]
    assert current["service_date"] == "2026-09-06"
    assert current["latest_payload_json"]["service_date"] == "2026-09-06"
    assert event["service_date"] == "2026-09-06"
