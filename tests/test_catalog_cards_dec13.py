"""Catalog rows as cards: receipt badge and the keyboard add on the pager line."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from tests.test_mainwindow_viewport_oct08 import main_window  # noqa: F401


def _badge(window, index):
    listing = window.catalog_workspace.current_list()
    row = listing.itemWidget(listing.item(index))
    return row.findChild(QLabel, "CatalogCartBadge")


def test_badge_follows_the_quantity_in_the_receipt(main_window):
    window = main_window
    name = window.catalog_workspace.current_list().item(1).data(Qt.UserRole)[0]
    assert _badge(window, 1) is None
    window.insert_or_increment_cart_item("Medicamentos", name, 11.0, 2)
    window.update_totals()
    QTest.qWait(50)
    badge = _badge(window, 1)
    assert badge.isVisible() and badge.text() == "×2"
    assert _badge(window, 0) is None
    window.insert_or_increment_cart_item("Medicamentos", name, 11.0, 3)
    window.update_totals()
    assert badge.text() == "×5"
    window.cart_table.setRowCount(0)
    window.update_totals()
    assert not badge.isVisible()


def test_keyboard_add_shares_the_pager_line(main_window):
    window = main_window
    footer = window.catalog_workspace.footer
    widgets = [footer.itemAt(index).widget() for index in range(footer.count())]
    assert window.btn_add in widgets
    assert widgets.index(window.btn_add) < widgets.index(window.catalog_workspace.previous)
    assert window.btn_add.isVisible()
    pager = window.catalog_workspace.next.geometry().center().y()
    assert abs(window.btn_add.geometry().center().y() - pager) <= 2
