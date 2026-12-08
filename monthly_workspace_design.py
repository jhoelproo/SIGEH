"""Monthly list overview, local status filters and selected-patient details."""

from datetime import date

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QGroupBox,
    QSizePolicy,
    QSplitter,
    QStyle,
    QTableWidgetItem,
    QToolButton,
    QToolTip,
    QHeaderView,
)

from sigeh_visual_theme import visual_theme_tokens

from workspace_design import (
    DetailPanel,
    DetailResponsive,
    metric_row,
    pill,
    replace_workspace_styles,
)
from workspace_selection import RowSelectionChecks
from workspace_accents import (
    MetricCard,
    StatusBadgeDelegate,
    WorkspaceRowDelegate,
    accent_colors,
    apply_metric_theme,
    status_tone,
    style_action,
    style_status_label,
    table_styles,
)


def monthly_row_state(receipt, problems):
    try:
        date.fromisoformat(str(receipt.get("service_date_snapshot") or ""))
    except ValueError:
        return "errors"
    if float(receipt.get("total_snapshot") or 0) <= 0:
        return "errors"
    return "review" if problems else "ready"


def row_matches(table, row, needle, requested_state):
    cells = [table.item(row, column) for column in range(10)]
    searchable = " ".join(item.text() for item in cells if item).casefold()
    state = str(cells[0].data(Qt.UserRole) or "review") if cells[0] else "review"
    states = {"ready": {"ready"}, "errors": {"errors"}, "review": {"review", "errors"}}
    matches = requested_state == "all" or state in states.get(requested_state, set())
    return needle in searchable and matches


PATIENT_HINT = (
    "Doble clic en un paciente para corregir nombre, identificación, fecha, "
    "autorización, especialidad o diagnóstico. El valor proviene del recibo "
    "auditado y no se edita aquí."
)


class BatchCardDelegate(WorkspaceRowDelegate):
    """Paints each batch as two lines: the full ARS, then period and count.

    The model keeps its five columns (ID, Período, ARS, Pacientes, Estado);
    Período and Pacientes are hidden in the narrow navigator and read here.
    """

    def paint(self, painter, option, index):
        styled = self.styled_option(option, index)
        ars_name = styled.text
        styled.text = ""
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, styled, painter, option.widget)
        model = index.model()
        period = str(model.index(index.row(), 1).data() or "")
        patients = str(model.index(index.row(), 3).data() or "0")
        tokens = visual_theme_tokens(self.dark)
        selected = bool(option.state & QStyle.State_Selected)
        primary = tokens["selection_text"] if selected else tokens["text_primary"]
        muted = tokens["selection_text"] if selected else tokens["text_muted"]
        rect = option.rect.adjusted(8, 4, -6, -4)
        half = rect.height() // 2
        painter.save()
        painter.setClipRect(option.rect)
        title_font = QFont("Segoe UI", 9)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor(primary))
        top = QRect(rect.left(), rect.top(), rect.width(), half)
        painter.drawText(
            top,
            Qt.AlignLeft | Qt.AlignVCenter,
            QFontMetrics(title_font).elidedText(ars_name, Qt.ElideRight, top.width()),
        )
        detail_font = QFont("Segoe UI", 8)
        painter.setFont(detail_font)
        painter.setPen(QColor(muted))
        bottom = QRect(rect.left(), rect.top() + half, rect.width(), rect.height() - half)
        status = str(model.index(index.row(), 4).data() or "")
        if status:
            badge_font = QFont("Segoe UI", 7)
            badge_font.setBold(True)
            width = QFontMetrics(badge_font).horizontalAdvance(status) + 14
            badge = QRect(bottom.right() - width, bottom.top() + 2, width, bottom.height() - 3)
            colors = accent_colors(status_tone(status), self.dark)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(QColor(colors["background"]))
            painter.setPen(QColor(colors["start"]))
            painter.drawRoundedRect(badge, 8, 8)
            painter.setFont(badge_font)
            painter.setPen(QColor(colors["foreground"]))
            painter.drawText(badge, Qt.AlignCenter, status)
            bottom.setRight(badge.left() - 6)
            painter.setFont(detail_font)
            painter.setPen(QColor(muted))
        painter.drawText(
            bottom,
            Qt.AlignLeft | Qt.AlignVCenter,
            QFontMetrics(detail_font).elidedText(
                f"{period} · {patients} pac.", Qt.ElideRight, bottom.width()
            ),
        )
        painter.restore()


