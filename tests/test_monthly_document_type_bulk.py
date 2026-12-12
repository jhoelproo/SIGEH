"""Bulk identification-type change and non-blocking corrections in ARS lists."""

import os
from unittest.mock import Mock, patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

import CALCULOS_QT as app
import monthly_billing_lists as lists_page
from monthly_document_type_bulk import (
    document_type_correction_values,
    failure_report,
    receipts_needing_document_type,
    save_corrections,
)
from tests import test_monthly_ars_form_state as form_state
from tests.test_monthly_ars_form_state import _Toast, run_worker_now


def _receipt(**overrides):
    receipt = {
        "recibo_id": 5,
        "numero": "993618",
        "patient_snapshot": "JESUS MIGUEL MARTINEZ EUSEBIO",
        "document_type_snapshot": "NSS",
        "document_number_snapshot": "707622500",
        "authorization_snapshot": "123456",
        "specialty_snapshot": "EMERGENCIOLOGÍA",
        "service_date_snapshot": "2026-11-20",
        "ars_snapshot": "SEMMA",
        "dx": "FIEBRE",
    }
    receipt.update(overrides)
    return receipt


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


def test_values_match_the_correction_dialog_when_only_the_type_changes(qt):
    receipt = _receipt()
    dialog = app.MonthlyReceiptEditorDialog(receipt)
    try:
        dialog.document_type.setCurrentText("NO. CARNET")
        assert dialog.document_type.currentText() == "NO. CARNET"
        assert document_type_correction_values(receipt, "NO. CARNET") == dialog.values()
    finally:
        dialog.deleteLater()


def test_unreadable_service_date_is_left_untouched():
    values = document_type_correction_values(
        _receipt(service_date_snapshot="sin fecha"), "CÉDULA"
    )
    assert "service_date" not in values
    assert "expected_service_date" not in values
    assert values["document_number"] == "707622500"


def test_only_saved_receipts_with_another_type_need_the_change():
    receipts = [
        _receipt(recibo_id=1, document_type_snapshot="NSS"),
        _receipt(recibo_id=2, document_type_snapshot="NO. CARNET"),
        _receipt(recibo_id=3, document_type_snapshot="CEDULA"),
        _receipt(recibo_id=None, admission_attention_id=9),
        _receipt(recibo_id=4, document_type_snapshot=None),
    ]
    assert [r["recibo_id"] for r in receipts_needing_document_type(receipts, "NO. CARNET")] == [1, 3, 4]
    assert [r["recibo_id"] for r in receipts_needing_document_type(receipts, "CÉDULA")] == [1, 2, 4]


def test_save_corrections_reports_validation_errors_and_continues():
    receipts = [_receipt(recibo_id=index, numero=str(index)) for index in (1, 2, 3)]
    update = Mock(side_effect=[None, ValueError("La fecha cambió"), None])
    progress = Mock()
    saved, failures = save_corrections(
        receipts, lambda receipt: {"document_type": "NSS"}, update, progress
    )
    assert [r["recibo_id"] for r in saved] == [1, 3]
    assert failures == [("Recibo 2 · JESUS MIGUEL MARTINEZ EUSEBIO", "La fecha cambió")]
    assert [call.args for call in progress.call_args_list] == [(1, 3), (2, 3), (3, 3)]
    assert [call.args[0] for call in update.call_args_list] == [1, 2, 3]


def test_save_corrections_stops_on_infrastructure_errors():
    update = Mock(side_effect=ConnectionError("sin conexión"))
    with pytest.raises(ConnectionError):
        save_corrections([_receipt(), _receipt()], lambda _r: {}, update)
    assert update.call_count == 1


def test_failure_report_is_capped():
    report = failure_report([(f"Recibo {i}", "error") for i in range(15)], limit=12)
    assert report.count("•") == 12
    assert report.endswith("… y 3 más.")


