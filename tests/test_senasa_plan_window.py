"""Plan amounts on the real billing window, with SENASA's own example."""

from decimal import Decimal

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

import CALCULOS_QT as app
import senasa_plan_dialog as plan_ui
from senasa_plan import is_plan_line, plan_line_name
from tests.test_mainwindow_viewport_oct08 import main_window as main_window

PDSS_LINES = (
    ("Laboratorios", "HEMOGRAMA", 86.94),
    ("Laboratorios", "GLUCOSA", 83.46),
    ("Laboratorios", "UROANALISIS", 83.46),
    ("Laboratorios", "TEST O SULLIVAN", 83.46),
    ("Medicamentos", "DICLOFENAC", 100.00),
    ("Medicamentos", "SUERO", 32.30),
    ("Materiales", "JERINGA", 23.13),
)
PLAN = {"HEMOGRAMA": "113.42", "TEST O SULLIVAN": "76.83"}


@pytest.fixture
def window(main_window):
    for name in ("SENASA PENSIONADOS", "SENASA CONTRIBUTIVO", "HUMANO"):
        app.ARS_RUNTIME_CACHE.put(
            name, {"ars_id": 7, "sala_emergencia": 460, "catalogs": {}}
        )
        main_window.ars_combo.addItem(name)
    main_window.ars_combo.setCurrentText("SENASA PENSIONADOS")
    QTest.qWait(50)
    for category, name, price in PDSS_LINES:
        main_window.insert_or_increment_cart_item(category, name, price, 1)
    main_window._sync_ars_lock_with_cart()
    main_window.update_totals()
    return main_window


def enter(window, monkeypatch, amounts):
    """Fill in the dialog by concept, as the operator does, and accept it."""

    def accept(dialog):
        for concept, editor in zip(dialog.concepts, dialog.editors):
            if concept["concept"] in amounts:
                editor.setValue(float(amounts[concept["concept"]]))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(plan_ui.PlanAmountsDialog, "exec", accept)
    window.btn_plan_amounts.click()


def names(window):
    table = window.cart_table
    return [table.item(row, 1).text() for row in range(table.rowCount())]


def test_example_totals_match_senasa(window, monkeypatch):
    assert window.lbl_total.text() == "Total: RD$ 952.75"
    enter(window, monkeypatch, PLAN)
    assert window.lbl_total.text() == "Total: RD$ 1,143.00"
    assert window.btn_plan_amounts.text() == "Plan: RD$ 190.25"
    listed = names(window)
    assert listed[listed.index("HEMOGRAMA") + 1] == plan_line_name("HEMOGRAMA")


def test_dialog_shows_the_same_columns_and_totals(window):
    concepts = plan_ui.plan_concepts(window)
    dialog = plan_ui.PlanAmountsDialog(concepts, window)
    for concept, editor in zip(concepts, dialog.editors):
        editor.setValue(float(PLAN.get(concept["concept"], 0)))
    last = dialog.table.rowCount() - 1
    assert [dialog.table.item(last, column).text() for column in (1, 2, 3)] == [
        "952.75",
        "190.25",
        "1,143.00",
    ]
    assert {item["label"]: item["pdss"] for item in concepts}[
        "Medicamentos (todos)"
    ] == Decimal("132.30")
    dialog.deleteLater()


def test_reopening_keeps_amounts_and_zero_removes_them(window, monkeypatch):
    enter(window, monkeypatch, PLAN)
    enter(window, monkeypatch, {})
    assert window.lbl_total.text() == "Total: RD$ 1,143.00"
    enter(window, monkeypatch, {"HEMOGRAMA": 0, "TEST O SULLIVAN": 0})
    assert window.lbl_total.text() == "Total: RD$ 952.75"
    assert not any(map(is_plan_line, names(window)))


def test_removing_a_charge_removes_its_plan(window, monkeypatch):
    enter(window, monkeypatch, {**PLAN, "Materiales": 4, "Sala": 10})
    window._remove_cart_row(names(window).index("HEMOGRAMA"))
    window._remove_cart_row(names(window).index("JERINGA"))
    assert [name for name in names(window) if is_plan_line(name)] == [
        plan_line_name("Sala"),
        plan_line_name("TEST O SULLIVAN"),
    ]


def test_plan_quantity_cannot_change(window, monkeypatch):
    enter(window, monkeypatch, PLAN)
    row = names(window).index(plan_line_name("HEMOGRAMA"))
    window._cart_quantity_editor(row).setValue(5)
    assert window._cart_quantity_value(row) == 1
    assert window.lbl_total.text() == "Total: RD$ 1,143.00"


def test_button_only_for_insured_senasa(window):
    assert not window.btn_plan_amounts.isHidden()
    window.reset_all()
    window.ars_combo.setCurrentText("HUMANO")
    QTest.qWait(50)
    assert window.btn_plan_amounts.isHidden()
    window.ars_combo.setCurrentText("SENASA CONTRIBUTIVO")
    QTest.qWait(50)
    assert not window.btn_plan_amounts.isHidden()
    window.coverage_combo.setCurrentText("No asegurado")
    QTest.qWait(50)
    assert window.current_ars == "SENASA CONTRIBUTIVO"
    assert window.btn_plan_amounts.isHidden()


def test_changing_insurer_or_coverage_discards_the_plan(window, monkeypatch):
    window.reset_all()
    window.ars_combo.setCurrentText("SENASA CONTRIBUTIVO")
    QTest.qWait(50)
    window.insert_or_increment_cart_item("Medicamentos", "SUERO", 30, 1)
    enter(window, monkeypatch, {"Medicamentos": 12})
    assert plan_line_name("Medicamentos") in names(window)
    window.ars_combo.setCurrentText("HUMANO")
    assert names(window) == ["SUERO"]
    window.ars_combo.setCurrentText("SENASA CONTRIBUTIVO")
    QTest.qWait(50)
    enter(window, monkeypatch, {"Medicamentos": 12})
    window.coverage_combo.setCurrentText("No asegurado")
    assert names(window) == ["SUERO"]


def test_admin_insurer_correction_drops_the_previous_plan(window, monkeypatch):
    from receipt_ars_correction import reprice_cart

    enter(window, monkeypatch, PLAN)
    catalogs = {}
    for category, name, price in PDSS_LINES:
        catalogs.setdefault(category, {})[name] = price * 2
    monkeypatch.setattr(window, "universal", catalogs)
    reprice_cart(window, {"catalogs": catalogs}, lambda _category, price: price)
    assert names(window) == [name for _category, name, _price in PDSS_LINES]


def test_read_only_receipt_cannot_open_the_dialog(window, monkeypatch):
    window._set_receipt_read_only_mode(True)
    opened = []
    monkeypatch.setattr(
        plan_ui.PlanAmountsDialog, "exec", lambda dialog: opened.append(dialog)
    )
    assert not window.btn_plan_amounts.isEnabled()
    window.edit_plan_amounts()
    assert opened == []
