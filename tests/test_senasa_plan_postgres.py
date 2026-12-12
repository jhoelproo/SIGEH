"""Plan amounts through saving, editing and documents on a disposable database."""

import pytest

import CALCULOS_QT as app
from senasa_plan import plan_line_name
from tests.test_billing_consistency_postgres import server as server
from tests.test_receipt_optional_uuid_postgres import receipts as receipts, save

PENSIONED = "SENASA PENSIONADOS"
HEMOGRAM = ("HEMOGRAMA", 86.94, 1, 86.94, "Laboratorios")
HEMOGRAM_PLAN = (
    plan_line_name("HEMOGRAMA"),
    113.42,
    1,
    113.42,
    "Laboratorios",
)
ROOM_PLAN = (plan_line_name("Sala"), 40, 1, 40, "Procedimientos")


@pytest.fixture
def tariffs(receipts):
    with app.db_connect() as con:
        for name in (PENSIONED, "SENASA CONTRIBUTIVO", "HUMANO"):
            identity = con.execute(
                """INSERT INTO ars(nombre,sala_emergencia,is_active) VALUES(%s,460,1)
                   ON CONFLICT(nombre) DO UPDATE SET sala_emergencia=460 RETURNING id""",
                (name,),
            ).fetchone()[0]
            con.execute(
                """INSERT INTO ars_items(ars_id,categoria,nombre,precio,is_active)
                   VALUES(%s,'Laboratorios','HEMOGRAMA',86.94,1)""",
                (identity,),
            )


def save_plan(laboratory=(HEMOGRAM, HEMOGRAM_PLAN), procedures=(), **changes):
    grouped = [("Laboratorios", list(laboratory))]
    if procedures:
        grouped.append(("Procedimientos", list(procedures)))
    total = 460 + sum(item[3] for _category, items in grouped for item in items)
    values = {
        "ars": PENSIONED,
        "sala": 460,
        "total": round(total, 2),
        "grouped": grouped,
        **changes,
    }
    return save(**values)


def stored(identity):
    data = app.get_recibo_data(identity)
    return float(data["total"]), {
        item["nombre"]: float(item["total"]) for item in data["items"]
    }


def plan_history():
    with app.db_connect() as con:
        return [
            dict(row)
            for row in con.execute(
                "SELECT username,details,entity_id,ars_name FROM action_history "
                "WHERE action='Montos del plan SENASA' ORDER BY id"
            ).fetchall()
        ]


def test_plan_is_saved_with_author_and_reaches_the_document(tariffs):
    identity = save_plan(procedures=[ROOM_PLAN])
    total, items = stored(identity)
    assert total == 700.36
    assert items[HEMOGRAM_PLAN[0]] == 113.42
    (entry,) = plan_history()
    assert entry["username"] == "uuid_test"
    assert entry["entity_id"] == str(identity)
    assert "plan nuevo RD$ 153.42" in entry["details"]
    with app.db_connect() as con:
        snapshot = app.load_current_receipt_snapshot(con, identity)["snapshot"]
    listed = [item["name"] for item in snapshot["items"]]
    assert listed[:2] == ["HEMOGRAMA", HEMOGRAM_PLAN[0]]


def test_editing_records_only_real_plan_changes(tariffs):
    identity = save_plan()
    save_plan(recibo_id=identity)
    assert len(plan_history()) == 1
    save_plan(laboratory=[HEMOGRAM], recibo_id=identity)
    assert stored(identity)[0] == 546.94
    assert "plan nuevo RD$ 0.00" in plan_history()[-1]["details"]


@pytest.mark.parametrize(
    "changes",
    [
        {"ars": "HUMANO"},
        {"laboratory": [HEMOGRAM_PLAN]},
        {"sala": 0, "total": 240.36, "procedures": [ROOM_PLAN]},
    ],
)
def test_invalid_plan_is_rejected_without_saving(tariffs, changes):
    with pytest.raises(ValueError, match="plan"):
        save_plan(**changes)
    with app.db_connect() as con:
        assert con.execute("SELECT COUNT(*) FROM recibos").fetchone()[0] == 0


def test_insurer_correction_accepts_the_new_plan_amounts(tariffs):
    identity = save_plan(ars="SENASA CONTRIBUTIVO", laboratory=[HEMOGRAM])
    save_plan(recibo_id=identity)
    assert stored(identity)[0] == 660.36
    assert app.get_recibo_data(identity)["ars"] == PENSIONED


def test_insurer_correction_still_checks_the_tariff(tariffs):
    identity = save_plan(ars="SENASA CONTRIBUTIVO", laboratory=[HEMOGRAM])
    altered = ("HEMOGRAMA", 90, 1, 90, "Laboratorios")
    with pytest.raises(ValueError, match="tarifa"):
        save_plan(recibo_id=identity, laboratory=[altered, HEMOGRAM_PLAN])


def test_recommendations_and_reports_do_not_count_the_plan_as_an_item(tariffs):
    from diagnosis_recommendation_store import _receipt_rows
    from report_engine.data_service import PanelDataService
    from report_engine.query import ANALYSIS_PRODUCTION

    identity = save_plan()
    with app.db_connect() as con:
        (row,) = _receipt_rows(con, [identity])
    assert row["items"] == [{"category": "Laboratorios", "item": "HEMOGRAMA"}]
    report = PanelDataService(app.db_connect).load(
        "2026-09-01", "2026-09-30", analysis_type=ANALYSIS_PRODUCTION
    )
    (laboratory,) = [
        entry for entry in report["categories"] if entry["label"] == "Laboratorios"
    ]
    assert laboratory["quantity"] == 1
    assert round(laboratory["total"], 2) == 200.36