@pytest.fixture
def page(qt):
    form_state.MonthlyArsFormStateTests.qt_app = qt
    fixture = form_state.MonthlyArsFormStateTests()
    fixture.setUp()
    fixture.rows[1]["ars"] = "ARS SEMMA"
    fixture._select_id(1)
    rows = [
        _receipt(recibo_id=1, numero="1", patient_snapshot="PACIENTE 1"),
        _receipt(recibo_id=2, numero="2", patient_snapshot="PACIENTE 2"),
        _receipt(
            recibo_id=3,
            numero="3",
            patient_snapshot="PACIENTE 3",
            document_type_snapshot="NO. CARNET",
        ),
    ]
    workspace = {"batch": fixture._get(1), "receipts": rows, "available": []}
    fixture.page._apply_batch_workspace(workspace)
    fixture.page.workspace_for_test = workspace
    try:
        yield fixture.page
    finally:
        fixture.tearDown()


def _select_rows(page, rows):
    page.patients.clearSelection()
    flags = (
        app.QItemSelectionModel.SelectionFlag.Select
        | app.QItemSelectionModel.SelectionFlag.Rows
    )
    for row in rows:
        page.patients.selectionModel().select(page.patients.model().index(row, 0), flags)


def _document_menu(page):
    menu = page._patients_context_menu()
    submenu = menu.findChild(app.QMenu, "MonthlyDocumentTypeMenu")
    return menu, submenu


def test_context_menu_offers_the_types_of_the_batch_ars(page):
    _select_rows(page, [0, 1, 2])
    menu, submenu = _document_menu(page)
    try:
        assert submenu is not None
        assert submenu.title() == "Cambiar tipo de identificación (3)"
        assert submenu.isEnabled()
        assert [a.text() for a in submenu.actions()] == ["NSS", "CÉDULA", "NO. CARNET"]
        assert all(action.isEnabled() for action in submenu.actions())
    finally:
        menu.deleteLater()


def test_a_type_every_selected_patient_has_is_disabled(page):
    _select_rows(page, [0, 1])
    menu, submenu = _document_menu(page)
    try:
        enabled = {a.text(): a.isEnabled() for a in submenu.actions()}
        assert enabled == {"NSS": False, "CÉDULA": True, "NO. CARNET": True}
    finally:
        menu.deleteLater()


def test_menu_is_disabled_without_permission_or_while_loading(page):
    _select_rows(page, [0])
    page.current_user = {"username": "lectura", "role": "consulta"}
    menu, submenu = _document_menu(page)
    assert not submenu.isEnabled()
    menu.deleteLater()
    page.current_user = {"username": "admin", "role": app.ROLE_ADMIN}
    page._set_patients_loading(True)
    menu, submenu = _document_menu(page)
    assert not submenu.isEnabled()
    menu.deleteLater()


def test_bulk_change_saves_each_pending_receipt_off_the_ui_thread(page):
    _select_rows(page, [0, 1, 2])
    captured = []
    with (
        patch.object(app.QMessageBox, "question", return_value=QMessageBox.Yes) as ask,
        patch.object(app, "update_monthly_batch_receipt_export_data") as update,
        patch.object(page, "_start_monthly_worker", side_effect=lambda *a: captured.extend(a)),
        patch.object(app, "FloatingToast", _Toast),
    ):
        page.change_selected_document_type("NO. CARNET")
        assert "2 paciente(s)" in ask.call_args.args[2]
        assert "1 seleccionado(s) se omitirán" in ask.call_args.args[2]
        # Nothing touched the database on the UI thread.
        update.assert_not_called()
        assert page._patients_loading
        with patch.object(
            app, "load_monthly_batch_workspace", return_value=page.workspace_for_test
        ):
            result = captured[0]()
        captured[1](result)
    assert [call.args[1] for call in update.call_args_list] == [1, 2]
    for call in update.call_args_list:
        assert call.args[0] == page.current_batch_id
        assert call.kwargs["document_type"] == "NO. CARNET"
        assert call.kwargs["document_number"] == "707622500"
    assert not page._patients_loading
    # The user keeps the same selection after the reload.
    assert {r["recibo_id"] for r in page._selected_receipts()} == {1, 2, 3}