def _layout_holding(layout, widget):
    """The (sub)layout of ``layout`` that directly holds ``widget``."""
    for position in range(layout.count()):
        item = layout.itemAt(position)
        if item.widget() is widget:
            return layout
        child = item.layout()
        if child is not None:
            found = _layout_holding(child, widget)
            if found is not None:
                return found
    return None


def _empty_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.layout() is not None:
            _empty_layout(item.layout())


class MonthlyWorkspace:
    def __init__(self, page):
        self.page = page
        page.setFont(QFont("Segoe UI", 9))
        self.state = "all"
        # Captions show before any batch is open; the card paints "—" as the
        # value, so empty cards still say what they will count.
        self.counts = {
            key: QLabel(caption)
            for key, caption in (
                ("all", "Total pacientes"),
                ("ready", "Listos"),
                ("review", "Por revisar"),
                ("total", "Total del envío"),
            )
        }
        self.metrics = metric_row(
            self.counts.values(), ("blue", "green", "amber", "purple")
        )
        page.layout().insertWidget(1, self.metrics)
        content = page.steps.widget(1)
        layout = content.layout()
        filters = QHBoxLayout()
        self.buttons = {}
        for key, caption in (
            ("all", "Todos"),
            ("review", "Por revisar"),
            ("ready", "Listos"),
            ("errors", "Con errores"),
        ):
            button = pill(
                caption, lambda _checked=False, value=key: self.select_state(value)
            )
            self.buttons[key] = button
            filters.addWidget(button)
        filters.addStretch(1)
        layout.insertLayout(1, filters)
        self.filters_layout = filters
        self.details = DetailPanel(
            "Detalles del paciente",
            (
                ("state", "Estado en el envío"),
                ("observations", "Observaciones"),
                ("diagnosis", "Diagnóstico del recibo"),
                ("document", "NSS / cédula"),
                ("date", "Fecha de servicio"),
                ("authorization", "Autorización"),
                ("specialty", "Especialidad"),
                ("amount", "Valor"),
            ),
            (("edit", "Corregir datos", page.edit_patient_button.click),),
        )
        index = layout.indexOf(page.patients)
        layout.removeWidget(page.patients)
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(page.patients)
        split.addWidget(self.details)
        split.setStretchFactor(0, 1)
        layout.insertWidget(index, split, 1)
        self.responsive = DetailResponsive(content, self.details, minimum=1250)
        page.patients.itemSelectionChanged.connect(self.update_details)
        page.patients.setColumnCount(11)
        page.patients.setHorizontalHeaderItem(10, QTableWidgetItem("···"))
        page.patients.setColumnWidth(10, 40)
        for column, width in {
            1: 78,
            2: 68,
            3: 78,
            4: 105,
            6: 105,
            7: 105,
            8: 130,
            9: 105,
        }.items():
            page.patients.setColumnWidth(column, width)
        page.patients.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.selection = RowSelectionChecks(page.patients, 11)
        self.status_delegate = StatusBadgeDelegate(page.patients)
        page.patients.setItemDelegateForColumn(1, self.status_delegate)
        self.batch_status_delegate = StatusBadgeDelegate(page.batches)
        page.batches.setItemDelegateForColumn(4, self.batch_status_delegate)
        self.saved_status_delegate = StatusBadgeDelegate(page.saved_batches)
        page.saved_batches.setItemDelegateForColumn(6, self.saved_status_delegate)
        page.patients.setColumnWidth(1, 100)
        page.patients.verticalHeader().setDefaultSectionSize(36)
        self.batch_card_delegate = BatchCardDelegate(page.batches)
        self.compact_layout()
        self.select_state("all")

    # -- layout -------------------------------------------------------------

    def compact_layout(self):
        """Give the patient table the height: one header row, one tool row."""
        self._compact_header()
        self._compact_navigator()
        self._compact_patients_tab()
        page = self.page
        for tabs in (page.section_tabs, page.steps):
            tabs.tabBar().setExpanding(False)
        page.section_tabs.setIconSize(QSize(18, 18))
        sync = page.candidate_date_filter.currentData() == "CUSTOM"
        for widget in (
            page.candidate_date_from,
            page.candidate_date_separator,
            page.candidate_date_to,
        ):
            widget.setVisible(sync)
        self._group_configuration()

    def _group_configuration(self):
        """Step 1: this shipment's data first, the fixed profile beside it."""
        content = self.page.steps.widget(0).widget()
        grid = content.layout()
        boxes = {box.title(): box for box in content.findChildren(QGroupBox)}
        fiscal = boxes.get("Datos fiscales de este envío")
        totals = boxes.get("Ajustes de la factura global")
        ars = boxes.get("Datos de la ARS")
        institution = boxes.get("Prestador y firma institucional")
        if None in (fiscal, totals, ars, institution):
            return
        for box in (fiscal, totals, ars, institution):
            grid.removeWidget(box)
        fiscal.setTitle("Datos de este envío")
        ars.setTitle("Perfil de la ARS")
        grid.addWidget(fiscal, 0, 0)
        grid.addWidget(totals, 1, 0)
        grid.addWidget(ars, 0, 1, 2, 1)
        grid.addWidget(institution, 2, 0, 1, 2)

    def _compact_header(self):
        page = self.page
        root = page.layout()
        header = root.itemAt(0).widget()
        header.setProperty("compact", True)
        header_layout = header.layout()
        header_layout.setContentsMargins(12, 6, 12, 6)
        header_layout.setSpacing(10)
        for label in header.findChildren(QLabel):
            label.setProperty("compact", True)
            if label.objectName() == "ModernTitle":
                header_layout.setStretchFactor(label, 0)
        intro = page.findChild(QLabel, "ModernInfoBand")
        self.help_button = QToolButton(header)
        self.help_button.setObjectName("MonthlyHelpButton")
        self.help_button.setText("?")
        self.help_button.setAccessibleName("Ayuda de Listados de ARS")
        if intro is not None:
            self.help_button.setToolTip(intro.text())
            intro.setVisible(False)
        self.help_button.clicked.connect(
            lambda: QToolTip.showText(
                self.help_button.mapToGlobal(self.help_button.rect().bottomLeft()),
                self.help_button.toolTip(),
                self.help_button,
            )
        )
        header_layout.addWidget(self.help_button)
        root.removeWidget(self.metrics)
        self.metrics.layout().setSpacing(8)
        for card in self.metrics.findChildren(MetricCard):
            card.set_compact(True)
        header_layout.addWidget(self.metrics, 1)
        page.patient_metrics.setVisible(False)

    def _compact_navigator(self):
        page = self.page
        nav = page.monthly_navigator.layout()
        title = nav.itemAt(0).widget()
        title.setText("Expedientes")
        title.setMinimumWidth(0)
        title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        nav.removeWidget(title)
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        title_row.addWidget(title, 1)
        actions = _layout_holding(nav, page.create_button)
        for button in (
            page.create_button,
            page.edit_batch_button,
            page.delete_batch_button,
            page.refresh_button,
        ):
            actions.removeWidget(button)
        title_row.addWidget(page.refresh_button)
        nav.insertLayout(0, title_row)
        nav.insertWidget(1, page.create_button)
        for button, text, tip in (
            (page.create_button, "Nuevo expediente", "Crear un expediente mensual"),
            (page.edit_batch_button, "Editar", "Editar expediente"),
            (page.delete_batch_button, "Eliminar", "Eliminar expediente"),
            (page.refresh_button, "", "Actualizar la lista de expedientes"),
        ):
            button.setText(text)
            button.setToolTip(tip)
        page.refresh_button.setAccessibleName("Actualizar expedientes")
        page.refresh_button.setProperty("semanticIcon", "refresh")
        page.refresh_button.setFixedWidth(34)
        actions.addWidget(page.edit_batch_button, 0, 0)
        actions.addWidget(page.delete_batch_button, 0, 1)
        batches = page.batches
        batches.verticalHeader().setVisible(False)
        batches.horizontalHeader().setVisible(False)
        for column in (1, 3, 4):
            batches.setColumnHidden(column, True)
        batches.setItemDelegateForColumn(2, self.batch_card_delegate)
        batches.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        batches.verticalHeader().setDefaultSectionSize(48)
        batches.setShowGrid(False)

    def _compact_patients_tab(self):
        page = self.page
        content = page.steps.widget(1)
        layout = content.layout()
        layout.setSpacing(8)
        # Row 1: filter the loaded table (search, state pills, detail toggle).
        toolbar = _layout_holding(layout, page.patient_search)
        filters = self.filters_layout
        _empty_layout(filters)
        layout.removeItem(filters)
        for button in self.buttons.values():
            toolbar.addWidget(button)
        self.detail_toggle = QToolButton(content)
        self.detail_toggle.setObjectName("MonthlyDetailToggle")
        self.detail_toggle.setText("Detalle")
        self.detail_toggle.setCheckable(True)
        self.detail_toggle.setChecked(not self.details.isHidden())
        self.detail_toggle.setToolTip("Mostrar u ocultar el panel de detalle")
        self.detail_toggle.clicked.connect(self.set_detail_visible)
        self.responsive.fitted = self._sync_detail_toggle
        toolbar.addWidget(self.detail_toggle)
        # Row 2: historical receipts that may still join this batch.
        dates = _layout_holding(layout, page.candidate_date_filter)
        date_widgets = [
            dates.itemAt(position).widget()
            for position in range(dates.count())
            if dates.itemAt(position).widget() is not None
        ]
        index = next(
            position
            for position in range(layout.count())
            if layout.itemAt(position).layout() is dates
        )
        _empty_layout(dates)
        layout.removeItem(dates)
        actions = _layout_holding(layout, page.edit_patient_button)
        for widget in (
            page.add_receipt_button,
            page.add_all_receipts_button,
            page.candidate_results_label,
            page.candidate_date_label,
        ):
            actions.removeWidget(widget)
        bar = QFrame(content)
        bar.setObjectName("AvailableCandidatesBar")
        grid = QGridLayout(bar)
        grid.setContentsMargins(12, 6, 10, 6)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        heading = QLabel("Recibos disponibles", bar)
        heading.setObjectName("AvailableCandidatesTitle")
        page.candidate_results_label.setObjectName("AvailableCandidatesCount")
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(heading)
        top.addWidget(page.candidate_results_label)
        top.addStretch(1)
        page.add_receipt_button.setText("Seleccionar…")
        page.add_receipt_button.setToolTip(
            "Elegir recibos disponibles de esta ARS para añadirlos al listado"
        )
        top.addWidget(page.add_receipt_button)
        top.addWidget(page.add_all_receipts_button)
        grid.addLayout(top, 0, 0)
        bottom = QHBoxLayout()
        for widget in date_widgets:
            bottom.addWidget(widget)
        page.search_candidates_button.setText("Buscar disponibles")
        page.candidate_date_label.setObjectName("MonthlyHint")
        page.candidate_date_label.setWordWrap(False)
        bottom.addWidget(page.candidate_date_label, 1)
        grid.addLayout(bottom, 1, 0)
        layout.insertWidget(index, bar)
        self.candidates_bar = bar
        # Footer: actions on the selected rows only.
        hint = next(
            (
                label
                for label in content.findChildren(QLabel)
                if label.text().startswith("Doble clic en un paciente")
            ),
            None,
        )
        _empty_layout(actions)
        actions.addWidget(page.edit_patient_button)
        actions.addWidget(page.invoice_selected_button)
        if hint is not None:
            layout.removeWidget(hint)
            hint.setText(PATIENT_HINT)
            hint.setToolTip(PATIENT_HINT)
            hint.setObjectName("MonthlyHint")
            hint.setWordWrap(True)
            actions.addWidget(hint, 1)
        else:
            actions.addStretch(1)
        actions.addWidget(page.remove_receipt_button)
        page.patients.verticalHeader().setVisible(False)
        page.edit_patient_button.setText("Corregir datos")
        for column, width in {
            1: 96, 2: 64, 3: 64, 4: 104, 6: 92, 7: 98, 8: 112, 9: 100,
        }.items():
            page.patients.setColumnWidth(column, width)

    def set_detail_visible(self, visible):
        """The user's choice wins over the automatic width rule."""
        self.details.setProperty("forced", bool(visible))
        self.responsive.refit()

    def _sync_detail_toggle(self, visible):
        self.detail_toggle.blockSignals(True)
        self.detail_toggle.setChecked(visible)
        self.detail_toggle.blockSignals(False)

    def select_state(self, state):
        self.state = state
        for key, button in self.buttons.items():
            button.setChecked(key == state)
        self.filter_rows(self.page.patient_search.text())

    def filter_rows(self, text):
        needle = str(text or "").casefold()
        for row in range(self.page.patients.rowCount()):
            visible = row_matches(self.page.patients, row, needle, self.state)
            self.page.patients.setRowHidden(row, not visible)
        self.page._update_patient_actions()
        self.update_details()

    def filled(self, receipts):
        counts = {"ready": 0, "review": 0, "errors": 0}
        for row, receipt in enumerate(receipts):
            self.selection.add_row(row)
            state = monthly_row_state(receipt, self.page._receipt_problems(receipt))
            counts[state] += 1
            self.page.patients.item(row, 0).setData(Qt.UserRole, state)
            amount = self.page.patients.item(row, 9)
            if amount is not None:
                amount.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            more = QToolButton()
            more.setText("···")
            more.clicked.connect(lambda _checked=False, index=row: self.row_menu(index))
            self.page.patients.setCellWidget(row, 10, more)
        total = sum(float(item.get("total_snapshot") or 0) for item in receipts)
        self.counts["all"].setText(f"{len(receipts)}\nTotal pacientes")
        self.counts["ready"].setText(f"{counts['ready']}\nListos")
        self.counts["review"].setText(
            f"{counts['review'] + counts['errors']}\nPor revisar"
        )
        self.counts["total"].setText(f"RD$ {total:,.2f}\nTotal del envío")
        for key, button in self.buttons.items():
            count = (
                len(receipts)
                if key == "all"
                else (
                    counts["review"] + counts["errors"]
                    if key == "review"
                    else counts[key]
                )
            )
            captions = {
                "all": "Todos",
                "ready": "Listos",
                "review": "Por revisar",
                "errors": "Con errores",
            }
            button.setText(f"{captions[key]} ({count})")
        self.filter_rows(self.page.patient_search.text())

    def row_menu(self, row):
        self.page.patients.selectRow(row)
        rect = self.page.patients.visualRect(self.page.patients.model().index(row, 10))
        self.page._show_patients_context_menu(rect.center())

    def _observations(self, entry):
        if not entry:
            return ""
        problems = self.page._receipt_problems(entry)
        return "Falta: " + ", ".join(problems) if problems else "Registro completo"

    def update_details(self):
        entry = self.page._selected_receipt() or {}
        self.details.show_values(
            entry.get("patient_snapshot") or entry.get("nombre"),
            {
                "document": entry.get("document_number_snapshot"),
                "date": entry.get("service_date_snapshot"),
                "authorization": entry.get("authorization_snapshot"),
                "specialty": entry.get("specialty_snapshot"),
                "diagnosis": entry.get("receipt_diagnosis") or entry.get("dx"),
                "observations": self._observations(entry),
                "amount": f"RD$ {float(entry.get('total_snapshot') or 0):,.2f}"
                if entry
                else "",
                "state": "LISTO"
                if entry
                and monthly_row_state(entry, self.page._receipt_problems(entry))
                == "ready"
                else "POR REVISAR",
            },
        )
        self.details.buttons["edit"].setEnabled(
            self.page.edit_patient_button.isEnabled()
        )
        style_status_label(
            self.details.fields["state"],
            getattr(self.page, "_monthly_design_dark", True),
        )


