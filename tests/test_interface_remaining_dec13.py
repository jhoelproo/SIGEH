"""Remaining interface items of 2026-12-13: receipt names, arrows, inspector."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

from admin_workspace_design import RecordInspector, admin_table
from receipt_history_design import tinted_icon


def _app():
    return QApplication.instance() or QApplication([])


def test_tinted_icon_paints_the_glyph_in_the_theme_color():
    _app()
    source = QPixmap(16, 16)
    source.fill(QColor("#000000"))
    image = tinted_icon(QIcon(source), "#E5EEF8").pixmap(16, 16).toImage()
    assert image.pixelColor(8, 8).name().upper() == "#E5EEF8"


def test_inspector_keeps_plain_field_lines_and_escapes_values():
    _app()
    table = QTableWidget(1, 2)
    table.setHorizontalHeaderLabels(["Usuario", "Nombre"])
    table.setItem(0, 0, QTableWidgetItem("qa_ana"))
    table.setItem(0, 1, QTableWidgetItem("<b>ANA</b> & CO"))
    admin_table(table, {0: 100})
    assert not table.showGrid()
    inspector = RecordInspector(table, "Usuario", "Selecciona un usuario.")
    assert inspector.record.toPlainText() == "Selecciona un usuario."
    table.selectRow(0)
    assert inspector.record.toPlainText().splitlines() == [
        "Usuario · qa_ana",
        "Nombre · <b>ANA</b> & CO",
    ]
    table.clearSelection()
    assert inspector.record.toPlainText() == "Selecciona un usuario."
