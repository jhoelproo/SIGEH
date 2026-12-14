"""Billing catalog rows show the presentation on a second line under the name."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QListWidgetItem, QPushButton, QToolButton

import CALCULOS_QT as app
from billing_items_design import items_styles
from catalog_item_presentation import display_case
from catalog_workspace_design import RECOMMENDATION_ROLE, CatalogNameLabel
from tests.test_workspace_design import catalog, qt  # noqa: F401

FULL = "DICLOFENACO SÓDICO INYECTABLE IM 25 MG/ML, AMPOLLA 3 ML"
TITLE = "Diclofenaco sódico"
DETAIL = "Inyectable IM 25 MG/ML · ampolla 3 ML"


def new_row(catalog, qt, name=FULL, category="Medicamentos", width=620, suggestion=None):
    widget = catalog.window.source_lists[category]
    item = QListWidgetItem(name)
    item.setData(Qt.UserRole, (name, 12.5))
    item.setData(app.CATALOG_CATEGORY_ROLE, category)
    item.setData(app.CATALOG_FAVORITE_ROLE, False)
    if suggestion:
        item.setData(RECOMMENDATION_ROLE, suggestion)
    widget.addItem(item)
    row = catalog.row_widget(widget, item)
    row.resize(width, 44)
    row.show()
    qt.processEvents()
    return widget, item, row


def lines(row):
    return (
        row.findChild(CatalogNameLabel, "CatalogItemName"),
        row.findChild(CatalogNameLabel, "CatalogItemDetail"),
    )


def box(row, control):
    origin = control.mapTo(row, QPoint(0, 0))
    return origin.x(), origin.y(), origin.x() + control.width(), origin.y() + control.height()


def test_medication_shows_name_above_and_presentation_below(catalog, qt):
    _widget, item, row = new_row(catalog, qt)
    name, detail = lines(row)
    assert (name.text(), detail.text()) == (TITLE, DETAIL)
    assert name.toolTip() == detail.toolTip() == FULL
    assert name.isVisible() and detail.isVisible()
    left, top, right, bottom = box(row, name)
    detail_left, detail_top, detail_right, detail_bottom = box(row, detail)
    assert detail_left == left and detail_top >= bottom
    star = row.findChild(QToolButton, "DesignStar")
    price = row.findChild(QLabel, "CatalogPrice")
    assert box(row, star)[2] <= left
    assert max(right, detail_right) <= box(row, price)[0]
    assert 0 <= top and detail_bottom <= row.height()
    assert row.height() == item.sizeHint().height() == 54
    assert detail.font().pointSizeF() <= name.font().pointSizeF()
    row.close()


def test_stored_name_search_text_favorite_and_receipt_keep_the_full_name(catalog, qt):
    widget, item, row = new_row(catalog, qt)
    assert item.text() == FULL
    assert item.data(Qt.UserRole) == (FULL, 12.5)
    calls = []
    widget.favoriteToggled.connect(lambda *args: calls.append(args))
    QTest.mouseClick(row.findChild(QToolButton, "DesignStar"), Qt.LeftButton)
    assert calls == [(FULL, 12.5, True)]
    add = row.findChild(QPushButton, "DesignAdd")
    assert add.toolTip() == f"Añadir {FULL} al recibo"
    QTest.mouseClick(add, Qt.LeftButton)
    catalog.window.add_selected_item.assert_called_once_with(
        category_override="Medicamentos"
    )
    assert widget.currentItem() is item
    row.close()


def test_order_of_the_list_still_follows_the_full_name(catalog, qt):
    widget = catalog.current_list()
    for name in ("ZINC 500 MG", "ACETAMINOFÉN 500 MG"):
        item = QListWidgetItem(name)
        item.setData(Qt.UserRole, (name, 1.0))
        item.setData(app.CATALOG_CATEGORY_ROLE, "Medicamentos")
        item.setData(app.CATALOG_FAVORITE_ROLE, False)
        widget.addItem(item)
    catalog.filled(widget)
    names = [widget.item(i).data(Qt.UserRole)[0] for i in range(widget.count())]
    assert names[0] == "Medicamento 29"
    assert names[1] == "ACETAMINOFÉN 500 MG" and names[-1] == "ZINC 500 MG"
    shown = lines(widget.itemWidget(widget.item(1)))
    assert (shown[0].text(), shown[1].text()) == ("Acetaminofén", "500 MG")


@pytest.mark.parametrize(
    "name,category",
    [
        ("AMBROXOL", "Medicamentos"),
        ("METAMIZOL DIPIRONA", "Medicamentos"),
        ("JERINGA 5 ML", "Materiales"),
        ("SONDA DE 2 VÍAS (CALIBRE 10)", "Materiales"),
    ],
)
def test_rows_without_presentation_keep_one_line_and_their_height(
    catalog, qt, name, category
):
    _widget, item, row = new_row(catalog, qt, name=name, category=category)
    label, detail = lines(row)
    assert detail is None
    assert label.toolTip() == name
    assert label.text() == display_case(name)
    assert row.height() == item.sizeHint().height() == 44
    row.close()


def test_narrow_row_keeps_both_lines_above_price_and_action(catalog, qt):
    long_name = "CLARITROMICINA POLVO PARA SUSPENSIÓN ORAL 250 MG/5 ML, FRASCO 60 ML"
    _widget, item, row = new_row(catalog, qt, name=long_name, width=300)
    name, detail = lines(row)
    price = row.findChild(QLabel, "CatalogPrice")
    add = row.findChild(QPushButton, "DesignAdd")
    assert row.compact and item.sizeHint().height() == 74
    assert box(row, name)[3] <= box(row, detail)[1]
    assert box(row, detail)[3] <= min(box(row, price)[1], box(row, add)[1])
    assert box(row, add)[3] <= row.height()
    assert detail.fontMetrics().horizontalAdvance(detail.text()) <= detail.width()
    assert detail.full_name == "Polvo para suspensión oral 250 MG/5 ML · frasco 60 ML"
    assert detail.text() != detail.full_name and detail.text().endswith("…")
    assert name.text() == "Claritromicina"
    assert name.toolTip() == detail.toolTip() == long_name
    row.close()


def test_recommended_medication_lists_badge_name_presentation_and_diagnosis(
    catalog, qt
):
    _widget, item, row = new_row(
        catalog, qt, suggestion={"rank": 0, "diagnoses": ["Lumbalgia"]}
    )
    name, detail = lines(row)
    badge, diagnosis, painted_name = row.recommendation_labels
    assert painted_name is name and row.recommended
    tops = [box(row, label)[1] for label in (badge, name, detail, diagnosis)]
    assert tops == sorted(tops) and len(set(tops)) == 4
    assert (name.text(), detail.text()) == (TITLE, DETAIL)
    assert diagnosis.text() == "Para: Lumbalgia"
    assert box(row, diagnosis)[3] <= row.height()
    assert item.sizeHint().height() == 74
    catalog.apply_theme(False)
    row.close()


@pytest.mark.parametrize("dark", [True, False])
def test_presentation_line_is_styled_quieter_by_the_card_sheet(catalog, qt, dark):
    sheet = items_styles(dark)
    assert "QWidget#DesignCatalogRow QLabel#CatalogItemDetail" in sheet
    assert 'QWidget#DesignCatalogRow[selected="true"] QLabel#CatalogItemDetail' in sheet
    surface = catalog.header.window()
    surface.setStyleSheet(sheet)
    _widget, _item, row = new_row(catalog, qt)
    row.setParent(surface)
    row.show()
    qt.processEvents()
    name, detail = lines(row)
    assert detail.styleSheet() == name.styleSheet() == ""
    assert detail.font().pointSizeF() < name.font().pointSizeF()
    assert detail.font().weight() < name.font().weight()
    assert detail.palette().color(detail.foregroundRole()) != name.palette().color(
        name.foregroundRole()
    )
    row.close()