def apply_monthly_design_theme(page, dark):
    page._monthly_design_dark = bool(dark)
    replace_workspace_styles(page, dark)
    controller = page.monthly_workspace
    apply_metric_theme(controller.metrics, dark)
    for key, button in controller.buttons.items():
        tone = {"all": "blue", "ready": "green", "review": "amber", "errors": "red"}[
            key
        ]
        style_action(button, tone, dark, filled=False, compact=True)
    # One filled action per zone; the rest stay quiet.
    for button, tone, filled in (
        (page.create_button, "blue", True),
        (page.edit_batch_button, "neutral", False),
        (page.refresh_button, "neutral", False),
        (page.delete_batch_button, "red", False),
        (page.save_configuration_button, "green", True),
        (page.search_candidates_button, "blue", False),
        (page.add_receipt_button, "green", False),
        (page.add_all_receipts_button, "green", True),
        (page.edit_patient_button, "neutral", False),
        (page.invoice_selected_button, "green", False),
        (page.remove_receipt_button, "red", False),
        (page.export_button, "blue", True),
        (page.open_export_button, "neutral", False),
        (page.confirm_sent_button, "green", True),
        (page.saved_open_button, "blue", False),
        (page.saved_edit_button, "neutral", False),
        (page.saved_export_button, "neutral", False),
        (page.saved_report_button, "neutral", False),
        (page.saved_confirm_button, "green", True),
        (page.saved_delete_button, "red", False),
        (controller.details.buttons["edit"], "blue", False),
    ):
        style_action(button, tone, dark, filled=filled, compact=True)
    style_action(controller.help_button, "blue", dark, filled=False, compact=True)
    style_action(controller.detail_toggle, "neutral", dark, filled=False, compact=True)
    controller.batch_card_delegate.dark = bool(dark)
    for table, delegate in (
        (page.patients, controller.status_delegate),
        (page.batches, controller.batch_status_delegate),
        (page.saved_batches, controller.saved_status_delegate),
    ):
        table.setStyleSheet(table_styles(dark))
        delegate.dark = bool(dark)
        table.viewport().update()
    style_status_label(controller.details.fields["state"], dark)
