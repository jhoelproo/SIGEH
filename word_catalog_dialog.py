"""Show the lines in doubt of a Word price list before anything is saved."""

from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from sigeh_visual_theme import apply_button_role, owner_is_dark


class WordCatalogReviewDialog(QDialog):
    def __init__(self, catalog, parent=None):
        super().__init__(parent)
        self.chosen = []
        clear = [item for item in catalog.items if not item.doubt]
        doubtful = [item for item in catalog.items if item.doubt]
        self.setWindowTitle("Revisar antes de importar")
        self.resize(760, 460)
        layout = QVBoxLayout(self)
        hint = QLabel(
            f"Artículos con precio claro: {len(clear)}. Con precio dudoso: {len(doubtful)}. "
            f"Líneas que no se pueden importar: {len(catalog.left_out)}.\n"
            "Todavía no se ha guardado nada."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        rows = [(item.name, f"{item.price:,.2f}", item.doubt) for item in doubtful]
        rows += [(line, "No se importa", reason) for line, reason in catalog.left_out]
        self.table = QTableWidget(len(rows), 3)
        self.table.setObjectName("ModernDataTable")
        self.table.setHorizontalHeaderLabels(("Artículo o línea", "Precio", "Qué revisar"))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        for row, (text, price, reason) in enumerate(rows):
            for column, value in enumerate((text, price, reason[:1].upper() + reason[1:])):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(row, column, item)
            self.table.item(row, 1).setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        layout.addLayout(buttons)
        options = [("Cancelar", "neutral", [])]
        if doubtful:
            options.append(("Importar todo", "warning", catalog.items))
        if clear:
            label = "Importar sin los dudosos" if doubtful else "Importar lo demás"
            options.append((label, "success", clear))
        for label, role, items in options:
            button = QPushButton(label)
            apply_button_role(button, role, is_dark=owner_is_dark(parent))
            button.setAutoDefault(False)
            button.clicked.connect(partial(self._choose, items))
            buttons.addWidget(button)
        buttons.itemAt(1).widget().setFocus()

    def _choose(self, items):
        self.chosen = items
        self.accept()


def review_word_catalog(parent, catalog):
    """Return the items that the person decides to save, none when cancelled."""
    dialog = WordCatalogReviewDialog(catalog, parent)
    dialog.exec()
    return dialog.chosen
