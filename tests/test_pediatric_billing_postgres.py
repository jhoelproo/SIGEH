"""Receipts, lists and reports of each area on the full central schema."""

from datetime import timedelta
from uuid import uuid4

import pytest

import CALCULOS_QT as app
from billing_closure_recovery import (
    closed_turn_attentions,
    closure_from_interval,
    pending_central_closures,
)
from report_engine.data_service import PanelDataService
import service_area
from tests import test_pediatric_area_postgres as area

server = area.server
central = area.central
clean = area.clean

PEDIATRIC_USER = {"username": "pediatra", "role": service_area.ROLE_PEDIATRICS, "is_active": 1}
ADMIN = {"username": "admin", "role": app.ROLE_ADMIN, "is_active": 1}
CHARGES = [("Laboratorios", [("Hemograma", 150.0, 1, 150.0, "Laboratorios")])]


@pytest.fixture(autouse=True)
def users(central):
    with central() as con:
        for user in (PEDIATRIC_USER, ADMIN):
            con.execute(
                """INSERT INTO users(full_name,username,role,password_hash,password_salt,
                     security_question,security_answer_hash,security_answer_salt,
                     is_active,created_at)
                   VALUES(%s,%s,%s,'','','','','',1,'') ON CONFLICT(username) DO NOTHING""",
                (user["username"].upper(), user["username"], user["role"]),
            )
        con.execute(
            "INSERT INTO ars(nombre,billing_enabled) VALUES('FUTURO',TRUE) ON CONFLICT DO NOTHING"
        )


@pytest.fixture
def both(central):
    """One child of each system and one adult, with their receipts."""
    with central() as con:
        child = area.admit(con, 1, at=area.now())
        adult = area.admit(con, 2, at=area.now(), specialty="GENERAL")
        general = [area.receipt(con, child)["id"], area.receipt(con, adult)["id"]]
    with service_area.area_scope(service_area.PEDIATRICS), central() as con:
        turn = area.open_turn(con)
        source = con.execute(
            "SELECT operational_source_id FROM admission_operational_identity"
        ).fetchone()[0]
        own = area.admit(con, 1, at=area.now(), source=source, turn=turn)
        pediatric = area.receipt(con, own)["id"]
    return {"general": general, "pediatric": pediatric, "own": own, "child": child}


def history_ids():
    return {row["id"] for row in app.list_receipts_history_rows()}


def test_the_general_system_never_counts_pediatric_receipts(both):
    assert history_ids() == set(both["general"])
    assert app.count_receipts_history() == 2
    assert app.get_receipt_history_metrics()["summary"]["PENDIENTE"]["receipts"] == 2
    assert app.get_billing_status_summary()["PENDIENTE"]["receipts"] == 2
    with service_area.area_scope(service_area.PEDIATRICS):
        assert history_ids() == {both["general"][0], both["pediatric"]}
        assert app.count_receipts_history() == 2
        assert app.get_billing_status_summary()["PENDIENTE"]["receipts"] == 2


def test_reports_are_separate(both, central):
    with central() as con:
        con.execute("UPDATE recibos SET estado_facturacion='FACTURADO',fecha=%s,"
                    "estado_facturacion_at=created_at",
                    (area.now().strftime("%Y-%m-%d"),))
    day = area.now().strftime("%Y-%m-%d")
    load = PanelDataService(app.db_connect).load
    assert load(day, day)["summary"]["receipts"] == 2
    assert app.get_receipt_stats_between(day, day, None)
    with service_area.area_scope(service_area.PEDIATRICS):
        assert load(day, day)["summary"]["receipts"] == 2
        assert app.get_receipt_stats_between(day, day, None)


def test_pediatrics_does_not_edit_general_receipts(both):
    with service_area.area_scope(service_area.PEDIATRICS):
        app._require_receipt_editor(PEDIATRIC_USER, both["pediatric"])
        for receipt in both["general"]:
            with pytest.raises(PermissionError, match="sistema general"):
                app._require_receipt_editor(PEDIATRIC_USER, receipt)
    app._require_receipt_editor(ADMIN, both["pediatric"])


def test_no_path_of_pediatrics_changes_a_general_receipt(both, central):
    change = "UPDATE recibos SET estado_facturacion='FACTURADO' WHERE id=%s"
    with service_area.area_scope(service_area.PEDIATRICS):
        with central() as con:
            con.execute(change, (both["pediatric"],))
        with pytest.raises(Exception, match="solo se consulta"), central() as con:
            con.execute(change, (both["general"][0],))
    with central() as con:
        con.execute(change, (both["general"][0],))
        con.execute(change, (both["pediatric"],))