def test_bulk_change_reports_each_failed_patient(page):
    _select_rows(page, [0, 1])
    with (
        patch.object(app.QMessageBox, "question", return_value=QMessageBox.Yes),
        patch.object(
            app,
            "update_monthly_batch_receipt_export_data",
            side_effect=[None, ValueError("El recibo no está incluido en el expediente.")],
        ),
        patch.object(
            app, "load_monthly_batch_workspace", return_value=page.workspace_for_test
        ),
        patch.object(page, "_start_monthly_worker", side_effect=run_worker_now),
        patch.object(app, "FloatingToast", _Toast),
        patch.object(app.QMessageBox, "critical") as error,
    ):
        page.change_selected_document_type("CÉDULA")
    message = error.call_args.args[2]
    assert "No se pudo corregir 1 de 2" in message
    assert "Recibo 2 · PACIENTE 2: El recibo no está incluido" in message


def test_bulk_change_cancelled_or_with_nothing_to_change_does_nothing(page):
    _select_rows(page, [2])
    with (
        patch.object(app.QMessageBox, "question") as ask,
        patch.object(page, "_start_monthly_worker") as worker,
        patch.object(app, "FloatingToast", _Toast),
    ):
        page.change_selected_document_type("NO. CARNET")
        ask.assert_not_called()
        _select_rows(page, [0])
        ask.return_value = QMessageBox.No
        page.change_selected_document_type("NO. CARNET")
        ask.assert_called_once()
    worker.assert_not_called()


def test_single_correction_does_not_block_the_window(page):
    _select_rows(page, [1])
    captured = []
    editor = Mock()
    editor.exec.return_value = app.QDialog.Accepted
    editor.values.return_value = {"diagnosis": "DOLOR", "expected_diagnosis": "FIEBRE"}
    with (
        patch.object(lists_page, "MonthlyReceiptEditorDialog", return_value=editor),
        patch.object(app, "update_monthly_batch_receipt_export_data") as update,
        patch.object(page, "_start_monthly_worker", side_effect=lambda *a: captured.extend(a)),
    ):
        page.edit_selected_patient()
        update.assert_not_called()
        assert page._patients_loading
        assert page.patients_loading_label.text() == "Guardando corrección…"
        with patch.object(
            app, "load_monthly_batch_workspace", return_value=page.workspace_for_test
        ):
            result = captured[0]()
    assert update.call_args.args[1] == 2
    assert update.call_args.kwargs["diagnosis"] == "DOLOR"
    with patch.object(app, "FloatingToast", _Toast):
        captured[1](result)
    assert [r["recibo_id"] for r in page._selected_receipts()] == [2]


def test_worker_failure_reloads_what_was_already_saved(page):
    _select_rows(page, [0])
    with (
        patch.object(app.QMessageBox, "question", return_value=QMessageBox.Yes),
        patch.object(
            app,
            "update_monthly_batch_receipt_export_data",
            side_effect=ConnectionError("sin conexión"),
        ),
        patch.object(page, "_start_monthly_worker", side_effect=run_worker_now),
        patch.object(page, "load_selected_batch") as reload,
        patch.object(app.QMessageBox, "critical") as error,
    ):
        page.change_selected_document_type("CÉDULA")
    assert error.call_args.args[2] == "sin conexión"
    reload.assert_called_once()
    assert not page._patients_loading


def test_saved_corrections_are_timed_in_the_log(page, caplog):
    _select_rows(page, [0, 1])
    caplog.set_level("INFO", logger="hospital.billing.monthly")
    with (
        patch.object(app.QMessageBox, "question", return_value=QMessageBox.Yes),
        patch.object(app, "update_monthly_batch_receipt_export_data"),
        patch.object(
            app, "load_monthly_batch_workspace", return_value=page.workspace_for_test
        ),
        patch.object(page, "_start_monthly_worker", side_effect=run_worker_now),
        patch.object(app, "FloatingToast", _Toast),
    ):
        page.change_selected_document_type("CÉDULA")
    [record] = [r for r in caplog.records if "MONTHLY_CORRECTIONS_SAVED" in r.getMessage()]
    assert "count=2 saved=2 failed=0" in record.getMessage()
