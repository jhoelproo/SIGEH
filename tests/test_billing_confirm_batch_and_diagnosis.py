"""Confirm several receipts as invoiced from the ARS lists and correct diagnoses."""

import os
import time
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QWidget

import CALCULOS_QT as app
import monthly_billing_lists as lists_page
from tests.test_billing_consistency_postgres import server as server
from tests.test_receipt_optional_uuid_postgres import receipts as receipts, save
from tests.test_receipt_list_consistency_postgres import USER, batch


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


ADMIN = {"username": "uuid_test", "role": app.ROLE_ADMIN}


def _accept_batch(monkeypatch, seen=None, checklist=True):
    def run(dialog):
        if seen is not None:
            seen.append(dialog)
        dialog.unlinked_reason.setText("Verificación manual de prueba")
        for checkbox in dialog.checkboxes.values():
            checkbox.setChecked(checklist)
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(app.BatchBillingStatusDialog, "exec", run)


def _invoiced_history(receipt_id):
    with app.db_connect() as connection:
        return connection.execute(
            """SELECT COUNT(*) FROM recibo_facturacion_history
               WHERE recibo_id=%s AND estado_nuevo='FACTURADO'""",
            (receipt_id,),
        ).fetchone()[0]


def test_candidate_chooser_confirms_every_checked_receipt(qt_app, receipts, monkeypatch):
    first = save(numero=1, nombre="PACIENTE UNO", authorization_number="00001234")
    second = save(numero=2, nombre="PACIENTE DOS", authorization_number="00005678")
    candidates = app.list_available_receipts_for_batch(1, batch={"ars": "FUTURO"})
    assert len(candidates) == 2
    seen = []
    _accept_batch(monkeypatch, seen)
    monkeypatch.setattr(app, "FloatingToast", Mock())
    parent = QWidget()
    parent.current_user = dict(ADMIN)
    dialog = app.MonthlyBatchCandidateSelectionDialog(candidates, parent)
    try:
        assert dialog.invoice_button.text() == "Confirmar como facturado (0)"
        for row in range(dialog.table.rowCount()):
            dialog.table.item(row, 1).setCheckState(Qt.Checked)
        assert dialog.invoice_button.text() == "Confirmar como facturado (2)"
        assert dialog.invoice_button.isEnabled()
        dialog._invoice_current()
        assert len(seen) == 1 and len(seen[0].ready_receipts()) == 2
        for receipt_id in (first, second):
            assert app.get_recibo_data(receipt_id)["estado_facturacion"] == app.BILLING_INVOICED
            assert _invoiced_history(receipt_id) == 1
        assert dialog.confirmed_receipt_ids == {first, second}
        labels = {dialog.table.item(row, 11).text() for row in range(2)}
        assert labels == {app.billing_status_label(app.BILLING_INVOICED)}
        assert not dialog.invoice_button.isEnabled()
    finally:
        dialog.close()
        parent.close()


def test_batch_review_confirms_only_ready_receipts(qt_app, receipts, monkeypatch):
    ready = save(numero=1, nombre="PACIENTE UNO", authorization_number="00001234")
    missing = save(numero=2, nombre="PACIENTE DOS", authorization_number="00005678")
    with app.db_connect() as connection:
        connection.execute("UPDATE recibos SET dx='' WHERE id=%s", (missing,))
    seen = []
    _accept_batch(monkeypatch, seen)
    confirmed = app.confirm_receipts_as_invoiced(None, [ready, missing], ADMIN)
    assert confirmed == [ready]
    dialog = seen[0]
    assert dialog.findChild(app.QDialogButtonBox).button(
        app.QDialogButtonBox.Ok
    ).text() == "Confirmar 1 como facturado(s)"
    assert "REQUIERE CORRECCIÓN" in dialog.table.item(1, 4).text()
    assert app.get_recibo_data(missing)["estado_facturacion"] == app.BILLING_PENDING
    assert _invoiced_history(missing) == 0


