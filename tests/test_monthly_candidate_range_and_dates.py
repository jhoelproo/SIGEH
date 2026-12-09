"""Candidate range follows the open batch; unreadable service dates are kept."""

import os
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import CALCULOS_QT as app
from monthly_document_type_bulk import document_type_correction_values
from tests import test_monthly_ars_form_state as form_state


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def fixture(qt):
    form_state.MonthlyArsFormStateTests.qt_app = qt
    state = form_state.MonthlyArsFormStateTests()
    state.setUp()
    try:
        yield state
    finally:
        state.tearDown()


def test_opening_a_batch_uses_its_month(fixture):
    fixture._select_id(1)
    assert fixture.page._candidate_date_bounds() == ("2026-07-01", "2026-07-31")
    fixture._select_id(2)
    assert fixture.page.candidate_date_filter.currentData() == "CUSTOM"
    assert fixture.page._candidate_date_bounds() == ("2026-06-01", "2026-06-30")
    assert fixture.page.candidate_date_label.text() == "Filtro activo: 01-06-2026 a 30-06-2026."


def test_reloading_the_same_batch_keeps_the_range_chosen_by_hand(fixture):
    fixture._select_id(1)
    page = fixture.page
    page.candidate_date_from.setDate(app.QDate(2026, 5, 1))
    page.candidate_date_to.setDate(app.QDate(2026, 7, 31))
    fixture._wait_loaded(1)
    page.load_selected_batch()
    fixture._wait_loaded(1)
    assert page._candidate_date_bounds() == ("2026-05-01", "2026-07-31")


def test_the_reload_uses_the_batch_month_bounds(fixture):
    with patch.object(app, "load_monthly_batch_workspace", side_effect=fixture._workspace) as load:
        fixture._select_id(2)
        fixture._wait_loaded(2)
    assert load.call_args.kwargs == {"date_from": "2026-06-01", "date_to": "2026-06-30"}


def _receipt(service_date):
    return {
        "recibo_id": 7,
        "numero": "7",
        "patient_snapshot": "PACIENTE",
        "document_type_snapshot": "NSS",
        "document_number_snapshot": "123",
        "authorization_snapshot": "456",
        "specialty_snapshot": "EMERGENCIOLOGÍA",
        "service_date_snapshot": service_date,
        "ars_snapshot": "SENASA",
        "dx": "",
    }


def test_unreadable_service_date_is_not_replaced_by_today(qt):
    receipt = _receipt("31/02/2026 sin hora")
    dialog = app.MonthlyReceiptEditorDialog(receipt)
    try:
        values = dialog.values()
        assert "service_date" not in values
        assert "expected_service_date" not in values
        assert "no se puede leer" in dialog.service_date.toolTip()
        # Same behaviour as the bulk identification-type change.
        assert values == document_type_correction_values(receipt, "NSS")
    finally:
        dialog.deleteLater()


def test_a_date_chosen_for_an_unreadable_one_is_saved_without_comparison(qt):
    dialog = app.MonthlyReceiptEditorDialog(_receipt(""))
    try:
        dialog.service_date.setDate(app.QDate(2026, 11, 20))
        values = dialog.values()
        assert values["service_date"] == "2026-11-20"
        assert "expected_service_date" not in values
    finally:
        dialog.deleteLater()


def test_readable_service_date_is_sent_with_its_expected_value(qt):
    dialog = app.MonthlyReceiptEditorDialog(_receipt("2026-11-20"))
    try:
        values = dialog.values()
        assert values["service_date"] == "2026-11-20"
        assert values["expected_service_date"] == "2026-11-20"
        assert dialog.service_date.toolTip() == ""
    finally:
        dialog.deleteLater()
