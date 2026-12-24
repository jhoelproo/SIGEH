"""Suggestions are learned once for the hospital, whichever area processes them."""

import pytest

import CALCULOS_QT as app
from diagnosis_recommendation_store import save_config, synchronize
import service_area
from tests import test_pediatric_area_postgres as area
from tests import test_pediatric_billing_postgres as billing

server = area.server
central = area.central
clean = area.clean
users = billing.users
both = billing.both


@pytest.fixture
def receipts(both, central):
    """Receipts of both areas with a diagnosis and an item, and nothing learned yet."""
    with central() as con:
        con.execute(
            """INSERT INTO recibo_items(recibo_id,categoria,nombre,precio_unit,cantidad,total)
               SELECT id,'Medicamentos','MED A',10,1,10 FROM recibos"""
        )
        con.execute("UPDATE recibos SET dx='DIAGNÓSTICO ALFA',specialty_snapshot='GENERAL'")
        con.execute(
            "TRUNCATE sigeh_recommendations.observations,sigeh_recommendations.jobs,"
            "sigeh_recommendations.changes CASCADE"
        )
        con.execute("UPDATE sigeh_recommendations.settings SET config='{}',version=0")
        con.execute("UPDATE sigeh_recommendations.config_extensions SET config='{}'")
    return {*both["general"], both["pediatric"]}


def drain():
    for _ in range(20):
        with app.db_connect() as con:
            if not synchronize(con)["more"]:
                return
    raise AssertionError("Learning queue did not drain")


def rows(con, table):
    return {
        row[0]
        for row in con.execute(
            f"SELECT receipt_id FROM sigeh_recommendations.{table}"
        ).fetchall()
    }


def learned():
    with app.db_connect() as con:
        group = con.execute(
            "SELECT payload FROM sigeh_recommendations.changes WHERE change_key LIKE 'group:%%'"
        ).fetchone()[0]
        return rows(con, "observations"), rows(con, "evidence"), group


def test_pediatrics_keeps_what_general_receipts_taught(receipts, central):
    drain()
    before = learned()
    assert before[:2] == (receipts, receipts) and before[2]["receipts"] == 3
    with central() as con:
        con.execute(
            "INSERT INTO sigeh_recommendations.jobs(receipt_id) SELECT id FROM recibos"
        )
    with service_area.area_scope(service_area.PEDIATRICS):
        drain()
    assert learned() == before


def test_pediatrics_learns_first_from_the_receipts_of_both_areas(receipts):
    with service_area.area_scope(service_area.PEDIATRICS):
        drain()
    observations, evidence, group = learned()
    assert (observations, evidence, group["receipts"]) == (receipts, receipts, 3)


def test_rules_saved_in_pediatrics_review_the_receipts_of_both_areas(receipts, central):
    with service_area.area_scope(service_area.PEDIATRICS), central() as con:
        save_config(
            con,
            {"diagnoses": [{"name": "DIAGNÓSTICO ALFA", "aliases": ["DA"]}], "rules": []},
            billing.ADMIN,
            0,
            audit=lambda *_args: None,
        )
    with central() as con:
        assert rows(con, "jobs") == receipts
