"""Receipt table: readable money and column order (UX phase 1)."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QTableWidget

from billing_items_design import receipt_money_text
from billing_responsive import fit_receipt_item_column


@pytest.mark.parametrize(
    "stored, shown",
    [
        ("$7.20", "RD$ 7.20"),
        ("RD$ 7.20", "RD$ 7.20"),  # used to render as "RDRD$  7.20"
        ("RD$1,250.00", "RD$ 1,250.00"),
        ("", ""),
        ("Incluido", "Incluido"),
    ],
)
def test_receipt_amounts_carry_a_single_currency_prefix(stored, shown):
    assert receipt_money_text(stored) == shown


def visual_order(table):
    header = table.horizontalHeader()
    return [header.logicalIndex(position) for position in range(table.columnCount())]


def test_narrow_receipt_keeps_quantity_price_subtotal_together(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    # Logical columns: 0 Categoría, 1 Ítem, 2 Cant., 3 Precio, 4 Subtotal, 5 Acciones.
    table = QTableWidget(0, 6)
    table.show()
    table.resize(400, 300)
    app.processEvents()
    fit_receipt_item_column(table)
    assert visual_order(table) == [1, 2, 3, 4, 5, 0]
    table.resize(1000, 300)
    app.processEvents()
    fit_receipt_item_column(table)
    assert visual_order(table) == [1, 0, 2, 3, 4, 5]
    table.close()