def test_pediatrics_bills_its_patients_from_start_to_end(central):
    with central() as con:
        child = area.admit(con, 1, at=area.now())
    with service_area.area_scope(service_area.PEDIATRICS):
        with central() as con:
            turn = area.open_turn(con)
            source = con.execute(
                "SELECT operational_source_id FROM admission_operational_identity"
            ).fetchone()[0]
            own = area.admit(con, 1, at=area.now(), source=source, turn=turn)
            con.execute("UPDATE admission_attention_projection SET nss_snapshot='123456789'")
        session = str(uuid4())
        claimed = app.claim_projected_billable_attention(
            1, str(source), username="pediatra", session_id=session,
            current_user=PEDIATRIC_USER, global_attention_id=own,
        )
        assert claimed is not None
        assert app.claim_projected_billable_attention(
            1, area.GENERAL_SOURCE, username="pediatra", session_id=session,
            current_user=PEDIATRIC_USER, global_attention_id=child,
        ) is None
        result = app.evaluate_attention_billing_eligibility(
            1, PEDIATRIC_USER, global_attention_id=child, session_id=session
        )
        assert (result["eligible"], result["reason_code"]) == (False, "GENERAL_ATTENTION")
        receipt = app.save_receipt_with_items(
            None, app.get_next_recibo_number(), "PACIENTE SINTETICO",
            area.now().strftime("%Y-%m-%d"),
            "FIEBRE", "FUTURO", 0.0, 150.0, "", "pediatra", 0, app.now_str(), CHARGES,
            authorization_number="123456", admission_attention=claimed.snapshot(),
            admission_session_id=session,
        )
        with central() as con:
            row = con.execute("SELECT * FROM recibos WHERE id=%s", (receipt,)).fetchone()
            assert row["area"] == "PEDIATRIA"
            assert row["turno_procesamiento_id"] == turn
            assert str(row["admission_global_attention_id"]) == own
    assert history_ids() == set()


def test_yesterdays_pending_children_are_inherited(central):
    yesterday = area.day_start() - timedelta(hours=20)
    with service_area.area_scope(service_area.PEDIATRICS), central() as con:
        turn = area.open_turn(con, yesterday)
        source = con.execute(
            "SELECT operational_source_id FROM admission_operational_identity"
        ).fetchone()[0]
        own = area.admit(con, 1, at=yesterday, source=source, turn=turn)
    with service_area.area_scope(service_area.PEDIATRICS):
        with central() as con:
            today = area.open_turn(con)
        assert today != turn
        result = app.evaluate_attention_billing_eligibility(
            1, PEDIATRIC_USER, global_attention_id=own, session_id=str(uuid4())
        )
    assert result["turn_scope"] == "INHERITED"
    assert result["eligible"], result


def test_monthly_lists_take_both_areas_and_name_pediatrics(both, central):
    with central() as con:
        con.execute("UPDATE recibos SET fecha='2026-12-14'")
        rows = app._query_available_receipts_for_batch(con, 0, {"ars": "FUTURO"})
    found = {row["recibo_id"]: row["receipt_area"] for row in map(dict, rows)}
    assert found[both["pediatric"]] == "PEDIATRIA"
    assert {found[receipt] for receipt in both["general"]} == {"GENERAL"}


def test_only_administration_and_audit_choose_the_area():
    assert service_area.area_for_user(PEDIATRIC_USER) == service_area.PEDIATRICS
    assert service_area.area_for_user(ADMIN) == service_area.GENERAL
    for role in (app.ROLE_ADMIN, app.ROLE_AUDIT, app.ROLE_MEDICAL_AUDIT):
        assert (
            service_area.area_for_user({"role": role}, service_area.PEDIATRICS)
            == service_area.PEDIATRICS
        )
    with pytest.raises(PermissionError):
        service_area.area_for_user({"role": app.ROLE_AUX}, service_area.PEDIATRICS)


def test_stored_reports_stay_in_their_area(central):
    def daily(total):
        return app.save_daily_report_record(
            "2026-12-13", "reporte.pdf", {"total": total}, "admin"
        )

    general = daily(1)
    with service_area.area_scope(service_area.PEDIATRICS):
        assert not app.report_exists("2026-12-13")
        pediatric = daily(2)
        app.save_report_history(
            "Diario", "2026-12-13", "2026-12-13", "otro.pdf", {}, "pediatra"
        )
        assert len(app.list_report_history()) == 2
    assert general != pediatric
    assert [row["record_id"] for row in app.list_report_history()] == [general]
    with central() as con:
        titles = [
            row["report_title"]
            for schema in ("public", "sigeh_pediatria")
            for row in con.execute(
                f"SELECT report_title FROM {schema}.report_document_versions ORDER BY id"
            ).fetchall()
        ]
    assert titles == [
        "REPORTE DIARIO", "REPORTE DIARIO · PEDIATRÍA", "Diario · PEDIATRÍA",
    ]


def test_the_daily_cut_leaves_its_closure_report_ready(central):
    yesterday = area.day_start() - timedelta(hours=20)
    with service_area.area_scope(service_area.PEDIATRICS):
        with central() as con:
            con.execute(
                "UPDATE public.billing_closure_dispatch_policy SET enabled_at=%s",
                (yesterday - timedelta(days=1),),
            )
            turn = area.open_turn(con, yesterday)
            source = con.execute(
                "SELECT operational_source_id FROM admission_operational_identity"
            ).fetchone()[0]
            area.receipt(con, area.admit(con, 1, at=yesterday, source=source, turn=turn))
            area.admit(con, 2, at=yesterday, source=source, turn=turn)
        with central() as con:
            area.open_turn(con)
        with central() as con:
            pending = pending_central_closures(con)
        assert [row["turn_id"] for row in pending] == [turn]
        event = closure_from_interval(dict(pending[0]))
        with central() as con:
            attentions = closed_turn_attentions(con, event)
        assert len(attentions) == 2
        assert app.capture_shift_closure_snapshot(event, attentions)["snapshot_created"]
        closure = app.claim_shift_closure("pediatra", event.source_instance_id, turn)
        data = app.build_shift_closure_report_data(closure)
        assert app.shift_closure_report_type(closure).endswith("PEDIATRÍA")
        assert data["classification_version"] >= 3
        with central() as con:
            assert not con.execute("SELECT COUNT(*) FROM public.billing_shift_closures").fetchone()[0]