@pytest.mark.parametrize("case", ["no_checklist", "short_reason", "no_permission"])
def test_batch_review_refuses_incomplete_confirmation(qt_app, receipts, monkeypatch, case):
    ids = [save(numero=n, nombre="PACIENTE %d" % n, authorization_number="0000123%d" % n) for n in (1, 2)]
    warning = Mock()
    monkeypatch.setattr(app.QMessageBox, "warning", warning)

    def run(dialog):
        dialog.unlinked_reason.setText("corto" if case == "short_reason" else "Motivo verificado")
        for checkbox in dialog.checkboxes.values():
            checkbox.setChecked(case != "no_checklist")
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(app.BatchBillingStatusDialog, "exec", run)
    actor = dict(ADMIN)
    if case == "no_permission":
        actor["permission_overrides"] = {app.PERMISSION_VALIDATE_RECEIPT: False}
    assert app.confirm_receipts_as_invoiced(None, ids, actor) == []
    assert all(_invoiced_history(receipt_id) == 0 for receipt_id in ids)
    if case != "no_permission":
        warning.assert_called_once()


def test_batch_review_reports_receipts_that_fail_on_save(qt_app, monkeypatch):
    receipts = [
        {"id": 1, "numero": 1, "total": 100, "dx": "A."},
        {"id": 2, "numero": 2, "total": 100, "dx": "B."},
    ]
    monkeypatch.setattr(app, "get_recibo_data", lambda receipt_id: receipts[receipt_id - 1])
    monkeypatch.setattr(
        app,
        "get_receipt_audit_preflight",
        lambda receipt_id, _actor: {"ready": True, "blockers": [], "admission_attention_id": 9},
    )
    calls = []

    def change(receipt_id, *_args, **_kwargs):
        calls.append(receipt_id)
        if receipt_id == 2:
            raise ValueError("Autorización cambiada")

    monkeypatch.setattr(app, "change_receipt_billing_status", change)
    warning = Mock()
    monkeypatch.setattr(app.QMessageBox, "warning", warning)
    _accept_batch(monkeypatch)
    assert app.confirm_receipts_as_invoiced(None, [1, 2, 2], ADMIN) == [1]
    assert calls == [1, 2]
    assert "Recibo 2: Autorización cambiada" in warning.call_args.args[2]


class _Toast:
    def __init__(self, *_args, **_kwargs):
        pass

    def show(self):
        pass


def test_ars_list_page_confirms_selected_patients_outside_the_chooser(qt_app):
    batch_row = {
        "id": 1, "period_year": 2026, "period_month": 7, "ars": "FUTURO",
        "ars_display_name": "FUTURO", "status": app.BATCH_DRAFT, "version": 1,
        "invoice_date": "2026-07-20", "invoice_number": "505",
        "ncf": "B0100000505", "receipts": 3,
    }
    rows = [
        {
            "recibo_id": index,
            "patient_snapshot": f"PACIENTE {index}",
            "total_snapshot": 100,
            "service_date_snapshot": "2026-07-20",
            "estado_facturacion": status,
        }
        for index, status in (
            (1, app.BILLING_PENDING),
            (2, app.BILLING_INVOICED),
            (3, app.BILLING_UNCLASSIFIED),
        )
    ]
    confirm = Mock(return_value=[1, 3])
    patchers = [
        patch.object(app, "list_monthly_billing_batches", return_value=[dict(batch_row)]),
        patch.object(app, "get_monthly_billing_batch", return_value=dict(batch_row)),
        patch.object(app, "list_monthly_batch_receipts", return_value=[]),
        patch.object(app, "list_available_receipts_for_batch", return_value=[]),
        patch.object(
            app, "load_monthly_batch_workspace",
            return_value={"batch": dict(batch_row), "receipts": [], "available": []},
        ),
        patch.object(app, "get_ars_billing_profile", return_value={}),
        patch.object(lists_page, "confirm_receipts_as_invoiced", confirm),
        patch.object(app, "FloatingToast", _Toast),
    ]
    for patcher in patchers:
        patcher.start()
    page = app.MonthlyBillingListsPage(dict(ADMIN))
    try:
        deadline = time.monotonic() + 2
        while page.current_batch is None and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(0.005)
        page.batches.selectRow(0)
        qt_app.processEvents()
        page._apply_batch_workspace({"batch": dict(batch_row), "receipts": rows, "available": []})
        button = page.invoice_selected_button
        assert not button.isHidden()
        assert button.text() == "Confirmar como facturado (0)"
        assert not button.isEnabled()
        page.patients.selectAll()
        qt_app.processEvents()
        assert button.text() == "Confirmar como facturado (2)"
        assert button.isEnabled()
        page.load_selected_batch = Mock()
        button.click()
        assert confirm.call_args.args[1:] == ([1, 3], page.current_user)
        page.load_selected_batch.assert_called_once()
        page.patients.clearSelection()
        page.patients.selectRow(1)
        qt_app.processEvents()
        assert not button.isEnabled()
        page.current_user = {
            **ADMIN,
            "permission_overrides": {app.PERMISSION_VALIDATE_RECEIPT: False},
        }
        page._update_patient_actions()
        assert button.isHidden()
    finally:
        page.close()
        for patcher in reversed(patchers):
            patcher.stop()


