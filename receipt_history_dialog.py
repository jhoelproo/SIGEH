"""Historial de recibos: the receipt history dialog, its period filter and workers.

Moved out of CALCULOS_QT.py unchanged in behaviour. The dialog still uses the
receipt queries, widgets and helpers that live in CALCULOS_QT and reaches them
as ``app.<name>``: CALCULOS_QT binds its own module object with
``bind_application`` before it imports these names. The dialog cannot simply
``import CALCULOS_QT``: the executable runs that file as ``__main__``, so the
import would load a second copy with its own connection pool and state. Going
through the module object also keeps tests that patch ``CALCULOS_QT.<name>``
effective here. The history workspace, the attention link and the
authorization dialogs receive that same module object as their backend.
"""

import os
from time import perf_counter
from types import ModuleType

from PySide6.QtCore import (  # type: ignore
    QDate,
    QSignalBlocker,
    QSize,
    Qt,
    QThread,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QAction, QColor  # type: ignore
from PySide6.QtWidgets import (  # type: ignore
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDateEdit,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

app: ModuleType | None = None


def bind_application(module: ModuleType) -> None:
    """Give this module the CALCULOS_QT module whose helpers it calls."""
    global app
    app = module


class ReceiptHistoryPageWorker(QThread):
    page_loaded = Signal(int, object, float)
    count_loaded = Signal(int, int, float)
    failed = Signal(int, str)

    def __init__(self, generation, filters, limit, offset, parent=None):
        super().__init__(parent)
        self.generation = int(generation)
        self.filters = dict(filters)
        self.limit = int(limit)
        self.offset = int(offset)
        self._raw_connection = None

    def cancel(self):
        self.requestInterruption()
        try:
            if self._raw_connection is not None:
                self._raw_connection.cancel()
        except Exception:
            pass

    def run(self):
        started = perf_counter()
        try:
            with app.db_connect() as con:
                self._raw_connection = con.con
                rows = app.list_receipts_history_rows(
                    _connection=con, limit=self.limit, offset=self.offset, **self.filters
                )
                if self.isInterruptionRequested():
                    return
                self.page_loaded.emit(self.generation, rows, perf_counter() - started)
                count_started = perf_counter()
                total = app.count_receipts_history(_connection=con, **self.filters)
                if self.isInterruptionRequested():
                    return
                self.count_loaded.emit(
                    self.generation, int(total), perf_counter() - count_started
                )
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(self.generation, str(exc))
        finally:
            self._raw_connection = None


class ReceiptHistoryMetricsWorker(QThread):
    loaded = Signal(int, object)
    failed = Signal(int, str)

    def __init__(
        self,
        generation,
        include_filters=False,
        include_metrics=True,
        parent=None,
    ):
        super().__init__(parent)
        self.generation = int(generation)
        self.include_filters = bool(include_filters)
        self.include_metrics = bool(include_metrics)

    def run(self):
        try:
            with app.db_connect() as con:
                payload = {}
                errors = {}
                if self.include_metrics:
                    try:
                        payload.update(
                            app.get_receipt_history_metrics(_connection=con)
                        )
                    except Exception as exc:
                        errors["metrics"] = str(exc)
                if self.include_filters:
                    try:
                        payload["filters"] = (
                            app.get_receipt_history_filter_options(_connection=con)
                        )
                    except Exception as exc:
                        errors["filters"] = str(exc)
                if errors:
                    payload["_errors"] = errors
            if not self.isInterruptionRequested():
                self.loaded.emit(self.generation, payload)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(self.generation, str(exc))


class ReceiptHistoryDeleteWorker(QThread):
    succeeded = Signal(object, float)
    failed = Signal(str)

    def __init__(self, receipt_ids, actor, reason, parent=None):
        super().__init__(parent)
        self.receipt_ids = list(receipt_ids)
        self.actor = dict(actor or {})
        self.reason = str(reason or "")

    def run(self):
        started = perf_counter()
        try:
            rows = app.move_receipts_to_trash(self.receipt_ids, self.actor, self.reason)
            self.succeeded.emit(rows, perf_counter() - started)
        except Exception as exc:
            self.failed.emit(str(exc))


class ReceiptBulkInvoiceWorker(QThread):
    progress = Signal(int, int)
    succeeded = Signal(object, float)
    failed = Signal(str)

    def __init__(self, receipt_ids, actor, parent=None):
        super().__init__(parent)
        self.receipt_ids = list(receipt_ids)
        self.actor = dict(actor or {})

    def run(self):
        started = perf_counter()
        try:
            result = app.validate_receipts_as_invoiced_bulk(
                self.receipt_ids,
                self.actor,
                progress_callback=self.progress.emit,
            )
            self.succeeded.emit(result, perf_counter() - started)
        except Exception as exc:
            self.failed.emit(str(exc))


class ReceiptHistoryPeriodFilter(QWidget):
    """Períodos rápidos usando las mismas reglas calendario de Reportes."""

    periodChanged = Signal()
    OPTIONS = (
        "Todos",
        "Hoy",
        "Ayer",
        "Antes de ayer",
        "Semanal",
        "Mensual",
        "Personalizado",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(7)
        self.period_combo = QComboBox()
        self.period_combo.addItems(self.OPTIONS)
        self.period_combo.setCurrentText("Todos")
        self.date_from = QDateEdit(QDate.currentDate())
        self.date_to = QDateEdit(QDate.currentDate())
        for editor in (self.date_from, self.date_to):
            editor.setCalendarPopup(True)
            editor.setDisplayFormat("dd-MM-yyyy")
            editor.setMinimumWidth(116)
        self.from_label = QLabel("Desde")
        self.to_label = QLabel("Hasta")
        root.addWidget(self.period_combo)
        root.addWidget(self.from_label)
        root.addWidget(self.date_from)
        root.addWidget(self.to_label)
        root.addWidget(self.date_to)
        self.period_combo.currentTextChanged.connect(self._period_selected)
        self.date_from.dateChanged.connect(self._custom_dates_changed)
        self.date_to.dateChanged.connect(self._custom_dates_changed)
        self._period_selected("Todos")

    @staticmethod
    def _bounds_for(label):
        today = QDate.currentDate()
        if label == "Hoy":
            return today, today
        if label == "Ayer":
            day = today.addDays(-1)
            return day, day
        if label == "Antes de ayer":
            day = today.addDays(-2)
            return day, day
        if label == "Semanal":
            definition = app.resolve_period_range(
                "Semanal",
                year=today.weekNumber()[1],
                period_value=today.weekNumber()[0],
                anchor_date=today,
            )
        elif label == "Mensual":
            definition = app.resolve_period_range(
                "Mensual",
                year=today.year(),
                period_value=today.month(),
                anchor_date=today,
            )
        else:
            return None
        return (
            QDate.fromString(definition["start_date"], "yyyy-MM-dd"),
            QDate.fromString(definition["end_date"], "yyyy-MM-dd"),
        )

    def _period_selected(self, label):
        custom = label == "Personalizado"
        for widget in (
            self.from_label,
            self.date_from,
            self.to_label,
            self.date_to,
        ):
            widget.setVisible(custom)
        bounds = self._bounds_for(label)
        if bounds:
            blockers = (
                QSignalBlocker(self.date_from),
                QSignalBlocker(self.date_to),
            )
            self.date_from.setDate(bounds[0])
            self.date_to.setDate(bounds[1])
            del blockers
        self.periodChanged.emit()

    def _custom_dates_changed(self, *_args):
        current = (self.date_from.date(), self.date_to.date())
        recognized = "Personalizado"
        for option in self.OPTIONS[1:-1]:
            if self._bounds_for(option) == current:
                recognized = option
                break
        if self.period_combo.currentText() != recognized:
            blocker = QSignalBlocker(self.period_combo)
            self.period_combo.setCurrentText(recognized)
            del blocker
            custom = recognized == "Personalizado"
            for widget in (
                self.from_label,
                self.date_from,
                self.to_label,
                self.date_to,
            ):
                widget.setVisible(custom)
        self.periodChanged.emit()

    def definition(self):
        if self.period_combo.currentText() == "Todos":
            return {
                "label": "Todos",
                "date_from": "",
                "date_to": "",
                "valid": True,
            }
        return {
            "label": self.period_combo.currentText(),
            "date_from": self.date_from.date().toString("yyyy-MM-dd"),
            "date_to": self.date_to.date().toString("yyyy-MM-dd"),
            "valid": self.date_from.date() <= self.date_to.date(),
        }

    def reset(self):
        self.period_combo.setCurrentText("Todos")
        self._period_selected("Todos")


class ReceiptHistoryDialog(QDialog):
    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self._session_fingerprint = None
        self._loading_filters = False
        self._query_generation = 0
        self._receipt_page = 0
        self._receipt_limit = 100
        self._receipt_total = 0
        self._page_rows_by_id = {}
        self._page_worker = None
        self._metrics_worker = None
        self._delete_worker = None
        self._bulk_invoice_worker = None
        self._deletion_in_progress = False
        self.setWindowTitle("Historial de recibos")
        self.setObjectName("ReceiptHistoryDialog")
        self.setMinimumSize(980, 620)
        self.resize(1380, 780)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(9)

        filters_box = QGroupBox("Buscar recibos")
        filters_box.setObjectName("ReceiptHistoryFilters")
        filters_grid = QGridLayout(filters_box)
        filters_grid.setContentsMargins(14, 18, 14, 12)
        filters_grid.setHorizontalSpacing(9)
        filters_grid.setVerticalSpacing(8)
        filters_grid.setColumnStretch(1, 2)
        filters_grid.setColumnStretch(3, 2)
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("ModernSearch")
        self.search_edit.setPlaceholderText("Paciente o número de recibo")
        self.search_edit.setClearButtonEnabled(True)
        self.document_type_combo = QComboBox()
        self.document_type_combo.addItem("NSS", "nss")
        self.document_type_combo.addItem("Cédula", "cedula")
        self.document_edit = QLineEdit()
        self.document_edit.setPlaceholderText("Escriba el NSS")
        self.document_edit.setClearButtonEnabled(True)
        self.ars_combo = QComboBox()
        self.ars_combo.setEditable(True)
        self.ars_combo.addItem("Todas las ARS", "")
        self.ars_combo.setMinimumWidth(170)
        self.user_filter = app.MultiSelectFilter(
            [], "Todos los usuarios", "usuario", parent=self
        )
        self.user_filter.setMinimumWidth(150)
        self.period_filter = ReceiptHistoryPeriodFilter(self)
        self.status_combo = QComboBox()
        self.status_combo.addItem("Todos los estados", app.BILLING_ALL)
        for status in app.BILLING_STATUSES:
            self.status_combo.addItem(app.billing_status_label(status), status)
        self.assignment_combo = QComboBox()
        self.assignment_combo.addItem("Todas las asignaciones", app.AUDIT_ASSIGNMENT_ALL)
        self.assignment_combo.addItem("Sin asignar", app.AUDIT_ASSIGNMENT_UNASSIGNED)
        self.assignment_combo.addItem("Asignados a mí", app.AUDIT_ASSIGNMENT_MINE)
        self.assignment_combo.addItem("Asignados a otros", app.AUDIT_ASSIGNMENT_OTHERS)
        self.assignment_combo.setToolTip("Filtra la cola según el auditor responsable")
        self.lbl_status_filter = QLabel("Estado")
        self.lbl_assignment_filter = QLabel("Asignación")
        self.btn_search = QPushButton("Buscar")
        self.btn_clear_filters = QPushButton("Limpiar filtros")
        self.btn_search.setAutoDefault(False)
        self.btn_clear_filters.setAutoDefault(False)
        app.set_button_role(self.btn_search, 'info')
        app.set_button_role(self.btn_clear_filters, 'neutral')

        filters_grid.addWidget(QLabel("Paciente o recibo"), 0, 0)
        filters_grid.addWidget(self.search_edit, 0, 1)
        filters_grid.addWidget(self.document_type_combo, 0, 2)
        filters_grid.addWidget(self.document_edit, 0, 3)
        filters_grid.addWidget(QLabel("ARS"), 0, 4)
        filters_grid.addWidget(self.ars_combo, 0, 5)
        filters_grid.addWidget(QLabel("Usuarios"), 1, 0)
        filters_grid.addWidget(self.user_filter, 1, 1)
        filters_grid.addWidget(QLabel("Período"), 1, 2)
        filters_grid.addWidget(self.period_filter, 1, 3, 1, 3)
        filters_grid.addWidget(self.lbl_status_filter, 2, 0)
        filters_grid.addWidget(self.status_combo, 2, 1)
        filters_grid.addWidget(self.lbl_assignment_filter, 2, 2)
        filters_grid.addWidget(self.assignment_combo, 2, 3)
        filters_grid.addWidget(self.btn_search, 2, 4)
        filters_grid.addWidget(self.btn_clear_filters, 2, 5)
        self.filter_summary = QLabel()
        self.filter_summary.setObjectName("ReceiptHistoryFilterSummary")
        filters_grid.addWidget(self.filter_summary, 3, 0, 1, 6)
        lay.addWidget(filters_box)

        self.metrics_widget = QWidget()
        metrics_layout = QHBoxLayout(self.metrics_widget)
        metrics_layout.setContentsMargins(0, 0, 0, 0)
        metrics_layout.setSpacing(8)
        self.billing_summary = QLabel("Validación\nCargando…")
        self.billing_totals_summary = QLabel("Facturación\nCargando…")
        self.historical_summary = QLabel("Histórico\nCargando…")
        metric_icons = (
            QStyle.SP_DialogApplyButton,
            QStyle.SP_FileDialogDetailedView,
            QStyle.SP_BrowserReload,
        )
        for metric, icon_type in zip((
            self.billing_summary,
            self.billing_totals_summary,
            self.historical_summary,
        ), metric_icons):
            metric_card = QWidget()
            metric_card.setObjectName("ReceiptMetricCard")
            metric_card_layout = QHBoxLayout(metric_card)
            metric_card_layout.setContentsMargins(13, 10, 13, 10)
            metric_card_layout.setSpacing(11)
            icon_label = QLabel()
            icon_label.setObjectName("ReceiptMetricIcon")
            icon_label.setAlignment(Qt.AlignCenter)
            icon_label.setPixmap(self.style().standardIcon(icon_type).pixmap(24, 24))
            metric.setObjectName("ReceiptMetricText")
            metric.setWordWrap(True)
            metric_card_layout.addWidget(icon_label)
            metric_card_layout.addWidget(metric, 1)
            metrics_layout.addWidget(metric_card, 1)
        lay.addWidget(self.metrics_widget)

        self.audit_queue_summary = QLabel()
        self.audit_queue_summary.setWordWrap(True)
        self.audit_queue_summary.setObjectName("AuditQueueSummary")
        self.audit_queue_summary.setText("Cargando cola de auditoría…")
        lay.addWidget(self.audit_queue_summary)

        self.table = QTableWidget(0, 19)
        self.table.setObjectName("ReceiptHistoryTable")
        self.table.setHorizontalHeaderLabels([
            "ID", "Recibo N°", "Paciente", "Fecha servicio", "Tipo", "Fecha generado",
            "ARS", "Total", "Generado por", "Estado", "Asignado a", "Antigüedad",
            "Riesgo", "Validado por", "Fecha estado", "Referencia",
            "Documento", "N.º autorización", "Archivo PDF"
        ])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 50)
        self.table.setColumnWidth(1, 80)
        self.table.setColumnWidth(2, 220)
        self.table.setColumnWidth(3, 100)
        self.table.setColumnWidth(4, 120)
        self.table.setColumnWidth(5, 150)
        self.table.setColumnWidth(6, 150)
        self.table.setColumnWidth(7, 100)
        self.table.setColumnWidth(8, 120)
        self.table.setColumnWidth(9, 155)
        self.table.setColumnWidth(10, 130)
        self.table.setColumnWidth(11, 95)
        self.table.setColumnWidth(12, 95)
        self.table.setColumnWidth(13, 130)
        self.table.setColumnWidth(14, 145)
        self.table.setColumnWidth(15, 130)
        self.table.setColumnWidth(16, 185)
        self.table.setColumnWidth(17, 140)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.itemDoubleClicked.connect(self.open_selected_receipt)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        self.table.itemSelectionChanged.connect(self._update_action_state)
        lay.addWidget(self.table, 1)

        pagination_card = QWidget()
        pagination_card.setObjectName("ModernToolbarCard")
        pagination_row = QHBoxLayout(pagination_card)
        pagination_row.setContentsMargins(11, 7, 11, 7)
        self.lbl_count = QLabel("")
        self.lbl_query_error = QLabel("")
        self.lbl_query_error.setWordWrap(True)
        self.lbl_query_error.setStyleSheet("color: #A32121;")
        self.btn_previous_page = QPushButton("Anterior")
        self.btn_previous_page.setIcon(
            self.style().standardIcon(QStyle.SP_ArrowLeft)
        )
        self.btn_next_page = QPushButton("Siguiente")
        self.btn_next_page.setIcon(
            self.style().standardIcon(QStyle.SP_ArrowRight)
        )
        for pagination_button in (
            self.btn_previous_page, self.btn_next_page
        ):
            pagination_button.setObjectName("HistoryPaginationButton")
            pagination_button.setMinimumSize(104, 34)
            pagination_button.setIconSize(QSize(16, 16))
            pagination_button.setCursor(Qt.PointingHandCursor)
        self.lbl_page = QLabel("")
        self.btn_previous_page.setAutoDefault(False)
        self.btn_next_page.setAutoDefault(False)
        pagination_row.addWidget(self.lbl_count)
        pagination_row.addStretch(1)
        pagination_row.addWidget(self.btn_previous_page)
        pagination_row.addWidget(self.lbl_page)
        pagination_row.addWidget(self.btn_next_page)
        lay.addWidget(pagination_card)
        lay.addWidget(self.lbl_query_error)

        action_bar = QWidget()
        action_bar.setObjectName("ModernActionBar")
        row = QHBoxLayout(action_bar)
        row.setContentsMargins(10, 8, 10, 8)
        self.btn_open_receipt = QPushButton("Abrir PDF")
        self.btn_edit_receipt = QPushButton("Editar recibo")
        self.btn_authorization = QPushButton("Autorización")
        self.btn_validate_receipt = QPushButton("Confirmar facturado")
        self.btn_not_invoiced = QPushButton("No facturado")
        self.btn_reopen_receipt = QPushButton("Reabrir")
        self.btn_billing_history = QPushButton("Ver validación")
        self.btn_assign_audit = QPushButton("Asignarme")
        self.btn_delete_receipt = QPushButton("Eliminar recibo")
        self.btn_delete_selected = QPushButton("Mover seleccionados")
        self.btn_bulk_invoice = QPushButton("Marcar seleccionados como facturados")
        self.btn_select_visible = QPushButton("Seleccionar visibles")
        self.btn_trash = QPushButton("Papelera")
        self.btn_close = QPushButton("Cerrar")
        self.btn_more_actions = QToolButton()
        self.btn_more_actions.setText("Más acciones")
        self.btn_more_actions.setPopupMode(QToolButton.InstantPopup)
        self.more_actions_menu = QMenu(self.btn_more_actions)
        self.action_validate_receipt = self.more_actions_menu.addAction(
            "Confirmar facturado"
        )
        self.action_not_invoiced = self.more_actions_menu.addAction(
            "No facturado"
        )
        self.action_reopen_receipt = self.more_actions_menu.addAction("Reabrir")
        self.more_actions_menu.addSeparator()
        self.action_billing_history = self.more_actions_menu.addAction(
            "Ver validación"
        )
        self.action_assign_audit = self.more_actions_menu.addAction("Asignarme")
        self.action_link_attention = self.more_actions_menu.addAction(
            "Vincular a atención de Admisión…"
        )
        self.action_link_attention.triggered.connect(self.link_selected_attention)
        self.btn_more_actions.setMenu(self.more_actions_menu)

        row.addWidget(self.btn_open_receipt)
        row.addWidget(self.btn_edit_receipt)
        row.addWidget(self.btn_authorization)
        row.addWidget(self.btn_delete_receipt)
        row.addWidget(self.btn_select_visible)
        row.addWidget(self.btn_bulk_invoice)
        row.addWidget(self.btn_more_actions)
        row.addWidget(self.btn_trash)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        lay.addWidget(action_bar)

        self.btn_open_receipt.clicked.connect(self.open_selected_receipt)
        self.btn_edit_receipt.clicked.connect(self.edit_selected_receipt)
        self.btn_authorization.clicked.connect(self.edit_selected_authorization)
        self.btn_validate_receipt.clicked.connect(lambda: self.change_selected_status(app.BILLING_INVOICED))
        self.btn_not_invoiced.clicked.connect(lambda: self.change_selected_status(app.BILLING_NOT_INVOICED))
        self.btn_reopen_receipt.clicked.connect(lambda: self.change_selected_status(app.BILLING_PENDING))
        self.btn_billing_history.clicked.connect(self.show_billing_history)
        self.btn_assign_audit.clicked.connect(self.assign_selected_audit)
        self.action_validate_receipt.triggered.connect(
            lambda: self.change_selected_status(app.BILLING_INVOICED)
        )
        self.action_not_invoiced.triggered.connect(
            lambda: self.change_selected_status(app.BILLING_NOT_INVOICED)
        )
        self.action_reopen_receipt.triggered.connect(
            lambda: self.change_selected_status(app.BILLING_PENDING)
        )
        self.action_billing_history.triggered.connect(self.show_billing_history)
        self.action_assign_audit.triggered.connect(self.assign_selected_audit)
        self.btn_delete_receipt.clicked.connect(self.delete_selected_receipt)
        self.btn_delete_selected.clicked.connect(self.delete_selected_receipts)
        self.btn_bulk_invoice.clicked.connect(self.mark_selected_as_invoiced)
        self.btn_select_visible.clicked.connect(self.table.selectAll)
        self.btn_trash.clicked.connect(self.open_trash)
        self.btn_close.clicked.connect(self.close)
        self.btn_search.clicked.connect(self.search_receipts)
        self.btn_clear_filters.clicked.connect(self.clear_filters)
        self.btn_previous_page.clicked.connect(lambda: self.change_page(-1))
        self.btn_next_page.clicked.connect(lambda: self.change_page(1))
        self.document_type_combo.currentIndexChanged.connect(
            self._document_type_changed
        )
        self.user_filter.selectionChanged.connect(self._update_filter_summary)
        self.period_filter.periodChanged.connect(self._update_filter_summary)
        for field in (self.search_edit, self.document_edit):
            field.returnPressed.connect(self.search_receipts)

        app.set_button_role(self.btn_open_receipt, 'info')
        app.set_button_role(self.btn_edit_receipt, 'info')
        app.set_button_role(self.btn_authorization, 'info')
        app.set_button_role(self.btn_validate_receipt, 'success')
        app.set_button_role(self.btn_not_invoiced, 'danger')
        app.set_button_role(self.btn_reopen_receipt, 'warning')
        app.set_button_role(self.btn_billing_history, 'report')
        app.set_button_role(self.btn_assign_audit, 'info')
        app.set_button_role(self.btn_delete_receipt, 'danger')
        app.set_button_role(self.btn_delete_selected, 'danger')
        app.set_button_role(self.btn_bulk_invoice, 'success')
        app.set_button_role(self.btn_select_visible, 'neutral')
        app.set_button_role(self.btn_trash, 'warning')
        app.set_button_role(self.btn_close, 'neutral')
        self.btn_more_actions.setObjectName("HistoryMoreActions")

        if hasattr(self.main_window, "theme_toggled"):
            self.main_window.theme_toggled.connect(self.apply_history_theme)
        from receipt_history_design import ReceiptHistoryWorkspace
        self.history_workspace = ReceiptHistoryWorkspace(self, app)
        self.apply_history_theme(
            bool(getattr(self.main_window, "is_dark_mode", False))
        )
        self.refresh_session_context(force=True)

    def link_selected_attention(self):
        from receipt_attention_link_dialog import open_receipt_link

        open_receipt_link(self, app)

    def _update_link_action(self, user, receipt):
        self.action_link_attention.setVisible(app.is_administrator(user))
        self.action_link_attention.setEnabled(
            bool(app.is_administrator(user) and receipt and not receipt.get("admission_atencion_id"))
        )

    def open_trash(self):
        if not app.user_has_permission(
            self.main_window.current_user, app.PERMISSION_MANAGE_TRASH
        ):
            app.FloatingToast(
                "Tu rol no puede administrar la papelera",
                self, is_error=True,
            ).show()
            return
        dialog = app.ReceiptTrashDialog(self.main_window, self)
        dialog.exec()
        self.load_rows(reset=True, refresh_metrics=True)

    def apply_history_theme(self, is_dark):
        """Actualiza contraste sin recargar filtros, filas ni selección."""
        tokens = app.visual_theme_tokens(bool(is_dark))
        bg = tokens["bg"]
        panel = tokens["input_bg"]
        input_bg = tokens["input_bg"]
        text = tokens["text"]
        muted = tokens["muted_text"]
        border = tokens["border"]
        header = tokens["alt_bg"]
        selection = "#1E67C6" if is_dark else "#2A73D9"
        metric_bg = tokens["alt_bg"]
        metric_border = tokens["border"]
        warning_bg = tokens["warning_bg"]
        warning_text = tokens["warning_text"]
        self.setStyleSheet(
            app.get_stylesheet(bool(is_dark))
            + app.modern_module_stylesheet(bool(is_dark))
            + f"""
            QDialog#ReceiptHistoryDialog {{
                background: {bg}; color: {text};
            }}
            QDialog#ReceiptHistoryDialog QLabel {{
                color: {text};
            }}
            QGroupBox#ReceiptHistoryFilters {{
                background: {panel}; color: {text};
                border: 1px solid {border}; border-radius: 10px;
                margin-top: 13px; font-weight: 800;
            }}
            QGroupBox#ReceiptHistoryFilters::title {{
                subcontrol-origin: margin; left: 14px; padding: 0 6px;
                background: {panel}; color: {text};
            }}
            QGroupBox#ReceiptHistoryFilters QLineEdit,
            QGroupBox#ReceiptHistoryFilters QComboBox,
            QGroupBox#ReceiptHistoryFilters QDateEdit {{
                background: {input_bg}; color: {text};
                border: 1px solid {border}; border-radius: 6px;
                padding: 6px;
            }}
            QLabel#ReceiptHistoryFilterSummary {{
                color: {muted}; font-size: 9.5pt; padding: 2px 1px;
            }}
            QWidget#ReceiptMetricCard {{
                background: {metric_bg}; color: {text};
                border: 1px solid {metric_border}; border-radius: 10px;
            }}
            QLabel#ReceiptMetricText {{
                color: {text}; background: transparent; border: none;
                font-weight: 750;
            }}
            QLabel#ReceiptMetricIcon {{
                background: {selection}; border: none; border-radius: 8px;
                min-width: 38px; max-width: 38px; min-height: 38px; max-height: 38px;
            }}
            QLabel#AuditQueueSummary {{
                background: {warning_bg}; color: {warning_text};
                border: 1px solid {border}; border-radius: 8px;
                padding: 9px 12px; font-weight: 700;
            }}
            QTableWidget#ReceiptHistoryTable {{
                background: {input_bg}; color: {text};
                alternate-background-color: {panel};
                border: 1px solid {border}; border-radius: 8px;
                gridline-color: {border};
                selection-background-color: {selection};
                selection-color: white;
            }}
            QTableWidget#ReceiptHistoryTable QHeaderView::section {{
                background: {header}; color: {text}; padding: 7px 8px;
                font-weight: 800; border: 0;
                border-right: 1px solid {border};
                border-bottom: 1px solid {border};
            }}
            QPushButton#HistoryPaginationButton {{
                min-width: 104px; min-height: 34px;
                padding: 6px 12px; border-radius: 7px;
                border: 1px solid {border};
                background: {panel}; color: {text};
                font-weight: 750;
            }}
            QPushButton#HistoryPaginationButton:hover:enabled {{
                background: {selection}; color: white;
                border-color: {selection};
            }}
            QPushButton#HistoryPaginationButton:pressed:enabled {{
                background: #1453A0; color: white;
            }}
            QPushButton#HistoryPaginationButton:disabled {{
                background: {header}; color: {muted};
                border-color: {border};
            }}
            QToolButton#HistoryMoreActions {{
                background: {panel}; color: {selection};
                border: 1px solid {selection}; border-radius: 7px;
                padding: 8px 12px; font-weight: 750;
            }}
            QToolButton#HistoryMoreActions:hover {{
                background: {selection}; color: white;
            }}
            QToolButton#HistoryMoreActions:disabled {{
                background: {header}; color: {muted}; border-color: {border};
            }}
            """
        )
        self._refresh_history_row_colors(bool(is_dark))
        from receipt_history_design import apply_history_design_theme

        apply_history_design_theme(self, is_dark)

    def _refresh_history_row_colors(self, is_dark):
        for row in range(self.table.rowCount()):
            id_item = self.table.item(row, 0)
            if id_item is None or not id_item.text().isdigit():
                continue
            row_data = self._page_rows_by_id.get(int(id_item.text()), {})
            status = str(
                row_data.get("estado_facturacion") or app.BILLING_UNCLASSIFIED
            )
            foreground, background = app.receipt_history_palette(
                status,
                row_data.get("estado_documento"),
                is_dark,
            )
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                if item is not None:
                    item.setForeground(QColor(foreground))
                    item.setBackground(QColor(background))

    def _current_session_fingerprint(self):
        user = self.main_window.current_user if isinstance(self.main_window.current_user, dict) else {}
        return (str(user.get("username") or ""), str(user.get("role") or ""), int(user.get("is_active") or 0))

    def _is_high_history_role(self):
        return app.user_has_permission(
            self.main_window.current_user,
            app.PERMISSION_VIEW_BILLING_AUDIT,
        )

    def _document_type_changed(self, *_args):
        document_type = self.document_type_combo.currentData()
        self.document_edit.clear()
        self.document_edit.setPlaceholderText(
            "Escriba el NSS"
            if document_type == "nss"
            else "Escriba la cédula"
        )

    def _update_filter_summary(self, *_args):
        if not hasattr(self, "filter_summary"):
            return
        period = self.period_filter.definition()["label"]
        ars = self.ars_combo.currentText().strip() or "Todas las ARS"
        users = self.user_filter.text()
        self.filter_summary.setText(
            f"Período: {period} · {ars} · {users}"
        )

    def refresh_session_context(self, force=False):
        """Evita que un diálogo reutilice permisos, filtros o filas de otra sesión."""
        fingerprint = self._current_session_fingerprint()
        if not force and fingerprint == self._session_fingerprint:
            return False
        self._query_generation += 1
        self._session_fingerprint = fingerprint
        self._loading_filters = True
        try:
            self.user_filter.set_values([], preserve=False)
            self.ars_combo.clear()
            self.ars_combo.addItem("Todas las ARS", "")
            self.clear_filters(reload=False)
            user = self.main_window.current_user
            high_role = self._is_high_history_role()
            can_delete = app.user_has_permission(user, app.PERMISSION_DELETE_PENDING)
            self.btn_delete_receipt.setVisible(can_delete)
            self.btn_delete_selected.setVisible(False)
            self.btn_bulk_invoice.setVisible(app.is_administrator(user))
            # With the workspace design this action lives in "Más acciones".
            self.btn_select_visible.setVisible(
                app.is_administrator(user) and not hasattr(self, "history_workspace")
            )
            self.btn_trash.setVisible(app.user_has_permission(user, app.PERMISSION_MANAGE_TRASH))
            self.btn_more_actions.setVisible(high_role)
            self.lbl_status_filter.setVisible(high_role)
            self.status_combo.setVisible(high_role)
            self.lbl_assignment_filter.setVisible(high_role)
            self.assignment_combo.setVisible(high_role)
            self.metrics_widget.setVisible(high_role)
            self.audit_queue_summary.setVisible(high_role)
            for column in (9, 10, 11, 12, 13, 14, 15, 16):
                self.table.setColumnHidden(column, not high_role)
        finally:
            self._loading_filters = False
        self._update_filter_summary()
        self.load_rows(
            reset=True,
            refresh_metrics=self._is_high_history_role(),
            refresh_filters=True,
        )
        return True

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_session_context()

    def closeEvent(self, event):
        if self._delete_worker is not None and self._delete_worker.isRunning():
            app.FloatingToast("Espera a que termine el movimiento a papelera", self).show()
            event.ignore()
            return
        if self._bulk_invoice_worker is not None and self._bulk_invoice_worker.isRunning():
            app.FloatingToast("Espera a que termine la validación masiva", self).show()
            event.ignore()
            return
        self._query_generation += 1
        if self._page_worker is not None and self._page_worker.isRunning():
            self._page_worker.cancel()
            self._page_worker.wait(1000)
        if self._metrics_worker is not None and self._metrics_worker.isRunning():
            self._metrics_worker.requestInterruption()
            self._metrics_worker.wait(1000)
        super().closeEvent(event)

    def search_receipts(self):
        if not self.period_filter.definition()["valid"]:
            self.lbl_query_error.setText(
                "La fecha Desde no puede ser posterior a la fecha Hasta."
            )
            return
        if not self._loading_filters:
            self._update_filter_summary()
            self.load_rows(reset=True)

    def clear_filters(self, reload=True):
        if hasattr(self, "history_workspace"):
            self.history_workspace.flow = "all"
        self._loading_filters = True
        try:
            self.search_edit.clear()
            self.document_type_combo.setCurrentIndex(0)
            self.document_edit.clear()
            self.ars_combo.setCurrentIndex(0)
            self.user_filter.clear_selection()
            self.user_filter.set_mode("include")
            self.status_combo.setCurrentIndex(0)
            self.assignment_combo.setCurrentIndex(0)
            self.period_filter.reset()
            self._receipt_page = 0
        finally:
            self._loading_filters = False
        self._update_filter_summary()
        if reload:
            self.load_rows(reset=True)

    def change_page(self, delta):
        target = self._receipt_page + int(delta)
        if target < 0 or target * self._receipt_limit >= self._receipt_total:
            return
        self._receipt_page = target
        self.load_rows(reset=False)

    def _selected_receipt(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        try:
            receipt_id = int(self.table.item(row, 0).text())
            return self._page_rows_by_id.get(receipt_id)
        except Exception:
            return None

    def _update_action_state(self):
        from receipt_authorization_dialog import can_edit_authorization

        self.btn_authorization.setEnabled(
            can_edit_authorization(
                self._selected_receipt(),
                self.main_window.current_user,
                app,
            )
        )
        receipt = self._selected_receipt()
        status = str((receipt or {}).get("estado_facturacion") or app.BILLING_UNCLASSIFIED)
        document_state = str(
            (receipt or {}).get("estado_documento") or app.DOCUMENT_PRELIMINARY
        )
        user = self.main_window.current_user
        editable = status in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED)
        self.btn_edit_receipt.setEnabled(
            bool(
                receipt
                and editable
                and app.user_has_permission(user, app.PERMISSION_EDIT_PENDING)
            )
        )
        self.btn_validate_receipt.setEnabled(
            bool(
                receipt
                and status in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED)
                and document_state == app.DOCUMENT_READY
                and app.user_has_permission(user, app.PERMISSION_VALIDATE_RECEIPT)
            )
        )
        self.btn_validate_receipt.setToolTip(
            "Requiere documento listo para auditoría y número de autorización."
            if document_state != app.DOCUMENT_READY
            else "Revisar la lista de auditoría y confirmar la facturación."
        )
        self.btn_not_invoiced.setEnabled(
            bool(
                receipt
                and status in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED)
                and app.user_has_permission(user, app.PERMISSION_MARK_NOT_INVOICED)
            )
        )
        self.btn_reopen_receipt.setEnabled(
            bool(
                receipt
                and status in (app.BILLING_INVOICED, app.BILLING_NOT_INVOICED)
                and app.user_has_permission(user, app.PERMISSION_REOPEN_RECEIPT)
            )
        )
        self.btn_billing_history.setEnabled(
            bool(receipt and app.user_has_permission(user, app.PERMISSION_VIEW_BILLING_AUDIT))
        )
        assignee = str((receipt or {}).get("auditoria_asignada_a") or "")
        can_release = bool(
            assignee and (assignee == user.get("username") or app.is_administrator(user))
        )
        self.btn_assign_audit.setText("Liberar" if assignee else "Asignarme")
        self.btn_assign_audit.setEnabled(
            bool(
                receipt
                and editable
                and app.user_has_permission(user, app.PERMISSION_VIEW_BILLING_AUDIT)
                and document_state == app.DOCUMENT_READY
                and (not assignee or can_release)
            )
        )
        self.btn_delete_receipt.setEnabled(
            bool(
                receipt
                and not self._deletion_in_progress
                and app.user_has_permission(user, app.PERMISSION_DELETE_PENDING)
            )
        )
        self.btn_delete_selected.setEnabled(
            bool(
                not self._deletion_in_progress
                and self.table.selectionModel().selectedRows()
                and app.user_has_permission(user, app.PERMISSION_DELETE_PENDING)
            )
        )
        self.btn_bulk_invoice.setEnabled(
            bool(
                app.is_administrator(user)
                and self._bulk_invoice_worker is None
                and self.table.selectionModel().selectedRows()
            )
        )
        self.btn_open_receipt.setEnabled(bool(receipt))
        self.action_validate_receipt.setEnabled(self.btn_validate_receipt.isEnabled())
        self.action_not_invoiced.setEnabled(self.btn_not_invoiced.isEnabled())
        self.action_reopen_receipt.setEnabled(self.btn_reopen_receipt.isEnabled())
        self.action_billing_history.setEnabled(self.btn_billing_history.isEnabled())
        self.action_assign_audit.setText(self.btn_assign_audit.text())
        self.action_assign_audit.setEnabled(self.btn_assign_audit.isEnabled())
        self._update_link_action(user, receipt)
        self.btn_more_actions.setEnabled(
            self._is_high_history_role()
            and any(
                action.isEnabled()
                for action in (
                    self.action_validate_receipt,
                    self.action_not_invoiced,
                    self.action_reopen_receipt,
                    self.action_billing_history,
                    self.action_assign_audit,
                    self.action_link_attention,
                )
            )
        )
        if hasattr(self, "history_workspace"):
            self.history_workspace.update_details()

    def mark_selected_as_invoiced(self):
        user = self.main_window.current_user
        if not app.is_administrator(user):
            app.FloatingToast(
                "Solo el Administrador puede validar recibos masivamente",
                self,
                is_error=True,
            ).show()
            return
        rows = sorted(
            {index.row() for index in self.table.selectionModel().selectedRows()}
        )
        receipt_ids = [
            int(self.table.item(row, 0).text())
            for row in rows
            if self.table.item(row, 0) is not None
        ]
        if not receipt_ids:
            app.FloatingToast("Selecciona uno o más recibos", self, is_error=True).show()
            return
        confirmation = QMessageBox(self)
        confirmation.setWindowTitle("Validación masiva")
        confirmation.setIcon(QMessageBox.Question)
        confirmation.setText(
            f"Se marcarán {len(receipt_ids):,} recibos como facturados.\n\n"
            "Cada recibo conservará las mismas validaciones del flujo individual."
        )
        confirm_button = confirmation.addButton(
            "Marcar facturados", QMessageBox.AcceptRole
        )
        cancel_button = confirmation.addButton("Cancelar", QMessageBox.RejectRole)
        confirmation.setDefaultButton(cancel_button)
        confirmation.setEscapeButton(cancel_button)
        confirmation.exec()
        if confirmation.clickedButton() is not confirm_button:
            return
        self.btn_bulk_invoice.setEnabled(False)
        self.lbl_count.setText(f"Procesando 0 de {len(receipt_ids):,}...")
        worker = ReceiptBulkInvoiceWorker(receipt_ids, user, self)
        self._bulk_invoice_worker = worker
        worker.progress.connect(self._bulk_invoice_progress)
        worker.succeeded.connect(self._bulk_invoice_succeeded)
        worker.failed.connect(self._bulk_invoice_failed)
        worker.finished.connect(self._bulk_invoice_finished)
        worker.start()

    @Slot(int, int)
    def _bulk_invoice_progress(self, completed, total):
        self.lbl_count.setText(f"Procesando {completed:,} de {total:,}...")

    @Slot(object, float)
    def _bulk_invoice_succeeded(self, result, elapsed):
        summary = dict(result or {})
        completed_ids = {int(value) for value in summary.get("completed_ids") or []}
        actor = str(self.main_window.current_user.get("username") or "")
        changed_at = app.now_str()
        self.table.setUpdatesEnabled(False)
        try:
            for row in range(self.table.rowCount()):
                id_item = self.table.item(row, 0)
                if id_item is None or int(id_item.text()) not in completed_ids:
                    continue
                receipt_id = int(id_item.text())
                row_data = self._page_rows_by_id.get(receipt_id, {})
                row_data.update({
                    "estado_facturacion": app.BILLING_INVOICED,
                    "estado_documento": app.DOCUMENT_FINAL,
                    "estado_facturacion_por": actor,
                    "estado_facturacion_at": changed_at,
                    "referencia_facturacion": "VALIDACION_MASIVA",
                })
                for column, value in (
                    (9, app.billing_status_label(app.BILLING_INVOICED)),
                    (13, actor),
                    (14, changed_at),
                    (15, "VALIDACION_MASIVA"),
                    (16, app.document_state_label(app.DOCUMENT_FINAL)),
                ):
                    item = self.table.item(row, column)
                    if item is not None:
                        item.setText(str(value))
                        item.setToolTip(str(value))
        finally:
            self.table.setUpdatesEnabled(True)
        self._refresh_history_row_colors(
            bool(getattr(self.main_window, "is_dark_mode", False))
        )
        self._load_metrics_async(self._query_generation, include_filters=False)
        self._update_history_pagination()
        app.FloatingToast(
            "Validación masiva: "
            f"{summary.get('completed', 0)} facturados, "
            f"{summary.get('already_invoiced', 0)} ya facturados, "
            f"{summary.get('failed', 0)} no procesados · {float(elapsed):.2f}s",
            self,
            is_error=bool(summary.get("failed")),
        ).show()

    @Slot(str)
    def _bulk_invoice_failed(self, message):
        QMessageBox.warning(self, "Validación masiva", str(message))

    @Slot()
    def _bulk_invoice_finished(self):
        worker = self._bulk_invoice_worker
        self._bulk_invoice_worker = None
        if worker is not None:
            worker.deleteLater()
        self._update_history_pagination()
        self._update_action_state()

    def change_selected_status(self, target_status):
        receipt = self._selected_receipt()
        if not receipt:
            app.FloatingToast("Selecciona un recibo", self, is_error=True).show()
            return
        if not app.run_billing_status_dialog(
            self, receipt, target_status, self.main_window.current_user
        ):
            return
        try:
            self.load_rows()
            if target_status == app.BILLING_PENDING:
                if self.main_window.open_receipt_in_billing(int(receipt["id"])):
                    self.accept()
                    app.FloatingToast(
                        "Recibo reabierto · revisa todos los datos y regenera el PDF",
                        self.main_window,
                    ).show()
                    return
            app.FloatingToast(
                f"Estado actualizado: {app.billing_status_label(target_status)}", self
            ).show()
        except Exception as exc:
            QMessageBox.critical(self, "Estado de facturación", str(exc))

    def assign_selected_audit(self):
        receipt = self._selected_receipt()
        if not receipt:
            app.FloatingToast("Selecciona un recibo", self, is_error=True).show()
            return
        release = bool(receipt.get("auditoria_asignada_a"))
        try:
            app.assign_receipt_for_audit(
                int(receipt["id"]), self.main_window.current_user, release=release
            )
            self.load_rows()
            app.FloatingToast(
                "Recibo liberado" if release else "Recibo asignado para revisión", self
            ).show()
        except Exception as exc:
            QMessageBox.critical(self, "Cola de auditoría", str(exc))

    def show_billing_history(self):
        receipt = self._selected_receipt()
        if not receipt:
            app.FloatingToast("Selecciona un recibo", self, is_error=True).show()
            return
        if not app.user_has_permission(self.main_window.current_user, app.PERMISSION_VIEW_BILLING_AUDIT):
            app.FloatingToast("Tu rol no puede consultar este historial", self, is_error=True).show()
            return
        app.BillingHistoryDialog(receipt, self).exec()

    def show_context_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        self.table.selectRow(row)

        menu = QMenu(self)
        a_open = QAction("📄 Abrir PDF", self)
        a_edit = QAction("✏️ Editar Recibo", self)

        a_open.triggered.connect(self.open_selected_receipt)
        a_edit.triggered.connect(self.edit_selected_receipt)

        menu.addAction(a_open)
        receipt = self._selected_receipt() or {}
        status = receipt.get("estado_facturacion") or app.BILLING_UNCLASSIFIED
        document_state = receipt.get("estado_documento") or app.DOCUMENT_PRELIMINARY
        if status in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED) and app.user_has_permission(
            self.main_window.current_user, app.PERMISSION_EDIT_PENDING
        ):
            menu.addAction(a_edit)
        if self.btn_authorization.isEnabled():
            menu.addAction("Registrar autorización…", self.edit_selected_authorization)
        menu.addSeparator()
        transitions = [
            (
                "Confirmar como facturado",
                app.BILLING_INVOICED,
                app.PERMISSION_VALIDATE_RECEIPT,
                status in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED)
                and document_state == app.DOCUMENT_READY,
            ),
            (
                "Marcar como no facturado",
                app.BILLING_NOT_INVOICED,
                app.PERMISSION_MARK_NOT_INVOICED,
                status in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED),
            ),
            (
                "Reabrir para corrección",
                app.BILLING_PENDING,
                app.PERMISSION_REOPEN_RECEIPT,
                status in (app.BILLING_INVOICED, app.BILLING_NOT_INVOICED),
            ),
        ]
        for label, target, permission, valid in transitions:
            if valid and app.user_has_permission(self.main_window.current_user, permission):
                action = menu.addAction(label)
                action.triggered.connect(
                    lambda _checked=False, value=target: self.change_selected_status(
                        value
                    )
                )
        if app.user_has_permission(
            self.main_window.current_user, app.PERMISSION_VIEW_BILLING_AUDIT
        ):
            history_action = menu.addAction("Ver historial de validación")
            history_action.triggered.connect(self.show_billing_history)
            if (
                status in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED)
                and document_state == app.DOCUMENT_READY
            ):
                assignee = str(receipt.get("auditoria_asignada_a") or "")
                current_username = self.main_window.current_user.get("username", "")
                if (
                    not assignee
                    or assignee == current_username
                    or app.is_administrator(self.main_window.current_user)
                ):
                    assign_action = menu.addAction(
                        "Liberar de mi cola" if assignee else "Asignarme para revisión"
                    )
                    assign_action.triggered.connect(self.assign_selected_audit)

        if app.user_has_permission(
            self.main_window.current_user, app.PERMISSION_DELETE_PENDING
        ):
            a_del = QAction("Mover a papelera", self)
            a_del.triggered.connect(self.delete_selected_receipt)
            a_del_sel = QAction("Mover seleccionados a papelera", self)
            a_del_sel.triggered.connect(self.delete_selected_receipts)
            menu.addSeparator()
            menu.addAction(a_del)
            menu.addAction(a_del_sel)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    def delete_selected_receipts(self):
        if not app.user_has_permission(self.main_window.current_user, app.PERMISSION_DELETE_PENDING):
            app.FloatingToast("Tu rol no puede mover recibos a la papelera", self, is_error=True).show()
            return
        rows = sorted(set(idx.row() for idx in self.table.selectionModel().selectedRows()))
        if not rows:
            app.FloatingToast("Selecciona al menos un recibo para eliminar", self, is_error=True).show()
            return
        count = len(rows)
        details = []
        receipt_ids = []
        for row in rows:
            receipt_ids.append(int(self.table.item(row, 0).text()))
            details.append(
                f"Recibo Nº {self.table.item(row, 1).text()}\n"
                f"Paciente: {self.table.item(row, 2).text()}\n"
                f"Fecha: {self.table.item(row, 3).text()}\n"
                f"Total: {self.table.item(row, 7).text()}"
            )
        confirmation = "\n\n".join(details[:8])
        if count > 8:
            confirmation += f"\n\n... y {count - 8} recibo(s) más."
        question = (
            "\n\n¿Desea mover este recibo a la papelera?"
            if count == 1
            else "\n\n¿Desea mover estos recibos a la papelera?"
        )
        if QMessageBox.question(
            self, "Mover a papelera",
            confirmation + question,
            QMessageBox.Yes | QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        if self._deletion_in_progress:
            return
        self._deletion_in_progress = True
        self.btn_delete_receipt.setEnabled(False)
        self.btn_delete_selected.setEnabled(False)
        self.lbl_count.setText("Moviendo a papelera…")
        worker = ReceiptHistoryDeleteWorker(
            receipt_ids,
            self.main_window.current_user,
            "Movido desde el historial de recibos",
            parent=self,
        )
        self._delete_worker = worker
        worker.succeeded.connect(self._on_receipts_moved_to_trash)
        worker.failed.connect(self._on_receipts_move_failed)
        worker.start()

    def _on_receipts_moved_to_trash(self, deleted_rows, elapsed):
        self._deletion_in_progress = False
        deleted_ids = {int(row["id"]) for row in deleted_rows}
        self.table.setUpdatesEnabled(False)
        try:
            for row in range(self.table.rowCount() - 1, -1, -1):
                if int(self.table.item(row, 0).text()) in deleted_ids:
                    self.table.removeRow(row)
            for receipt_id in deleted_ids:
                self._page_rows_by_id.pop(receipt_id, None)
        finally:
            self.table.setUpdatesEnabled(True)
        self._receipt_total = max(0, int(self._receipt_total) - len(deleted_ids))
        page_count = max(
            1,
            (self._receipt_total + self._receipt_limit - 1)
            // self._receipt_limit,
        )
        if self._receipt_page >= page_count and self._receipt_page > 0:
            self._receipt_page = page_count - 1
            self.load_rows(reset=False, refresh_metrics=True)
            return
        self._update_history_pagination()
        self._update_action_state()
        self._load_metrics_async(self._query_generation, include_filters=False)
        app.FloatingToast(
            f"✅ {len(deleted_ids)} recibo(s) movido(s) en {float(elapsed):.2f}s",
            self,
        ).show()
        for widget in QApplication.topLevelWidgets():
            if type(widget).__name__ == "ReceiptTrashDialog":
                QTimer.singleShot(0, widget.load_rows)

    def _on_receipts_move_failed(self, message):
        self._deletion_in_progress = False
        self._update_history_pagination()
        self._update_action_state()
        QMessageBox.warning(self, "No se pudieron mover", str(message))

    def _append_row(self, row_data):
        row = self.table.rowCount()
        self.table.insertRow(row)
        status = str(row_data.get("estado_facturacion") or app.BILLING_UNCLASSIFIED)
        pdf_filename = row_data.get("pdf_filename") or ""
        pdf_path = os.path.join(app.PDFS_DIR, pdf_filename) if pdf_filename else ""
        is_backdated = row_data.get("is_backdated", 0)
        display_ars = (
            "SIN SEGURO"
            if row_data.get("tipo_cobertura") == "NO_ASEGURADO"
            else row_data.get("ars", "")
        )
        values = [
            row_data.get("id", ""),
            row_data.get("numero", ""),
            row_data.get("nombre", ""),
            row_data.get("fecha", ""),
            "⏱️ Alterno" if is_backdated else "✅ Principal",
            row_data.get("created_at", ""),
            display_ars,
            f"RD$ {float(row_data.get('total', 0.0)):,.2f}",
            row_data.get("username", ""),
            app.billing_status_label(status),
            row_data.get("auditoria_asignada_a") or "",
            f"{int(row_data.get('auditoria_antiguedad_dias') or 0)} días",
            f"{app.audit_risk_label(row_data.get('auditoria_riesgo', 0))} ({int(row_data.get('auditoria_riesgo') or 0)})",
            row_data.get("estado_facturacion_por") or "",
            row_data.get("estado_facturacion_at") or "",
            row_data.get("referencia_facturacion") or "",
            (
                "Sin vínculo a atención · "
                + app.document_state_label(row_data.get("estado_documento"))
                if row_data.get("verification_bypassed")
                and not row_data.get("admission_atencion_id")
                else app.document_state_label(row_data.get("estado_documento"))
            )
            + (
                " · REVISIÓN PENDIENTE"
                if row_data.get("review_status") == app.AUTH_REVIEW_PENDING
                else ""
            ),
            row_data.get("numero_autorizacion") or "",
            pdf_path,
        ]
        foreground, background = app.receipt_history_palette(
            status,
            row_data.get("estado_documento"),
            bool(getattr(self.main_window, "is_dark_mode", False)),
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            item.setForeground(QColor(foreground))
            item.setBackground(QColor(background))
            if column in (9, 16, 12):
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            if column == 7:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            elif column in (0, 1, 3, 4, 5, 11, 14):
                item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, column, item)
        if hasattr(self, "history_workspace"):
            self.history_workspace.row_added(row)

    def _history_filter_values(self):
        document_value = self.document_edit.text()
        document_type = self.document_type_combo.currentData()
        period = self.period_filter.definition()
        high_role = self._is_high_history_role()
        user_selection = self.user_filter.filter_data()
        ars = self.ars_combo.currentText().strip()
        if ars.casefold() == "todas las ars":
            ars = ""
        return {
            "sort_order": self.history_workspace.sort
            if hasattr(self, "history_workspace")
            else "recent",
            "flow_filter": self.history_workspace.flow
            if hasattr(self, "history_workspace")
            else "all",
            "patient_or_receipt": self.search_edit.text(),
            "nss": document_value if document_type == "nss" else "",
            "cedula": document_value if document_type == "cedula" else "",
            "ars": ars,
            "usernames": user_selection["values"],
            "user_mode": user_selection["mode"],
            "billing_status": (
                self.status_combo.currentData() if high_role else app.BILLING_ALL
            ),
            "assignment_filter": (
                self.assignment_combo.currentData()
                if high_role
                else app.AUDIT_ASSIGNMENT_ALL
            ),
            "current_username": self.main_window.current_user.get("username", ""),
            "date_from": period["date_from"],
            "date_to": period["date_to"],
        }

    def _set_history_query_busy(self, busy):
        self.btn_search.setEnabled(not busy)
        self.btn_clear_filters.setEnabled(not busy)
        if busy:
            self.btn_previous_page.setEnabled(False)
            self.btn_next_page.setEnabled(False)

    def _load_metrics_async(self, generation, include_filters=False):
        if self._metrics_worker is not None and self._metrics_worker.isRunning():
            self._metrics_worker.requestInterruption()
        worker = ReceiptHistoryMetricsWorker(
            generation,
            include_filters=include_filters,
            include_metrics=self._is_high_history_role(),
            parent=self,
        )
        self._metrics_worker = worker
        worker.loaded.connect(self._on_history_metrics_loaded)
        worker.failed.connect(self._on_history_metrics_failed)
        worker.start()

    def _on_history_metrics_loaded(self, generation, payload):
        if generation != self._query_generation:
            return
        errors = payload.get("_errors") or {}
        if self._is_high_history_role():
            if errors.get("metrics"):
                self.billing_summary.setText("VALIDACIÓN\nNo disponible")
                self.billing_totals_summary.setText("FACTURACIÓN\nNo disponible")
                self.historical_summary.setText("HISTÓRICO\nNo disponible")
                self.audit_queue_summary.setText(
                    "No se pudo actualizar la cola de auditoría."
                )
                app.write_runtime_log("Historial de recibos: métricas no disponibles")
            else:
                summary = payload.get("summary") or {}
                pending = summary.get(app.BILLING_PENDING, {})
                invoiced = summary.get(app.BILLING_INVOICED, {})
                not_invoiced = summary.get(app.BILLING_NOT_INVOICED, {})
                historical = summary.get(app.BILLING_UNCLASSIFIED, {})
                self.billing_summary.setText(
                    "VALIDACIÓN\n"
                    f"{int(pending.get('receipts') or 0):,} recibos · "
                    f"RD$ {float(pending.get('total') or 0):,.2f}"
                )
                self.billing_totals_summary.setText(
                    "FACTURACIÓN\n"
                    f"Facturados: {int(invoiced.get('receipts') or 0):,} · "
                    f"No facturados: {int(not_invoiced.get('receipts') or 0):,}"
                )
                self.historical_summary.setText(
                    "HISTÓRICO\n"
                    f"{int(historical.get('receipts') or 0):,} recibos · "
                    f"RD$ {float(historical.get('total') or 0):,.2f}"
                )
                queue = payload.get("queue") or {}
                self.audit_queue_summary.setText(
                    f"COLA DE AUDITORÍA · {int(queue.get('receipts') or 0):,} pendientes · "
                    f"RD$ {float(queue.get('total') or 0):,.2f} · "
                    f"Preliminares: {int(queue.get('preliminary') or 0):,} · "
                    f"Listos: {int(queue.get('ready') or 0):,} · "
                    f"Sin asignar: {int(queue.get('unassigned') or 0):,} · "
                    f"≥3 días: {int(queue.get('overdue') or 0):,}"
                )
        options = payload.get("filters")
        if options:
            selected_ars = (
                self.ars_combo.currentText()
                if self.ars_combo.currentIndex() > 0
                else ""
            )
            self._loading_filters = True
            try:
                self.user_filter.set_values(
                    options.get("users") or [],
                    preserve=True,
                )
                self.ars_combo.clear()
                self.ars_combo.addItem("Todas las ARS", "")
                self.ars_combo.addItems(options.get("ars") or [])
                ars_index = self.ars_combo.findText(selected_ars)
                if ars_index >= 0:
                    self.ars_combo.setCurrentIndex(ars_index)
            finally:
                self._loading_filters = False
            self._update_filter_summary()
        elif errors.get("filters"):
            app.write_runtime_log("Historial de recibos: filtros no disponibles")
        if hasattr(self, "history_workspace"):
            self.history_workspace.metrics_loaded(payload)

    def _on_history_metrics_failed(self, generation, message):
        if generation == self._query_generation:
            app.write_runtime_log("Historial de recibos: métricas fallaron")
            self.billing_summary.setText("VALIDACIÓN\nNo disponible")
            self.billing_totals_summary.setText(
                "FACTURACIÓN\nNo disponible"
            )
            self.historical_summary.setText("HISTÓRICO\nNo disponible")
            self.audit_queue_summary.setText("No se pudo actualizar la cola de auditoría.")

    def _update_history_pagination(self):
        total = int(self._receipt_total or 0)
        page_count = max(1, (total + self._receipt_limit - 1) // self._receipt_limit)
        self.lbl_count.setText("Sin recibos" if total == 0 else f"{total:,} resultado(s)")
        self.lbl_page.setText(f"Página {self._receipt_page + 1} de {page_count}")
        self.btn_previous_page.setEnabled(self._receipt_page > 0)
        self.btn_next_page.setEnabled((self._receipt_page + 1) * self._receipt_limit < total)

    def _on_history_page_loaded(self, generation, rows, elapsed):
        if generation != self._query_generation:
            return
        selected_id = None
        if self.table.currentRow() >= 0 and self.table.item(self.table.currentRow(), 0):
            selected_id = self.table.item(self.table.currentRow(), 0).text()
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(0)
            self._page_rows_by_id = {int(row["id"]): dict(row) for row in rows}
            for row_data in rows:
                self._append_row(row_data)
        finally:
            self.table.setUpdatesEnabled(True)
        self.lbl_count.setText(
            f"{len(rows):,} recibo(s) en esta página · calculando total…"
        )
        self.lbl_query_error.clear()
        self._set_history_query_busy(False)
        if selected_id:
            for row in range(self.table.rowCount()):
                if self.table.item(row, 0).text() == selected_id:
                    self.table.selectRow(row)
                    break
        self._update_action_state()
        app.write_runtime_log(f"Historial: primera página lista en {float(elapsed):.3f}s")

    def _on_history_count_loaded(self, generation, total, elapsed):
        if generation != self._query_generation:
            return
        self._receipt_total = int(total)
        self._update_history_pagination()

    def _on_history_query_failed(self, generation, message):
        if generation != self._query_generation:
            return
        app.write_runtime_log("Historial de recibos: consulta paginada falló")
        self._set_history_query_busy(False)
        self.table.setRowCount(0)
        self._page_rows_by_id = {}
        self._receipt_total = 0
        self.lbl_count.setText("No se pudo cargar el historial")
        self.lbl_query_error.setText(f"Error al consultar el historial: {message}")
        self.btn_previous_page.setEnabled(False)
        self.btn_next_page.setEnabled(False)
        self._update_action_state()

    def load_rows(self, reset=True, refresh_metrics=False, refresh_filters=False):
        selected_id = None
        if self.table.currentRow() >= 0 and self.table.item(self.table.currentRow(), 0):
            selected_id = self.table.item(self.table.currentRow(), 0).text()
        if reset:
            self._receipt_page = 0
        self._query_generation += 1
        generation = self._query_generation
        if self._page_worker is not None and self._page_worker.isRunning():
            self._page_worker.cancel()
        self.lbl_query_error.clear()
        self.lbl_count.setText("Cargando primera página…")
        self._set_history_query_busy(True)
        worker = ReceiptHistoryPageWorker(
            generation,
            self._history_filter_values(),
            self._receipt_limit,
            self._receipt_page * self._receipt_limit,
            parent=self,
        )
        self._page_worker = worker
        worker.page_loaded.connect(self._on_history_page_loaded)
        worker.count_loaded.connect(self._on_history_count_loaded)
        worker.failed.connect(self._on_history_query_failed)
        worker.start()
        if refresh_metrics or refresh_filters:
            self._load_metrics_async(generation, include_filters=refresh_filters)

    def open_selected_receipt(self):
        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un recibo", self, is_error=True).show()
            return
        active_worker = getattr(self, "_receipt_document_worker", None)
        if active_worker is not None and active_worker.isRunning():
            return
        receipt_id = int(self.table.item(row, 0).text())
        self.btn_open_receipt.setEnabled(False)
        self.btn_open_receipt.setText("Generando…")
        worker = app.ReceiptDocumentOpenWorker(receipt_id, self)
        self._receipt_document_worker = worker
        worker.ready.connect(self._receipt_document_ready)
        worker.failed.connect(self._receipt_document_failed)
        worker.finished.connect(self._receipt_document_finished)
        worker.start()

    def _receipt_document_ready(self, pdf_path):
        if not app.open_file_path(pdf_path):
            QMessageBox.warning(
                self,
                "Recibos",
                "El sistema no pudo abrir el documento generado.",
            )

    def _receipt_document_failed(self, message):
        QMessageBox.warning(self, "Recibos", str(message))

    def _receipt_document_finished(self):
        self.btn_open_receipt.setText("Abrir PDF")
        self._update_action_state()
        worker = getattr(self, "_receipt_document_worker", None)
        self._receipt_document_worker = None
        if worker is not None:
            worker.deleteLater()

    def edit_selected_authorization(self):
        from receipt_authorization_dialog import open_receipt_authorization

        open_receipt_authorization(self, app)

    def edit_selected_receipt(self):
        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un recibo para editar", self, is_error=True).show()
            return
        receipt = self._selected_receipt()
        status = str((receipt or {}).get("estado_facturacion") or app.BILLING_UNCLASSIFIED)
        if status not in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED):
            QMessageBox.warning(
                self, "Edición bloqueada",
                "Este recibo ya fue revisado. Debe reabrirse como pendiente antes de modificarlo.",
            )
            return
        if not app.user_has_permission(self.main_window.current_user, app.PERMISSION_EDIT_PENDING):
            app.FloatingToast("Tu rol no puede editar recibos pendientes", self, is_error=True).show()
            return
        if self.main_window.open_receipt_in_billing(int(receipt["id"])):
            self.accept()

    def delete_selected_receipt(self):
        if not app.user_has_permission(self.main_window.current_user, app.PERMISSION_DELETE_PENDING):
            app.FloatingToast("Tu rol no puede mover recibos a la papelera", self, is_error=True).show()
            return

        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un recibo para eliminar", self, is_error=True).show()
            return
            
        self.table.clearSelection()
        self.table.selectRow(row)
        self.delete_selected_receipts()
