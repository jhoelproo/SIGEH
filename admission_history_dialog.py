"""Historial de admisión: the admission history dialog and its background workers.

Moved out of CALCULOS_QT.py unchanged in behaviour. The dialog still uses the
admission queries, widgets and helpers that live in CALCULOS_QT and reaches
them as ``app.<name>``: CALCULOS_QT binds its own module object with
``bind_application`` before it imports these names. The dialog cannot simply
``import CALCULOS_QT``: the executable runs that file as ``__main__``, so the
import would load a second copy with its own connection pool and state. Going
through the module object also keeps tests that patch ``CALCULOS_QT.<name>``
effective here.
"""

import os
from time import perf_counter
from types import ModuleType

from PySide6.QtCore import QDate, Qt, QThread, QTimer, Signal  # type: ignore
from PySide6.QtGui import QColor  # type: ignore
from PySide6.QtWidgets import (  # type: ignore
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app_icons import APP_ICONS

app: ModuleType | None = None


def bind_application(module: ModuleType) -> None:
    """Give this module the CALCULOS_QT module whose helpers it calls."""
    global app
    app = module


class AdmissionHistoryLoadWorker(QThread):
    """One cancellable history batch; widgets are updated only by signals."""

    loaded = Signal(object)
    failed = Signal(object)

    def __init__(self, filters, current_user, generation, parent=None):
        super().__init__(parent)
        self.filters = dict(filters or {})
        self.current_user = dict(current_user or {})
        self.generation = int(generation)

    def run(self):
        started = perf_counter()
        try:
            if not app.can_access_billing_admission_history(self.current_user):
                raise PermissionError(
                    "Tu rol no puede consultar el Historial de Admisión para Facturación."
                )
            result = app.list_admission_history(
                current_user=self.current_user,
                **self.filters,
            )
            if self.isInterruptionRequested():
                return
            result = dict(result or {})
            result["generation"] = self.generation
            result["elapsed_ms"] = (perf_counter() - started) * 1000.0
            self.loaded.emit(result)
        except Exception as exc:
            elapsed_ms = (perf_counter() - started) * 1000.0
            category = app._classify_billing_admission_error(exc)
            if not getattr(exc, "_billing_admission_failure_logged", False):
                category = app.log_billing_admission_query_failure(
                    exc,
                    operation="AdmissionHistoryLoadWorker",
                    sql_stage="WORKER",
                    current_user=self.current_user,
                    elapsed_ms=elapsed_ms,
                )
            self.failed.emit({
                "generation": self.generation,
                "message": category,
                "elapsed_ms": elapsed_ms,
            })


def _admission_projection_repair_callback(owner):
    """Locate the integrated Admission runtime without coupling worker to widgets."""
    parent = owner.parentWidget() if hasattr(owner, "parentWidget") else None
    for candidate in (owner, parent):
        workspace = getattr(candidate, "emergency_workspace", None)
        runtime = getattr(
            getattr(workspace, "full_page", None), "_hybrid_runtime", None
        )
        repair = getattr(runtime, "repair_admission_attention_projection", None)
        if callable(repair):
            return repair
    return None


class AdmissionHistoryEligibilityWorker(QThread):
    resolved = Signal(object, float)
    failed = Signal(str, float)

    def __init__(
        self,
        row_data,
        current_user,
        session_id="",
        parent=None,
        *,
        projection_repair=None,
    ):
        super().__init__(parent)
        self.row_data = dict(row_data or {})
        self.current_user = dict(current_user or {})
        self.session_id = str(session_id or "")
        self.projection_repair = projection_repair

    def _evaluate_selection(self, global_attention_id):
        return app.evaluate_attention_billing_eligibility(
            int(self.row_data.get("attention_id") or 0),
            self.current_user,
            source_instance_id=str(self.row_data.get("source_instance_id") or "LEGACY"),
            global_attention_id=global_attention_id,
            session_id=self.session_id,
        )

    def run(self):
        started = perf_counter()
        try:
            global_attention_id = str(
                self.row_data.get("global_attention_id") or ""
            ).strip()
            result = self._evaluate_selection(global_attention_id)
            if not result.get("_projection") and global_attention_id and callable(self.projection_repair):
                if self.projection_repair(global_attention_id):
                    result = self._evaluate_selection(global_attention_id)
            self.resolved.emit(result, (perf_counter() - started) * 1000.0)
        except Exception as exc:
            elapsed_ms = (perf_counter() - started) * 1000.0
            category = app._classify_billing_admission_error(exc)
            if not getattr(exc, "_billing_admission_failure_logged", False):
                category = app.log_billing_admission_query_failure(
                    exc,
                    operation="AdmissionHistoryEligibilityWorker",
                    sql_stage="ELIGIBILITY_REVALIDATION",
                    current_user=self.current_user,
                    context={
                        "turn_id": self.row_data.get("processing_turn_id"),
                        "operational_source_id": self.row_data.get(
                            "operational_source_id"
                        ),
                    },
                    elapsed_ms=elapsed_ms,
                )
            self.failed.emit(category, elapsed_ms)


class AdmissionHistoryDialog(QDialog):
    """Progressive server-side Admission history for Billing."""

    HEADERS = (
        "Atención", "Paciente", "Cédula", "NSS", "Fecha y hora",
        "Turno", "Tipo", "ARS", "Usuario Admisión", "Hoja", "Recibo",
        "Estado facturación", "Origen",
    )

    def done(self, result):
        if getattr(self, "_cancellation_worker", None) is None:
            super().done(result)

    def __init__(self, current_user=None, parent=None, *, initial_search=True):
        requested_user = dict(current_user or {})
        if not app.can_access_billing_admission_history(requested_user):
            raise PermissionError(
                "Tu rol no puede consultar el Historial de Admisión para Facturación."
            )
        super().__init__(parent)
        self.current_user = requested_user
        self._full_history = app.can_bill_older_attention(self.current_user)
        self._page_size = 50
        self._cursor = None
        self._has_more = True
        self._generation = 0
        self._workers = set()
        self._loading_generations = set()
        self._seen_keys = set()
        self._reset_generation = -1
        self._selection_key = None
        self._saved_scroll_value = 0
        self._closing = False
        self._selected_for_billing = None
        self._selected_receipt_id = None
        self._eligibility_worker = None
        self._document_worker = None
        self.setWindowTitle("Historial de Admisión")
        self.setMinimumSize(1020, 600)
        self.resize(1360, 760)
        root = QVBoxLayout(self)

        title = QLabel("Historial central de Admisión")
        title.setObjectName("ModernDialogTitle")
        subtitle = QLabel(
            "Consulta progresiva de atenciones y su vínculo documental. "
            + (
                "Tus permisos permiten consultar el historial completo."
                if self._full_history
                else "Tus permisos permiten enviar emergencias de los últimos 2 días."
            )
        )
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)

        filters_card = QWidget()
        filters_card.setObjectName("ModernCard")
        filters = QGridLayout(filters_card)
        filters.setContentsMargins(12, 10, 12, 10)
        filters.setHorizontalSpacing(8)
        filters.setVerticalSpacing(7)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(
            "Nombre, cédula, NSS, atención o recibo"
        )
        self.search_edit.setClearButtonEnabled(True)
        self.range_check = QCheckBox("Aplicar rango")
        self.date_from = QDateEdit(QDate.currentDate().addYears(-1))
        self.date_to = QDateEdit(QDate.currentDate())
        for editor in (self.date_from, self.date_to):
            editor.setCalendarPopup(True)
            editor.setDisplayFormat("dd-MM-yyyy")
        self.turn_combo = QComboBox()
        if self._full_history:
            self.turn_combo.addItem("Todo el historial", "TODOS")
        else:
            self.turn_combo.addItem("Últimos 2 días + turno vigente", "TODOS")
        self.turn_combo.addItem("Turno actual", "ACTUAL")
        self.turn_combo.addItem("Atenciones heredadas", "HEREDADO")
        self.ars_edit = QLineEdit()
        self.ars_edit.setPlaceholderText("Todas las ARS")
        self.sheet_combo = QComboBox()
        self.sheet_combo.addItem("Todas las hojas", "TODOS")
        self.sheet_combo.addItem("Con hoja", "CON_HOJA")
        self.sheet_combo.addItem("Sin hoja", "SIN_HOJA")
        self.receipt_combo = QComboBox()
        self.receipt_combo.addItem("Todos los vínculos", "TODOS")
        self.receipt_combo.addItem("Con recibo", "CON_RECIBO")
        self.receipt_combo.addItem("Sin recibo", "SIN_RECIBO")
        self.status_combo = QComboBox()
        self.status_combo.addItem("Todos los estados", "TODOS")
        for value in app.BILLING_STATUSES:
            self.status_combo.addItem(app.billing_status_label(value), value)
        allow_uninsured = app.can_view_uninsured_patients(self.current_user)
        self.coverage_combo = QComboBox(filters_card)
        if allow_uninsured:
            self.coverage_combo.addItem("Todos", "TODOS")
            self.coverage_combo.addItem("Asegurados", "ASEGURADOS")
            self.coverage_combo.addItem("Sin seguro", "SIN_SEGURO")
        else:
            self.coverage_combo.addItem("Asegurados", "ASEGURADOS")
        self.coverage_combo.setVisible(allow_uninsured)
        self.search_button = QPushButton("Buscar")
        self.clear_button = QPushButton("Limpiar")
        app.set_button_role(self.search_button, "info")
        app.set_button_role(self.clear_button, "neutral")

        filters.addWidget(QLabel("Búsqueda:"), 0, 0)
        filters.addWidget(self.search_edit, 0, 1, 1, 3)
        filters.addWidget(self.range_check, 0, 4)
        filters.addWidget(self.date_from, 0, 5)
        filters.addWidget(self.date_to, 0, 6)
        filters.addWidget(QLabel("Turno:"), 1, 0)
        filters.addWidget(self.turn_combo, 1, 1)
        filters.addWidget(QLabel("ARS:"), 1, 2)
        filters.addWidget(self.ars_edit, 1, 3)
        filters.addWidget(self.sheet_combo, 1, 4)
        filters.addWidget(self.receipt_combo, 1, 5)
        filters.addWidget(self.status_combo, 1, 6)
        if allow_uninsured:
            filters.addWidget(QLabel("Cobertura:"), 2, 0)
            filters.addWidget(self.coverage_combo, 2, 1)
        filters.addWidget(self.search_button, 2, 5)
        filters.addWidget(self.clear_button, 2, 6)
        root.addWidget(filters_card)

        self.hint = QLabel("Cargando primer bloque de 50…")
        self.hint.setObjectName("ModernInfoBand")
        root.addWidget(self.hint)
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(64)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        widths = (65, 170, 90, 90, 120, 50, 90, 95, 185, 85, 75, 145, 135)
        for column, width in enumerate(widths):
            if column != 1:
                self.table.setColumnWidth(column, width)
        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.total_label = QLabel("0 atenciones cargadas")
        self.loading_label = QLabel("")
        self.use_button = QPushButton("Usar en Facturación")
        self.open_sheet_button = QPushButton("Abrir hoja")
        self.open_receipt_button = QPushButton("Abrir recibo")
        self.refresh_button = QPushButton("Actualizar")
        self.close_button = QPushButton("Cerrar")
        self.cancel_inherited_button = QPushButton("Anular heredada pendiente")
        self.cancel_inherited_button.setVisible(app.is_administrator(self.current_user))
        app.set_button_role(self.cancel_inherited_button, "danger")
        self.cancel_inherited_button.clicked.connect(
            lambda: app._cancel_historical_admission_from_dialog(self, self._selected_row_data(), self.search)
        )
        app.set_button_role(self.use_button, "success")
        app.set_button_role(self.open_sheet_button, "info")
        app.set_button_role(self.open_receipt_button, "info")
        app.set_button_role(self.refresh_button, "neutral")
        app.set_button_role(self.close_button, "neutral")
        self.use_button.setProperty("semanticIcon", "verify")
        self.open_sheet_button.setProperty("semanticIcon", "preview")
        self.open_receipt_button.setProperty("semanticIcon", "open")
        self.refresh_button.setProperty("semanticIcon", "refresh")
        self.close_button.setProperty("semanticIcon", "cancel")
        self.close_button.setAutoDefault(False)
        # Status on its own line so the action row keeps every label whole,
        # and the destructive action sits apart from the safe ones.
        status_row = QHBoxLayout()
        status_row.addWidget(self.total_label)
        status_row.addSpacing(12)
        status_row.addWidget(self.loading_label)
        status_row.addStretch(1)
        root.addLayout(status_row)
        footer.addWidget(self.cancel_inherited_button)
        footer.addStretch(1)
        footer.addWidget(self.use_button)
        footer.addWidget(self.open_sheet_button)
        footer.addWidget(self.open_receipt_button)
        footer.addWidget(self.refresh_button)
        footer.addWidget(self.close_button)
        root.addLayout(footer)

        self.search_button.clicked.connect(self.search)
        self.search_edit.returnPressed.connect(self.search)
        self.ars_edit.returnPressed.connect(self.search)
        self.search_edit.textChanged.connect(self._schedule_search)
        self.ars_edit.textChanged.connect(self._schedule_search)
        self.clear_button.clicked.connect(self.clear_filters)
        self.use_button.clicked.connect(self._use_selected_for_billing)
        self.open_sheet_button.clicked.connect(self._open_selected_sheet)
        self.open_receipt_button.clicked.connect(self._open_selected_receipt)
        self.refresh_button.clicked.connect(self.search)
        self.close_button.clicked.connect(self.reject)
        self.range_check.toggled.connect(self._update_date_enabled)
        self.filter_timer = QTimer(self)
        self.filter_timer.setSingleShot(True)
        self.filter_timer.setInterval(250)
        self.filter_timer.timeout.connect(self.search)
        for combo in (
            self.turn_combo, self.sheet_combo, self.receipt_combo,
            self.status_combo, self.coverage_combo,
        ):
            combo.currentIndexChanged.connect(self._schedule_search)
        self.range_check.toggled.connect(self._schedule_search)
        self.date_from.dateChanged.connect(self._schedule_range_search)
        self.date_to.dateChanged.connect(self._schedule_range_search)
        self.table.verticalScrollBar().valueChanged.connect(
            self._maybe_load_more
        )
        self.table.itemSelectionChanged.connect(self._update_action_state)
        self.table.itemDoubleClicked.connect(
            lambda _item: self._activate_selected_row()
        )
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        self._update_date_enabled(False)
        self._update_action_state()
        APP_ICONS.register_scope(self)
        self._schedule_initial_search(initial_search)

    def _schedule_initial_search(self, enabled):
        if enabled:
            QTimer.singleShot(0, self.search)

    def _update_date_enabled(self, enabled):
        self.date_from.setEnabled(bool(enabled))
        self.date_to.setEnabled(bool(enabled))

    def _schedule_search(self, *_args):
        if self._closing:
            return
        self._generation += 1
        self.filter_timer.start()

    def _schedule_range_search(self, *_args):
        if self.range_check.isChecked():
            self._schedule_search()

    def _filters(self):
        use_range = self.range_check.isChecked()
        return {
            "identifier": self.search_edit.text(),
            "date_from": (
                self.date_from.date().toString("yyyy-MM-dd")
                if use_range else ""
            ),
            "date_to": (
                self.date_to.date().toString("yyyy-MM-dd")
                if use_range else ""
            ),
            "turn_filter": self.turn_combo.currentData() or "TODOS",
            "ars": self.ars_edit.text(),
            "sheet_filter": self.sheet_combo.currentData() or "TODOS",
            "receipt_filter": self.receipt_combo.currentData() or "TODOS",
            "billing_status": self.status_combo.currentData() or "TODOS",
            "coverage_filter": (
                (self.coverage_combo.currentData() or "TODOS")
                if self.coverage_combo.isVisible() else "ASEGURADOS"
            ),
            "limit": self._page_size,
            "cursor": self._cursor,
        }

    def search(self):
        self.filter_timer.stop()
        if self.range_check.isChecked() and self.date_from.date() > self.date_to.date():
            QMessageBox.warning(
                self, "Rango inválido",
                "La fecha Desde no puede ser posterior a Hasta.",
            )
            return
        self._generation += 1
        self._cursor = None
        self._has_more = True
        selected = self._selected_row_data()
        self._selection_key = (
            str(selected.get("global_attention_id") or selected.get("source_instance_id") or "LEGACY"),
            int(selected.get("attention_id") or 0),
        ) if selected else None
        self._saved_scroll_value = self.table.verticalScrollBar().value()
        self._reset_generation = self._generation
        self.hint.setText("Consultando primer bloque de 50…")
        self._start_load()

    def _start_load(self):
        generation = self._generation
        if self._closing or not self._has_more:
            return
        if generation in self._loading_generations:
            return
        self._loading_generations.add(generation)
        self.search_button.setEnabled(False)
        self.loading_label.setText(
            "Cargando más atenciones..."
            if self.table.rowCount() else "Cargando atenciones..."
        )
        worker = AdmissionHistoryLoadWorker(
            self._filters(), self.current_user, generation, self
        )
        self._workers.add(worker)
        worker.loaded.connect(self._apply_result)
        worker.failed.connect(self._load_failed)
        worker.finished.connect(
            lambda w=worker, g=generation: self._worker_finished(w, g)
        )
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _apply_result(self, result):
        result = dict(result or {})
        generation = int(result.get("generation") or -1)
        if generation != self._generation or self._closing:
            return
        rows = list(result.get("rows") or [])
        replacing = generation == self._reset_generation
        if replacing:
            self.table.setUpdatesEnabled(False)
            self.table.setRowCount(0)
            self._seen_keys.clear()
            self._reset_generation = -1
        restored_row = -1
        for data in rows:
            key = (
                str(data.get("global_attention_id") or data.get("source_instance_id") or "LEGACY"),
                int(data.get("attention_id") or 0),
            )
            if key in self._seen_keys:
                continue
            self._seen_keys.add(key)
            self._append_row(data)
            if key == self._selection_key:
                restored_row = self.table.rowCount() - 1
        if replacing:
            self.table.setUpdatesEnabled(True)
            if restored_row >= 0:
                self.table.selectRow(restored_row)
                self.table.verticalScrollBar().setValue(self._saved_scroll_value)
        self._cursor = result.get("next_cursor")
        self._has_more = bool(result.get("has_more"))
        loaded = self.table.rowCount()
        self.total_label.setText(f"{loaded:,} atenciones cargadas")
        elapsed = float(result.get("elapsed_ms") or 0.0)
        app.write_runtime_log(
            f"Historial Admisión lote=50 ms={elapsed:.1f} filas={len(rows)}"
        )
        if loaded == 0:
            self.hint.setText("Sin datos para los filtros seleccionados.")
        elif self._has_more:
            self.hint.setText(
                f"{loaded:,} atenciones cargadas · desplázate para ver más."
            )
        else:
            self.hint.setText(
                f"No hay más atenciones. · {loaded:,} atenciones cargadas."
            )
        QTimer.singleShot(0, self._maybe_load_more)

    def _append_row(self, data):
        row = self.table.rowCount()
        self.table.insertRow(row)
        timestamp = " ".join(
            value for value in (
                str(data.get("service_date") or ""),
                str(data.get("service_time") or ""),
            ) if value
        )
        status_value = str(data.get("estado_facturacion") or "")
        status_text = "COMPLETO" if status_value == app.BILLING_INVOICED else "PENDIENTE"
        values = (
            data.get("attention_id"), data.get("patient_name"),
            app._identifier_mask(data.get("cedula_snapshot")),
            app._identifier_mask(data.get("nss_snapshot")), timestamp,
            data.get("turn_id"), data.get("service_type"),
            data.get("canonical_ars"), data.get("admission_username") or "—",
            "Generada" if data.get("has_detail_sheet") else "Pendiente",
            data.get("receipt_number") or "—", status_text,
            data.get("turn_scope") or "HISTÓRICO",
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value or ""))
            if column == 0:
                item.setData(Qt.UserRole, dict(data or {}))
                item.setToolTip(f"Estado de Admisión: {data.get('source_status') or 'ACTIVA'}")
            if column in (1, 8, 12):
                item.setToolTip(str(value or ""))
            if column == 11:
                if status_text == "COMPLETO":
                    item.setForeground(QColor("#0B6B45"))
                    item.setBackground(QColor("#DFF4EA"))
                else:
                    item.setForeground(QColor("#8A4B08"))
                    item.setBackground(QColor("#FFF1D6"))
                item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, column, item)
        self._update_action_state()

    def _selected_row_data(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        value = item.data(Qt.UserRole) if item else None
        return dict(value) if isinstance(value, dict) else None

    def _update_action_state(self):
        data = self._selected_row_data()
        authorized = app.can_access_billing_admission_history(self.current_user)
        access = app.evaluate_admission_billing_access(data, self.current_user)
        complete = str(access.get("billing_status") or "") in {
            app.BILLING_INVOICED, "COMPLETO", "FACTURADO", "FINAL"
        }
        receipt_id = int(access.get("receipt_id") or 0) if data else 0
        self.use_button.setText("Usar en Facturación")
        self.use_button.setEnabled(
            bool(authorized and data and access.get("can_use_for_billing"))
        )
        self.open_sheet_button.setEnabled(
            bool(authorized and data and data.get("has_detail_sheet"))
        )
        self.open_receipt_button.setText(
            "Abrir facturación"
            if complete
            else "Continuar facturación"
            if receipt_id > 0
            else "Abrir recibo"
        )
        self.open_receipt_button.setEnabled(
            bool(
                authorized and data and (
                    access.get("can_continue_receipt")
                    or access.get("can_open_receipt")
                    # A COMPLETE row without a resolvable receipt remains
                    # actionable solely to present the inconsistency notice.
                    or (complete and access.get("reason_code") != "HISTORICAL_ROLE_DENIED")
                )
            )
        )

    def selected_for_billing(self):
        return self._selected_for_billing

    def selected_receipt_for_billing(self):
        return self._selected_receipt_id

    def _authorize_action(self):
        if app.can_access_billing_admission_history(self.current_user):
            return True
        QMessageBox.warning(
            self,
            "Acceso restringido",
            "Tu rol no puede utilizar el Historial de Admisión para Facturación.",
        )
        return False

    def _activate_selected_row(self):
        data = self._selected_row_data()
        if not data:
            return
        complete = str(data.get("estado_facturacion") or "") == app.BILLING_INVOICED
        if complete or data.get("receipt_id"):
            self._open_selected_receipt()
        else:
            self._use_selected_for_billing()

    def _use_selected_for_billing(self):
        if not self._authorize_action():
            return
        data = self._selected_row_data()
        if not data or not self.use_button.isEnabled():
            return
        if self._eligibility_worker is not None:
            return
        self.use_button.setEnabled(False)
        self.loading_label.setText("Validando atención…")
        parent = self.parentWidget()
        session_id = str(getattr(self, "session_id", "") or getattr(parent, "session_id", "") or "")
        worker = AdmissionHistoryEligibilityWorker(
            data,
            self.current_user,
            session_id,
            self,
            projection_repair=_admission_projection_repair_callback(self),
        )
        self._eligibility_worker = worker
        worker.resolved.connect(self._eligibility_resolved)
        worker.failed.connect(self._eligibility_failed)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _eligibility_resolved(self, result, elapsed_ms):
        self._eligibility_worker = None
        self.loading_label.setText("")
        data = dict(result or {})
        app.write_runtime_log(
            "Historial Admision elegibilidad central "
            f"ms={float(elapsed_ms):.1f} reason={data.get('reason_code') or 'UNKNOWN'}"
        )
        if not data.get("eligible"):
            QMessageBox.information(
                self,
                "Atención no disponible",
                str(data.get("reason") or "No fue posible validar la atención."),
            )
            self._update_action_state()
            return
        projection = data.get("_projection")
        if not projection:
            self._eligibility_failed("Proyección central ausente", elapsed_ms)
            return
        self._selected_for_billing = app._attention_from_projection(projection)
        self.accept()

    def _eligibility_failed(self, _message, elapsed_ms):
        self._eligibility_worker = None
        self.loading_label.setText("")
        app.write_runtime_log(
            "Historial Admision elegibilidad central "
            f"ms={float(elapsed_ms):.1f} error=lookup_failed"
        )
        QMessageBox.warning(
            self,
            "Validar atención",
            "No fue posible consultar el estado central. Intenta nuevamente.",
        )
        self._update_action_state()

    def _main_window(self):
        current = self.parentWidget()
        while current is not None:
            if hasattr(current, "full_admission_page"):
                return current
            current = current.parentWidget()
        return None

    def _open_selected_sheet(self):
        if not self._authorize_action():
            return
        data = self._selected_row_data()
        if not data or not data.get("has_detail_sheet"):
            return
        main = self._main_window()
        resolver = getattr(main, "admission_document_resolver", None) if main else None
        if resolver is None:
            QMessageBox.warning(
                self, "Abrir hoja", "El resolver documental central no está disponible."
            )
            return
        if self._document_worker is not None:
            return
        self.open_sheet_button.setEnabled(False)
        self.loading_label.setText("Preparando hoja…")
        identity = {
            "global_attention_id": str(data.get("global_attention_id") or ""),
            "attention_id": int(data.get("attention_id") or 0),
            "source_instance_id": str(data.get("source_instance_id") or "LEGACY"),
        }
        worker = app.AdmissionDocumentOpenWorker(resolver, identity, self)
        self._document_worker = worker
        worker.completed.connect(self._document_ready)
        worker.failed.connect(self._document_failed)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _document_ready(self, path, elapsed_ms):
        self._document_worker = None
        self.loading_label.setText("")
        self._update_action_state()
        app.write_runtime_log(
            f"Documento Admision central ms={float(elapsed_ms):.1f} result=ready"
        )
        try:
            os.startfile(str(path))
        except Exception:
            QMessageBox.warning(self, "Abrir hoja", "La hoja se generó, pero no pudo abrirse.")

    def _document_failed(self, message, elapsed_ms):
        self._document_worker = None
        self.loading_label.setText("")
        self._update_action_state()
        app.write_runtime_log(
            f"Documento Admision central ms={float(elapsed_ms):.1f} result=failed"
        )
        QMessageBox.warning(self, "Abrir hoja", str(message))

    def _confirm_open_complete_receipt(self):
        box = QMessageBox(self)
        box.setWindowTitle("Atención ya facturada")
        box.setIcon(QMessageBox.Information)
        box.setText("Esta atención ya cuenta con una facturación completa.")
        box.setInformativeText(
            "Puede abrir la facturación existente para consultarla. "
            "La edición seguirá sujeta al estado del recibo y a sus permisos."
        )
        open_button = box.addButton("Abrir facturación", QMessageBox.AcceptRole)
        cancel_button = box.addButton("Cancelar", QMessageBox.RejectRole)
        cancel_button.setDefault(True)
        box.exec()
        return box.clickedButton() is open_button

    def _open_selected_receipt(self):
        if not self._authorize_action():
            return
        data = self._selected_row_data()
        receipt_id = int(data.get("receipt_id") or 0) if data else 0
        complete = bool(
            data
            and str(data.get("estado_facturacion") or "") == app.BILLING_INVOICED
        )
        if receipt_id <= 0:
            if complete:
                attention_id = int(data.get("attention_id") or 0) if data else 0
                app.write_runtime_log(
                    "Historial Admision inconsistencia "
                    f"attention_id={attention_id} estado=COMPLETO receipt_id=ausente"
                )
                QMessageBox.information(
                    self,
                    "Facturación no localizada",
                    "La atención figura como facturada, pero no fue posible localizar "
                    "de forma inequívoca el recibo vinculado.",
                )
            return
        if complete and not self._confirm_open_complete_receipt():
            return
        self._selected_receipt_id = receipt_id
        self.accept()

    def _show_context_menu(self, position):
        row = self.table.rowAt(position.y())
        if row < 0:
            return
        self.table.selectRow(row)
        menu = QMenu(self)
        data = self._selected_row_data() or {}
        complete = str(data.get("estado_facturacion") or "") == app.BILLING_INVOICED
        receipt_id = int(data.get("receipt_id") or 0)
        open_label = (
            "Abrir facturación"
            if complete
            else "Continuar facturación"
            if receipt_id > 0
            else "Abrir recibo"
        )
        actions = (
            ("Usar en Facturación", self._use_selected_for_billing, self.use_button),
            ("Abrir hoja", self._open_selected_sheet, self.open_sheet_button),
            (open_label, self._open_selected_receipt, self.open_receipt_button),
            ("Actualizar", self.search, self.refresh_button),
        )
        for label, callback, button in actions:
            action = menu.addAction(button.icon(), label)
            action.setEnabled(button.isEnabled())
            action.triggered.connect(callback)
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _load_failed(self, payload):
        payload = dict(payload or {})
        if int(payload.get("generation") or -1) != self._generation:
            return
        self._has_more = False
        self.hint.setText(
            "No se pudo cargar el Historial de Admisión. Puedes reintentar."
        )
        app.write_runtime_log(
            "Historial central de Admisión: " + str(payload.get("message") or "")
        )

    def _worker_finished(self, worker, generation):
        self._workers.discard(worker)
        self._loading_generations.discard(int(generation))
        if int(generation) == self._generation:
            self.search_button.setEnabled(True)
            self.loading_label.clear()

    def _maybe_load_more(self, _value=None):
        if not self._has_more or self._generation in self._loading_generations:
            return
        bar = self.table.verticalScrollBar()
        threshold = max(4, bar.pageStep() // 4)
        if bar.maximum() == 0 or bar.value() >= bar.maximum() - threshold:
            self._start_load()

    def clear_filters(self):
        self.search_edit.clear()
        self.range_check.setChecked(False)
        self.turn_combo.setCurrentIndex(0)
        self.ars_edit.clear()
        self.sheet_combo.setCurrentIndex(0)
        self.receipt_combo.setCurrentIndex(0)
        self.status_combo.setCurrentIndex(0)
        self.coverage_combo.setCurrentIndex(0)
        self.search()

    def closeEvent(self, event):
        if getattr(self, "_cancellation_worker", None) is not None:
            event.ignore()
            return
        self._closing = True
        for worker in tuple(self._workers):
            if worker.isRunning():
                worker.requestInterruption()
                worker.wait(1500)
        super().closeEvent(event)