def test_correction_dialog_sends_diagnosis_only_when_changed(qt_app):
    receipt = dict(
        patient_snapshot="SINTÉTICO", numero=100, ars_snapshot="FUTURO",
        service_date_snapshot="2026-10-04", specialty_snapshot="GENERAL",
        document_type_snapshot="NSS", document_number_snapshot="001234567",
        receipt_diagnosis="GASTRITIS.",
    )
    dialog = app.MonthlyReceiptEditorDialog(receipt)
    try:
        assert dialog.diagnosis.text() == "GASTRITIS."
        assert "diagnosis" not in dialog.values()
        dialog.diagnosis.setText("faringitis aguda")
        values = dialog.values()
        assert values["diagnosis"] == "faringitis aguda"
        assert values["expected_diagnosis"] == "GASTRITIS."
    finally:
        dialog.close()
    empty = app.MonthlyReceiptEditorDialog({**receipt, "receipt_diagnosis": None})
    try:
        assert empty.diagnosis.text() == ""
        empty.diagnosis.setText("Cefalea")
        assert empty.values()["expected_diagnosis"] == ""
    finally:
        empty.close()


def _correct(identity, pending, **changes):
    values = dict(
        document_type="NSS", document_number="001234567",
        authorization="00001234", specialty="GENERAL", user=USER,
    )
    app.update_monthly_batch_receipt_export_data(pending, identity, **{**values, **changes})


def test_list_correction_writes_the_diagnosis_with_audit(receipts):
    identity = save(dx="")
    pending = batch(identity)
    listed = app.list_monthly_batch_receipts(pending)[0]
    assert listed["receipt_diagnosis"] == ""
    _correct(identity, pending, diagnosis="faringitis aguda", expected_diagnosis="")
    stored = app.get_recibo_data(identity)["dx"]
    assert stored.endswith(".") and "FARINGITIS" in stored.upper()
    assert app.list_monthly_batch_receipts(pending)[0]["receipt_diagnosis"] == stored
    with app.db_connect() as connection:
        audit = connection.execute(
            """SELECT observacion FROM recibo_facturacion_history
               WHERE recibo_id=%s AND evento_tipo='CORRECCION_DATOS_RECIBO'
               ORDER BY id DESC LIMIT 1""",
            (identity,),
        ).fetchone()[0]
    assert stored in audit
    _correct(identity, pending, authorization="00009999")
    assert app.get_recibo_data(identity)["dx"] == stored
    with pytest.raises(ValueError, match="diagnóstico cambió"):
        _correct(identity, pending, diagnosis="Otra", expected_diagnosis="")
    assert app.get_recibo_data(identity)["dx"] == stored
