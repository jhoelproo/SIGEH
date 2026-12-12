"""Enter the amounts SENASA shows in its «Plan» column and add them to the receipt."""

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from billing_money import money, sum_money
from self_pay_billing import form_coverage
from senasa_plan import (
    GROUPED_CATEGORIES,
    ROOM_CATEGORY,
    ROOM_CONCEPT,
    insurer_has_plan,
    is_plan_line,
    plan_line_name,
)

MAX_PLAN_AMOUNT = 1_000_000


class PlanAmountSpin(QDoubleSpinBox):
    """Money field that scrolling over the table cannot change."""

    def __init__(self, amount, parent=None):
        super().__init__(parent)
        self.setLocale(QLocale.c())
        self.setGroupSeparatorShown(False)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setDecimals(2)
        self.setRange(0, MAX_PLAN_AMOUNT)
        self.setValue(float(amount))
        self.setMinimumHeight(34)

    def wheelEvent(self, event):
        event.ignore()


class PlanAmountsDialog(QDialog):
    """Same columns as the SENASA authorization, so both can be compared."""

    def __init__(self, concepts, parent=None):
        super().__init__(parent)
        self.concepts = concepts
        self.setWindowTitle("Montos del plan SENASA")
        self.resize(760, 600)
        layout = QVBoxLayout(self)
        title = QLabel("Montos del plan SENASA")
        title.setObjectName("ModernTitle")
        layout.addWidget(title)
        hint = QLabel(
            "Escriba lo que SENASA muestra en la columna «Plan» para toda la línea. "
            "Deje 0.00 si el plan no cubre nada. No incluya el copago."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(len(concepts) + 1, 4)
        self.table.setObjectName("ModernDataTable")
        self.table.setHorizontalHeaderLabels(("Concepto", "PDSS", "Plan", "Total"))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self.table.setColumnWidth(column, 124)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setMinimumSectionSize(46)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setTabKeyNavigation(False)
        self.editors = []
        for row, concept in enumerate(concepts):
            self._text(row, 0, concept["label"])
            self._text(row, 1, f"{concept['pdss']:,.2f}")
            editor = PlanAmountSpin(concept["plan"], self.table)
            editor.setAccessibleName(f"Plan de {concept['label']}")
            editor.valueChanged.connect(self._refresh_totals)
            self.table.setCellWidget(row, 2, editor)
            self.editors.append(editor)
        self._text(len(concepts), 0, "Total del recibo", bold=True)
        layout.addWidget(self.table, 1)
        check = QLabel("Compare estos totales con los de SENASA antes de aplicar.")
        check.setWordWrap(True)
        layout.addWidget(check)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Aplicar al recibo")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh_totals()
        if self.editors:
            self.editors[0].setFocus()
            self.editors[0].selectAll()

    def _text(self, row, column, text, *, bold=False):
        item = QTableWidgetItem(text)
        item.setToolTip(text)
        if column:
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        font = item.font()
        font.setBold(bold)
        item.setFont(font)
        self.table.setItem(row, column, item)

    def amounts(self):
        return [money(editor.value()) for editor in self.editors]

    def _refresh_totals(self):
        amounts = self.amounts()
        for row, (concept, amount) in enumerate(zip(self.concepts, amounts)):
            self._text(row, 3, f"{concept['pdss'] + amount:,.2f}")
        pdss = sum_money(concept["pdss"] for concept in self.concepts)
        plan = sum_money(amounts)
        for column, value in ((1, pdss), (2, plan), (3, pdss + plan)):
            self._text(len(self.concepts), column, f"{value:,.2f}", bold=True)


def _rows(window):
    """(category, name, quantity, subtotal) of every line in the receipt."""
    table = window.cart_table
    return [
        (
            table.item(row, 0).text().split(" ")[-1],
            table.item(row, 1).text(),
            window._cart_quantity_value(row),
            money(table.item(row, 4).text().replace("$", "").replace(",", "")),
        )
        for row in range(table.rowCount())
    ]


def plan_concepts(window):
    """Receipt charges arranged like SENASA: the room, services and two groups."""
    rows = _rows(window)
    plans = {
        (category, name): total
        for category, name, _quantity, total in rows
        if is_plan_line(name)
    }
    charges = [row for row in rows if not is_plan_line(row[1])]
    concepts = []

    def add(category, concept, label, pdss):
        plan = plans.get((category, plan_line_name(concept)), money(0))
        concepts.append(
            {
                "category": category,
                "concept": concept,
                "label": label,
                "pdss": pdss,
                "plan": plan,
            }
        )

    room = money(window.sala_spin.value())
    if room > 0:
        add(ROOM_CATEGORY, ROOM_CONCEPT, "Sala de emergencia o consulta", room)
    for category, name, quantity, total in charges:
        if category not in GROUPED_CATEGORIES:
            label = name if quantity == 1 else f"{name} (× {quantity})"
            add(category, name, label, total)
    for group in GROUPED_CATEGORIES:
        totals = [row[3] for row in charges if row[0] == group]
        if totals:
            add(group, group, f"{group} (todos)", sum_money(totals))
    return concepts


def has_plan(window) -> bool:
    return insurer_has_plan(getattr(window, "current_ars", ""), form_coverage(window))


def clear_plan_lines(window) -> int:
    """Remove every plan amount; return how many there were."""
    table = window.cart_table
    rows = [
        row
        for row in range(table.rowCount())
        if table.item(row, 1) is not None and is_plan_line(table.item(row, 1).text())
    ]
    for row in reversed(rows):
        table.removeRow(row)
    return len(rows)


def apply_plan_amounts(window, concepts, amounts) -> None:
    """Replace the plan lines, each one right below the charge it complements."""
    clear_plan_lines(window)
    for concept, amount in zip(concepts, amounts):
        if amount <= 0:
            continue
        category, name = concept["category"], concept["concept"]
        below = [
            row
            for row, line in enumerate(_rows(window))
            if line[0] == category and (name == category or line[1] == name)
        ]
        window.insert_or_increment_cart_item(
            category,
            plan_line_name(name),
            float(amount),
            1,
            at_row=below[-1] + 1 if below else 0,
        )


def prune_plan_lines(window) -> None:
    """Drop plan amounts whose charge was removed from the receipt."""
    concepts = plan_concepts(window)
    if sum(is_plan_line(row[1]) for row in _rows(window)):
        apply_plan_amounts(window, concepts, [item["plan"] for item in concepts])


def open_plan_dialog(window) -> bool:
    if not has_plan(window) or getattr(window, "receipt_read_only", False):
        return False
    concepts = plan_concepts(window)
    if not concepts:
        return False
    dialog = PlanAmountsDialog(concepts, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    apply_plan_amounts(window, concepts, dialog.amounts())
    return True


def _stored_plan(table):
    return sum_money(
        table.item(row, 4).text().replace("$", "").replace(",", "")
        for row in range(table.rowCount())
        if table.item(row, 1) is not None and is_plan_line(table.item(row, 1).text())
    )


def refresh_plan_button(window) -> None:
    button = getattr(window, "btn_plan_amounts", None)
    if button is None:
        return
    button.setVisible(has_plan(window))
    button.setEnabled(not getattr(window, "receipt_read_only", False))
    plan = _stored_plan(window.cart_table)
    button.setText(f"Plan: RD$ {plan:,.2f}" if plan else "Montos del plan")
