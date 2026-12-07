"""Server-side receipt amounts and medication markup (audit F2, v1.3.18).

Full ``db_init`` schema on the disposable PostgreSQL fixture; synthetic data; never production.
"""

import pytest

import CALCULOS_QT as app
from tests.test_receipt_optional_uuid_postgres import receipts, save, server  # noqa: F401

MEDICATION = ("Medicamentos", [("PARACETAMOL", 25, 2, 50, "Medicamentos")])
PROCEDURE = ("Procedimientos", [("PRUEBA", 100, 1, 100, "Procedimientos")])


def receipt_count():
    with app.db_connect() as con:
        return con.execute("SELECT COUNT(*) FROM recibos").fetchone()[0]


def markup_version():
    with app.db_connect() as con:
        return con.execute(
            "SELECT version FROM billing_pricing_settings WHERE setting_key=%s",
            (app.MEDICATION_MARKUP_SETTING_KEY,),
        ).fetchone()[0]


def admin_changes_markup():
    with app.db_connect() as con:
        con.execute(
            """UPDATE billing_pricing_settings
                  SET numeric_value=40,version=version+1
                WHERE setting_key=%s""",
            (app.MEDICATION_MARKUP_SETTING_KEY,),
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"total": 101},  # total = room + items + 1
        {"sala": 50, "total": 100},  # room not counted in the total
        {"grouped": [("Procedimientos", [("PRUEBA", 100, 2, 100, "Procedimientos")])]},
    ],
    ids=["total", "room", "subtotal"],
)
def test_ars_receipt_with_inconsistent_amounts_is_rejected(receipts, changes):
    with pytest.raises(ValueError, match="no coincide"):
        save(**changes)
    assert receipt_count() == 0


def test_consistent_ars_receipt_is_saved(receipts):
    assert save(sala=50, total=150) > 0


def test_medications_priced_with_an_old_markup_are_rejected(receipts):
    priced_with = markup_version()
    admin_changes_markup()
    with pytest.raises(app.StaleMedicationMarkup, match="40.00%"):
        save(grouped=[MEDICATION], total=50, medication_markup_version=priced_with)
    assert receipt_count() == 0
    # The station's cache now has the new markup for the repricing.
    assert app.current_medication_markup_version() == priced_with + 1


def test_medications_priced_with_the_current_markup_are_saved(receipts):
    admin_changes_markup()
    assert save(grouped=[MEDICATION], total=50, medication_markup_version=markup_version()) > 0


def test_markup_change_does_not_block_receipts_without_medications(receipts):
    priced_with = markup_version()
    admin_changes_markup()
    assert save(grouped=[PROCEDURE], total=100, medication_markup_version=priced_with) > 0


def test_offline_replays_keep_their_printed_prices(receipts):
    admin_changes_markup()
    # Queued offline receipts are replayed without a version (already handed to the patient).
    assert save(grouped=[MEDICATION], total=50, medication_markup_version=None) > 0


def test_cart_reports_the_oldest_markup_of_newly_added_medications():
    from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

    _app = QApplication.instance() or QApplication([])

    table = QTableWidget(0, 5)
    for version in (None, 7, 5):  # None: row loaded from a saved receipt
        row = table.rowCount()
        table.insertRow(row)
        item = QTableWidgetItem("Medicamentos")
        if version is not None:
            item.setData(app.CART_MARKUP_VERSION_ROLE, version)
        table.setItem(row, 0, item)
    assert app.cart_medication_markup_version(table) == 5
    table.removeRow(2)
    table.removeRow(1)
    assert app.cart_medication_markup_version(table) is None
