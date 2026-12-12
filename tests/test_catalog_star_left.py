"""The favorite star leads every billing catalog row, before the item name."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton, QToolButton

from catalog_workspace_design import CatalogNameLabel, CatalogRow
from tests.test_workspace_design import catalog, qt  # noqa: F401


def shown_row(catalog, qt, index=0, width=520, suggestion=None):
    """One real row of the list, shown alone at the requested width."""
    widget = catalog.current_list()
    item = widget.item(index)
    if suggestion:
        from catalog_workspace_design import RECOMMENDATION_ROLE

        item.setData(RECOMMENDATION_ROLE, suggestion)
    row = catalog.row_widget(widget, item)
    row.resize(width, 44)
    row.show()
    qt.processEvents()
    return row


def shown_list(catalog, qt):
    """The whole catalog on screen, short enough to need no scroll bar."""
    surface = catalog.header.window()
    catalog.size.setCurrentText("8")
    surface.resize(560, 1000)
    surface.show()
    qt.processEvents()
    widget = catalog.current_list()
    widget.doItemsLayout()
    qt.processEvents()
    assert not widget.verticalScrollBar().isVisible()
    return surface, widget


def parts(row):
    return (
        row.findChild(QToolButton, "DesignStar"),
        row.findChild(CatalogNameLabel, "CatalogItemName"),
        row.findChild(QLabel, "CatalogPrice"),
        row.findChild(QPushButton, "DesignAdd"),
    )


def left(row, control):
    return control.mapTo(row, QPoint(0, 0)).x()


def right(row, control):
    return left(row, control) + control.width()


@pytest.mark.parametrize("width", [320, 339, 340, 520, 900])
def test_star_is_the_first_control_of_the_row_at_every_width(catalog, qt, width):
    row = shown_row(catalog, qt, width=width)
    star, name, price, add = parts(row)
    assert all(control.isVisible() for control in (star, name, price, add))
    assert left(row, star) == row.grid.contentsMargins().left()
    assert right(row, star) <= left(row, name)
    assert right(row, star) <= left(row, price)
    assert right(row, price) <= left(row, add)
    assert right(row, add) <= row.width()
    if not row.compact:
        assert right(row, name) <= left(row, price)
    row.close()


def test_star_stays_first_when_a_row_changes_between_wide_and_narrow(catalog, qt):
    row = shown_row(catalog, qt, width=520)
    star, name, _price, _add = parts(row)
    for width in (300, 520, 300):
        row.resize(width, row.height())
        qt.processEvents()
        assert row.compact is (width < 340)
        assert right(row, star) <= left(row, name)
        assert left(row, star) == row.grid.contentsMargins().left()
    row.close()


def test_star_leads_a_recommended_row_too(catalog, qt):
    row = shown_row(
        catalog, qt, suggestion={"rank": 0, "diagnoses": ["Gastroenteritis"]}
    )
    star, name, price, add = parts(row)
    assert row.recommended
    labels = [label for label in row.findChildren(QLabel) if label is not price]
    assert len(labels) == 3
    assert all(right(row, star) <= left(row, label) for label in labels)
    assert right(row, name) <= left(row, price) <= left(row, add)
    row.close()


def test_left_star_still_marks_and_unmarks_the_favorite(catalog, qt):
    widget = catalog.current_list()
    calls = []
    widget.favoriteToggled.connect(lambda *args: calls.append(args))
    favorite = widget.itemWidget(widget.item(0)).findChild(QToolButton, "DesignStar")
    plain = widget.itemWidget(widget.item(1)).findChild(QToolButton, "DesignStar")
    assert (favorite.text(), favorite.toolTip()) == ("★", "Quitar de favoritos")
    assert (plain.text(), plain.toolTip()) == ("☆", "Agregar a favoritos")
    QTest.mouseClick(favorite, Qt.LeftButton)
    QTest.mouseClick(plain, Qt.LeftButton)
    assert calls == [("Medicamento 29", 71.0, False), ("Medicamento 00", 100.0, True)]
    catalog.window.add_selected_item.assert_not_called()


def test_name_heading_starts_where_the_names_start(catalog, qt):
    surface, widget = shown_list(catalog, qt)
    row = widget.itemWidget(widget.item(0))
    assert isinstance(row, CatalogRow) and not row.compact
    _star, name, price, _add = parts(row)
    heading = catalog.header.findChild(QLabel, "CatalogNameHeading")
    price_heading = next(
        label for label in catalog.header.findChildren(QLabel) if label is not heading
    )

    def x(control):
        return control.mapTo(surface, QPoint(0, 0)).x()

    assert x(heading) == x(name)
    assert x(price_heading) == x(price)
    assert price_heading.width() == price.width()


def test_right_edge_of_a_native_row_no_longer_toggles_the_favorite(catalog, qt):
    _surface, widget = shown_list(catalog, qt)
    calls = []
    widget.favoriteToggled.connect(lambda *args: calls.append(args))
    rect = widget.visualItemRect(widget.item(1))
    edge = QPoint(widget.viewport().width() - 2, rect.center().y())
    assert widget.itemAt(edge) is widget.item(1)
    assert widget.childAt(widget.viewport().mapTo(widget, edge)) is widget.itemWidget(
        widget.item(1)
    )
    QTest.mouseClick(widget.viewport(), Qt.LeftButton, pos=edge)
    assert calls == []
    assert widget.currentItem() is widget.item(1)
    QTest.mouseMove(widget.viewport(), edge)
    assert widget.viewport().cursor().shape() == Qt.ArrowCursor
