"""Listados de ARS: the monthly ARS billing page, its dialogs and worker.

Moved out of CALCULOS_QT.py unchanged in behaviour. The page still uses the
billing data layer, permissions and widgets that live in CALCULOS_QT and
reaches them as ``app.<name>``: CALCULOS_QT binds its own module object with
``bind_application`` before it imports these names. The page cannot simply
``import CALCULOS_QT``: the executable runs that file as ``__main__``, so the
import would load a second copy with its own connection pool and state. Going
through the module object also keeps tests that patch ``CALCULOS_QT.<name>``
effective here.
"""

import logging
import os
from datetime import datetime
from time import perf_counter
from types import ModuleType

from PySide6.QtCore import QDate, QItemSelectionModel, QSize, Qt, QThread, QTimer, Signal, Slot  # type: ignore
from PySide6.QtGui import QColor  # type: ignore
from PySide6.QtWidgets import (  # type: ignore
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from admin_workspace_design import admin_table, fit_admin_dialog, selected_table_row
from billing_batch_reports import create_sent_batches_reports
from display_layout import PROFILE_COMPACT, PROFILE_STANDARD, PROFILE_VERY_COMPACT
from monthly_receipt_editor import MonthlyReceiptEditorDialog
from private_insurance_exporter import (
    create_private_ars_workbook,
    safe_export_filename,
    validate_export_payload,
)

# The running CALCULOS_QT module; set by bind_application before any use.
app: ModuleType | None = None


def _specialty_with_area(data: dict) -> str:
    """Specialty as shown, saying which receipts come from the Pediatrics area."""
    specialty = str(data.get("specialty_snapshot") or "")
    if data.get("receipt_area") != "PEDIATRIA":
        return specialty
    return f"{specialty} · Área Pediatría" if specialty else "Área Pediatría"


def bind_application(module: ModuleType) -> None:
    """Give this module the CALCULOS_QT module whose helpers it calls."""
    global app
    app = module


class LegacyMonthlyBillingListsPage(QWidget):
    def __init__(self, current_user: dict, parent=None):
        super().__init__(parent)
        self.current_user = current_user
        self.current_batch_id = None
        self.setObjectName("MonthlyBillingListsPage")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)

        title = QLabel("Listados mensuales de ARS")
        title.setObjectName("ModulePageTitle")
        layout.addWidget(title)
        intro = QLabel(
            "Cada listado es una fotografía mensual por ARS. La fecha de "
            "facturación corresponde al momento en que Auditoría confirmó el recibo."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(
            "Buscar paciente, NSS, recibo, ARS o comprobante..."
        )
        self.refresh_button = QPushButton("Actualizar")
        app.set_button_role(self.refresh_button, "neutral")
        search_row.addWidget(QLabel("Buscar:"))
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(self.refresh_button)
        layout.addLayout(search_row)

        self.batches = QTableWidget(0, 9)
        self.batches.setHorizontalHeaderLabels(
            [
                "ID", "Período", "ARS", "Versión", "Corte", "Recibos",
                "Comprobantes", "Total", "Estado",
            ]
        )
        self.batches.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.batches.setSelectionMode(QAbstractItemView.SingleSelection)
        self.batches.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.batches.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.batches.setMaximumHeight(230)
        layout.addWidget(self.batches)

        self.batch_summary = QLabel("Selecciona un listado.")
        self.batch_summary.setWordWrap(True)
        self.batch_summary.setObjectName("AuditSummary")
        layout.addWidget(self.batch_summary)

        tables = QSplitter(Qt.Horizontal)
        included_box = QGroupBox("Recibos incluidos")
        included_layout = QVBoxLayout(included_box)
        self.included = self._receipt_table()
        included_layout.addWidget(self.included)
        available_box = QGroupBox("Facturados disponibles para agregar")
        available_layout = QVBoxLayout(available_box)
        self.available = self._receipt_table()
        available_layout.addWidget(self.available)
        tables.addWidget(included_box)
        tables.addWidget(available_box)
        tables.setStretchFactor(0, 1)
        tables.setStretchFactor(1, 1)
        layout.addWidget(tables, 1)

        actions = QHBoxLayout()
        self.create_button = QPushButton("Generar listado mensual")
        self.remove_button = QPushButton("Retirar del listado")
        self.comprobante_button = QPushButton("Editar comprobante / NCF")
        self.add_button = QPushButton("Agregar al listado")
        app.set_button_role(self.create_button, "report")
        app.set_button_role(self.remove_button, "danger")
        app.set_button_role(self.comprobante_button, "info")
        app.set_button_role(self.add_button, "success")
        actions.addWidget(self.create_button)
        actions.addWidget(self.remove_button)
        actions.addWidget(self.comprobante_button)
        actions.addStretch(1)
        actions.addWidget(self.add_button)
        layout.addLayout(actions)

        self.batches.itemSelectionChanged.connect(self.load_selected_batch)
        self.create_button.clicked.connect(self.create_batch)
        self.add_button.clicked.connect(self.add_selected_receipt)
        self.remove_button.clicked.connect(self.remove_selected_receipt)
        self.comprobante_button.clicked.connect(
            self.edit_selected_comprobante
        )
        self.search_edit.textChanged.connect(self.apply_search_filter)
        self.refresh_button.clicked.connect(
            lambda: self.load_batches(self.current_batch_id)
        )
        self.load_batches()

    @staticmethod
    def _receipt_table():
        table = QTableWidget(0, 8)
        table.setHorizontalHeaderLabels(
            [
                "ID", "Recibo", "Paciente", "NSS", "Comprobante / NCF",
                "Fecha facturación", "ARS", "Total",
            ]
        )
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.setColumnWidth(0, 55)
        table.setColumnWidth(1, 70)
        table.setColumnWidth(3, 120)
        table.setColumnWidth(4, 145)
        table.setColumnWidth(5, 150)
        table.setColumnWidth(6, 145)
        table.setColumnWidth(7, 100)
        return table

    def load_batches(self, select_id=None):
        rows = app.list_monthly_billing_batches()
        self.batches.setRowCount(0)
        selected_row = -1
        for data in rows:
            row = self.batches.rowCount()
            self.batches.insertRow(row)
            values = [
                data["id"],
                f"{app.CreateMonthlyBatchDialog.MONTHS[int(data['period_month']) - 1]} "
                f"{data['period_year']}",
                data["ars"],
                data["version"],
                data["cutoff_at"],
                data["receipts"],
                data.get("comprobantes", 0),
                f"RD$ {float(data['total'] or 0):,.2f}",
                app.batch_status_label(data["status"]),
            ]
            for column, value in enumerate(values):
                self.batches.setItem(row, column, QTableWidgetItem(str(value)))
            if select_id and int(data["id"]) == int(select_id):
                selected_row = row
        if self.batches.rowCount():
            self.batches.selectRow(selected_row if selected_row >= 0 else 0)
        else:
            self.load_selected_batch()
        self.apply_search_filter()

    def _fill_receipts(self, table, rows):
        table.setRowCount(0)
        for data in rows:
            row = table.rowCount()
            table.insertRow(row)
            receipt_id = data.get("recibo_id")
            values = [
                receipt_id,
                data.get("numero", ""),
                data.get("nombre") or data.get("patient_snapshot") or "",
                data.get("nss_snapshot") or "SIN NSS",
                data.get("comprobante_snapshot") or "PENDIENTE",
                data.get("billing_date_snapshot") or "",
                data.get("ars_snapshot") or "",
                f"RD$ {float(data.get('total_snapshot') or 0):,.2f}",
            ]
            for column, value in enumerate(values):
                table.setItem(row, column, QTableWidgetItem(str(value)))
        self.apply_search_filter()

    def apply_search_filter(self, _text=None):
        text = self.search_edit.text() if hasattr(self, "search_edit") else ""
        for table in (
            getattr(self, "included", None),
            getattr(self, "available", None),
        ):
            if table is not None:
                app.filter_table_widget(table, text)

    def load_selected_batch(self):
        row = self.batches.currentRow()
        if row < 0:
            self.current_batch_id = None
            self.included.setRowCount(0)
            self.available.setRowCount(0)
            self.batch_summary.setText("No hay listados mensuales generados.")
            self.add_button.setEnabled(False)
            self.remove_button.setEnabled(False)
            self.comprobante_button.setEnabled(False)
            return
        self.current_batch_id = int(self.batches.item(row, 0).text())
        batch = app.get_monthly_billing_batch(self.current_batch_id)
        included = app.list_monthly_batch_receipts(self.current_batch_id)
        available = app.list_available_receipts_for_batch(self.current_batch_id)
        self._fill_receipts(self.included, included)
        self._fill_receipts(self.available, available)
        total = sum(float(item.get("total_snapshot") or 0) for item in included)
        comprobantes = sum(
            1
            for item in included
            if str(item.get("comprobante_snapshot") or "").strip()
        )
        self.batch_summary.setText(
            f"{batch['ars']} · {app.CreateMonthlyBatchDialog.MONTHS[int(batch['period_month']) - 1]} "
            f"{batch['period_year']} · Corte: {batch['cutoff_at']} · "
            f"{len(included)} recibos · {comprobantes} con comprobante · "
            f"{len(included) - comprobantes} pendientes · RD$ {total:,.2f}"
        )
        editable = app.batch_is_editable(batch)
        self.add_button.setEnabled(editable and bool(available))
        self.remove_button.setEnabled(editable and bool(included))
        self.comprobante_button.setEnabled(editable and bool(included))

    def create_batch(self):
        dialog = app.CreateMonthlyBatchDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            batch_id = app.create_monthly_billing_batch(
                user=self.current_user, **dialog.values()
            )
            self.load_batches(batch_id)
            app.FloatingToast("Listado mensual generado con el corte actual", self).show()
        except Exception as exc:
            QMessageBox.critical(self, "Generar listado", str(exc))

    def add_selected_receipt(self):
        row = self.available.currentRow()
        if row < 0 or not self.current_batch_id:
            return
        try:
            app.add_receipt_to_monthly_batch(
                self.current_batch_id,
                int(self.available.item(row, 0).text()),
                self.current_user,
            )
            self.load_batches(self.current_batch_id)
        except Exception as exc:
            QMessageBox.critical(self, "Agregar recibo", str(exc))

    def remove_selected_receipt(self):
        row = self.included.currentRow()
        if row < 0 or not self.current_batch_id:
            return
        reason, accepted = QInputDialog.getText(
            self,
            "Retirar recibo",
            "Motivo del retiro (quedará en el historial):",
        )
        if not accepted:
            return
        try:
            app.remove_receipt_from_monthly_batch(
                self.current_batch_id,
                int(self.included.item(row, 0).text()),
                self.current_user,
                reason,
            )
            self.load_batches(self.current_batch_id)
        except Exception as exc:
            QMessageBox.critical(self, "Retirar recibo", str(exc))

    def edit_selected_comprobante(self):
        row = self.included.currentRow()
        if row < 0 or not self.current_batch_id:
            app.FloatingToast(
                "Selecciona un recibo incluido",
                self,
                is_error=True,
            ).show()
            return
        receipt_id = int(self.included.item(row, 0).text())
        current = self.included.item(row, 4).text()
        if current == "PENDIENTE":
            current = ""
        value, accepted = QInputDialog.getText(
            self,
            "Comprobante / NCF",
            "Número de comprobante o NCF:",
            text=current,
        )
        if not accepted:
            return
        try:
            app.update_monthly_batch_receipt_comprobante(
                self.current_batch_id,
                receipt_id,
                value,
                self.current_user,
            )
            self.load_batches(self.current_batch_id)
            app.FloatingToast("Comprobante actualizado", self).show()
        except Exception as exc:
            QMessageBox.critical(self, "Comprobante / NCF", str(exc))


def monthly_batch_candidate_key(candidate: dict) -> str:
    """Return the stable identity used by ARS candidate selection."""
    key = str(candidate.get("candidate_key") or "").strip()
    if key:
        return key
    receipt_id = candidate.get("recibo_id")
    if receipt_id is not None:
        return f"R:{int(receipt_id)}"
    source_id = str(
        candidate.get("admission_source_instance_id")
        or candidate.get("source_instance_id")
        or "LEGACY"
    ).strip()
    attention_id = candidate.get("admission_attention_id") or candidate.get("attention_id")
    if attention_id is not None:
        return f"A:{source_id}:{int(attention_id)}"
    return ""


def filter_monthly_batch_candidates(
    candidates,
    search_mode: str = "ALL",
    term: str = "",
) -> tuple[list[dict], str | None]:
    """Filter already loaded ARS candidates without changing eligibility."""
    from monthly_candidate_search import filter_candidates

    return filter_candidates(candidates, search_mode, term)


def run_billing_status_dialog(parent, receipt, target, actor):
    try:
        dialog = app.BillingStatusDialog(receipt, target, actor=actor, parent=parent)
    except Exception as exc:
        QMessageBox.critical(parent, "Prevalidación de auditoría", str(exc))
        return False
    if dialog.exec() != QDialog.Accepted:
        return False
    try:
        app.change_receipt_billing_status(
            int(receipt["id"]), target, actor, **dialog.values()
        )
    except Exception as exc:
        QMessageBox.critical(parent, "Estado de facturación", str(exc))
        return False
    return True


class BatchBillingStatusDialog(QDialog):
    """Review several receipts and confirm the ready ones as invoiced at once."""

    def __init__(self, receipts, actor=None, parent=None):
        super().__init__(parent)
        self.actor = dict(actor or {})
        self.setWindowTitle("Confirmar como facturado")
        self.setMinimumWidth(820)
        self.rows = []
        for receipt in receipts:
            try:
                preflight = app.get_receipt_audit_preflight(int(receipt["id"]), self.actor)
            except Exception as exc:
                preflight = {"ready": False, "blockers": [str(exc)], "warnings": []}
            self.rows.append((receipt, preflight))
        ready = self.ready_receipts()
        root = QVBoxLayout(self)
        title = QLabel("CONFIRMAR COMO FACTURADO")
        title.setStyleSheet(
            "font-size: 16pt; font-weight: 900; "
            f"color: {app.visual_theme_tokens(app.widget_is_dark(parent))['accent']};"
        )
        root.addWidget(title)
        total = sum(float(receipt.get("total") or 0) for receipt in ready)
        summary = QLabel(
            f"{len(ready)} de {len(self.rows)} recibo(s) listos para confirmar · "
            f"RD$ {total:,.2f}. Los que requieren corrección no se confirmarán."
        )
        summary.setWordWrap(True)
        summary.setObjectName("AuditSummary")
        root.addWidget(summary)
        self.table = QTableWidget(len(self.rows), 5)
        self.table.setHorizontalHeaderLabels(
            ["Recibo", "Paciente", "Total", "Diagnóstico", "Prevalidación"]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        for row, (receipt, preflight) in enumerate(self.rows):
            state = (
                "LISTO"
                if self._is_ready(preflight)
                else "REQUIERE CORRECCIÓN: " + "; ".join(preflight.get("blockers") or [])
            )
            for column, value in enumerate((
                receipt.get("numero", ""),
                receipt.get("nombre", ""),
                f"RD$ {float(receipt.get('total') or 0):,.2f}",
                receipt.get("dx") or "Pendiente",
                state,
            )):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.table.setItem(row, column, item)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 220)
        self.table.setColumnWidth(3, 170)
        root.addWidget(self.table, 1)
        checklist_group = QGroupBox(
            "Lista de verificación de auditoría (se aplica a cada recibo listo)"
        )
        checklist_layout = QVBoxLayout(checklist_group)
        self.checkboxes = {}
        for key, label in app.AUDIT_CHECKLIST_ITEMS.items():
            checkbox = QCheckBox(label)
            checkbox.setEnabled(bool(ready))
            self.checkboxes[key] = checkbox
            checklist_layout.addWidget(checkbox)
        evidence = QLabel(
            "Cada recibo guardará esta lista, su prevalidación, su riesgo, el usuario "
            "y la hora como evidencia de auditoría."
        )
        evidence.setWordWrap(True)
        checklist_layout.addWidget(evidence)
        root.addWidget(checklist_group)
        form = QFormLayout()
        self.reference = QLineEdit()
        self.reference.setPlaceholderText(
            "Número de factura, lote o referencia externa (opcional)"
        )
        self.observation = QTextEdit()
        self.observation.setPlaceholderText("Observación de auditoría (opcional)")
        self.observation.setMaximumHeight(80)
        self.unlinked_reason = QLineEdit()
        self.unlinked_reason.setPlaceholderText(
            "Motivo obligatorio para los recibos sin atención vinculada"
        )
        form.addRow("Referencia:", self.reference)
        if self._needs_unlinked_reason():
            form.addRow("Motivo sin vínculo:", self.unlinked_reason)
        form.addRow("Observación:", self.observation)
        root.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
        ok = buttons.button(QDialogButtonBox.Ok)
        ok.setText(f"Confirmar {len(ready)} como facturado(s)")
        ok.setEnabled(bool(ready))
        app.set_button_role(ok, "success")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    @staticmethod
    def _is_ready(preflight):
        return bool(preflight.get("ready")) and not preflight.get("blockers")

    def ready_receipts(self):
        return [receipt for receipt, preflight in self.rows if self._is_ready(preflight)]

    def _needs_unlinked_reason(self):
        return any(
            self._is_ready(preflight) and not preflight.get("admission_attention_id")
            for _receipt, preflight in self.rows
        )

    def _accept(self):
        if not self.ready_receipts():
            return
        if self._needs_unlinked_reason() and len(self.unlinked_reason.text().strip()) < 8:
            QMessageBox.warning(
                self,
                "Motivo requerido",
                "Indica un motivo claro para confirmar recibos sin atención vinculada.",
            )
            self.unlinked_reason.setFocus()
            return
        if not all(checkbox.isChecked() for checkbox in self.checkboxes.values()):
            QMessageBox.warning(
                self,
                "Lista incompleta",
                "Debes confirmar todos los puntos de la lista de verificación.",
            )
            return
        self.accept()

    def values_for(self, receipt):
        preflight = next(
            found for item, found in self.rows if item is receipt
        )
        return {
            "reason": (
                self.unlinked_reason.text().strip()
                if not preflight.get("admission_attention_id")
                else ""
            ),
            "reason_code": "",
            "observation": self.observation.toPlainText().strip(),
            "reference": self.reference.text().strip(),
            "checklist": {
                key: checkbox.isChecked() for key, checkbox in self.checkboxes.items()
            },
        }


def confirm_receipts_as_invoiced(parent, receipt_ids, actor) -> list[int]:
    """Review and confirm several receipts in one step; return the confirmed IDs."""
    receipt_ids = list(dict.fromkeys(int(value) for value in receipt_ids))
    if not receipt_ids or not app.user_has_permission(actor, app.PERMISSION_VALIDATE_RECEIPT):
        return []
    try:
        receipts = [app.get_recibo_data(receipt_id) for receipt_id in receipt_ids]
    except Exception as exc:
        QMessageBox.critical(parent, "Consultar recibo", str(exc))
        return []
    receipts = [receipt for receipt in receipts if receipt]
    if len(receipts) == 1:
        confirmed = run_billing_status_dialog(
            parent, receipts[0], app.BILLING_INVOICED, actor
        )
        return [int(receipts[0]["id"])] if confirmed else []
    dialog = BatchBillingStatusDialog(receipts, actor=actor, parent=parent)
    if dialog.exec() != QDialog.Accepted:
        return []
    confirmed, failures = [], []
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        for receipt in dialog.ready_receipts():
            try:
                app.change_receipt_billing_status(
                    int(receipt["id"]), app.BILLING_INVOICED, actor,
                    **dialog.values_for(receipt),
                )
                confirmed.append(int(receipt["id"]))
            except Exception as exc:
                failures.append(f"Recibo {receipt.get('numero', '')}: {exc}")
    finally:
        QApplication.restoreOverrideCursor()
    if failures:
        QMessageBox.warning(
            parent,
            "Confirmar como facturado",
            f"Se confirmaron {len(confirmed)} recibo(s). No se pudieron confirmar:\n"
            + "\n".join(failures),
        )
    return confirmed


def invoice_pending(receipt) -> bool:
    """A receipt that can still be confirmed as invoiced."""
    status = receipt.get("estado_facturacion") or app.BILLING_UNCLASSIFIED
    return status in (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED)


class MonthlyBatchCandidateSelectionDialog(QDialog):
    """Local candidate finder with selection persisted by candidate_key."""

    SEARCH_MODES = (
        ("Todos", "ALL", "Nombre, recibo, NSS o cédula"),
        ("Nombre", "NAME", "Nombre del paciente"),
        ("NSS", "NSS", "Número de NSS"),
        ("Cédula", "CEDULA", "Número de cédula"),
        ("Recibo", "RECEIPT", "Número de recibo"),
    )

    def __init__(self, candidates, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Añadir pacientes de la ARS")
        fit_admin_dialog(self, (1260, 700))
        self.setSizeGripEnabled(True)
        self.billing_actor = getattr(parent, "current_user", None) or {}
        self._candidates = [
            dict(candidate) for candidate in candidates
            if monthly_batch_candidate_key(candidate)
        ]
        self._candidate_by_key = {
            monthly_batch_candidate_key(candidate): candidate
            for candidate in self._candidates
        }
        self.selected_candidate_keys: set[str] = set()
        self.confirmed_receipt_ids: set[int] = set()
        self._show_selected_only = False
        self._updating_checkboxes = False

        layout = QVBoxLayout(self)
        search_layout = QHBoxLayout()
        search_layout.addWidget(QLabel("Buscar por:"))
        self.search_mode = QComboBox()
        for label, value, _placeholder in self.SEARCH_MODES:
            self.search_mode.addItem(label, value)
        search_layout.addWidget(self.search_mode)
        self.search_input = QLineEdit()
        self.search_input.setClearButtonEnabled(True)
        search_layout.addWidget(self.search_input, 1)
        self.search_button = QPushButton("Buscar")
        self.clear_search_button = QPushButton("Limpiar")
        search_layout.addWidget(self.search_button)
        search_layout.addWidget(self.clear_search_button)
        layout.addLayout(search_layout)

        summary_layout = QHBoxLayout()
        self.results_label = QLabel()
        summary_layout.addWidget(self.results_label, 1)
        self.show_selected_button = QPushButton("Ver seleccionados (0)")
        self.clear_selection_button = QPushButton("Limpiar selección")
        summary_layout.addWidget(self.show_selected_button)
        summary_layout.addWidget(self.clear_selection_button)
        layout.addLayout(summary_layout)

        self.table = QTableWidget(0, 12)
        self.table.setHorizontalHeaderLabels([
            "ID", "Seleccionar", "Recibo", "Paciente", "ARS", "Fecha",
            "NSS", "Cédula", "Autorización", "Especialidad", "Monto", "Facturación",
        ])
        self.table.setColumnHidden(0, True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        admin_table(
            self.table,
            {
                1: 85,
                2: 84,
                3: 215,
                4: 115,
                5: 99,
                6: 106,
                7: 106,
                8: 108,
                9: 122,
                10: 103,
                11: 155,
            },
        )
        header = self.table.horizontalHeader()
        header.moveSection(header.visualIndex(11), header.visualIndex(3) + 1)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
        self.add_selected_button = buttons.button(QDialogButtonBox.Ok)
        buttons.button(QDialogButtonBox.Cancel).setText("Cerrar")
        self.invoice_button = QPushButton("Revisar y confirmar como facturado")
        self.invoice_button.setAutoDefault(False)
        app.set_button_role(self.invoice_button, "success", is_dark=app.widget_is_dark(parent))
        self.invoice_button.clicked.connect(self._invoice_current)
        buttons.addButton(self.invoice_button, QDialogButtonBox.ActionRole)
        buttons.accepted.connect(self._accept_selected)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._populate_table()
        self.search_mode.currentIndexChanged.connect(self._search_mode_changed)
        self.search_button.clicked.connect(self._apply_filter)
        self.search_input.returnPressed.connect(self._apply_filter)
        self.clear_search_button.clicked.connect(self._clear_search)
        self.show_selected_button.clicked.connect(self._toggle_selected_view)
        self.clear_selection_button.clicked.connect(self._clear_selection)
        self.table.itemChanged.connect(self._checkbox_changed)
        self.table.itemSelectionChanged.connect(self._update_invoice_action)
        self._update_invoice_action()
        self._search_mode_changed()
        self._apply_filter()

    def selected_keys_in_source_order(self) -> list[str]:
        return [
            monthly_batch_candidate_key(candidate)
            for candidate in self._candidates
            if monthly_batch_candidate_key(candidate) in self.selected_candidate_keys
        ]

    def _populate_table(self):
        self._updating_checkboxes = True
        try:
            for data in self._candidates:
                candidate_key = monthly_batch_candidate_key(data)
                row = self.table.rowCount()
                self.table.insertRow(row)
                values = [
                    candidate_key,
                    "",
                    data.get("numero", ""),
                    data.get("nombre", ""),
                    data.get("ars_snapshot", ""),
                    data.get("service_date_snapshot", ""),
                    data.get("nss_snapshot", ""),
                    data.get("cedula_snapshot", ""),
                    data.get("authorization_snapshot", ""),
                    _specialty_with_area(data),
                    f"RD$ {float(data.get('total_snapshot') or data.get('total') or 0):,.2f}",
                    app.billing_status_label(data.get("estado_facturacion"))
                    if candidate_key.startswith("R:")
                    else "Sin recibo",
                ]
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value) if value not in (None, "") else "")
                    if column == 1:
                        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                        item.setCheckState(Qt.Unchecked)
                    self.table.setItem(row, column, item)
        finally:
            self._updating_checkboxes = False

    def _search_mode_changed(self, _index=None):
        for _label, value, placeholder in self.SEARCH_MODES:
            if value == self.search_mode.currentData():
                self.search_input.setPlaceholderText(placeholder)
                break
        self._apply_filter()

    def _matching_keys(self) -> tuple[set[str], str | None]:
        matches, message = filter_monthly_batch_candidates(
            self._candidates,
            str(self.search_mode.currentData() or "ALL"),
            self.search_input.text(),
        )
        return {monthly_batch_candidate_key(candidate) for candidate in matches}, message

    def _apply_filter(self, _checked=False):
        matching_keys, message = self._matching_keys()
        if self._show_selected_only:
            matching_keys &= self.selected_candidate_keys
        for row in range(self.table.rowCount()):
            key_item = self.table.item(row, 0)
            self.table.setRowHidden(row, not key_item or key_item.text() not in matching_keys)
        self._update_summary(len(matching_keys), message)
        self._update_invoice_action()

    def _invoice_targets(self) -> list[str]:
        """Checked receipts still to invoice; without checks, the current row."""
        keys = self.selected_keys_in_source_order()
        if not keys:
            row = selected_table_row(self.table)
            keys = [self.table.item(row, 0).text()] if row is not None else []
        return [
            key for key in keys
            if key.startswith("R:") and invoice_pending(self._candidate_by_key[key])
        ]

    def _selected_invoice_candidate(self):
        targets = self._invoice_targets()
        return targets or None

    def _update_invoice_action(self):
        allowed = app.user_has_permission(self.billing_actor, app.PERMISSION_VALIDATE_RECEIPT)
        targets = self._invoice_targets() if allowed else []
        self.invoice_button.setVisible(allowed)
        self.invoice_button.setText(f"Confirmar como facturado ({len(targets)})")
        self.invoice_button.setEnabled(bool(targets))

    def _invoice_current(self):
        keys = self._invoice_targets()
        if not keys:
            return
        confirmed = confirm_receipts_as_invoiced(
            self, [int(key[2:]) for key in keys], self.billing_actor
        )
        if not confirmed:
            return
        label = app.billing_status_label(app.BILLING_INVOICED)
        for row in range(self.table.rowCount()):
            key = self.table.item(row, 0).text()
            if key.startswith("R:") and int(key[2:]) in confirmed:
                self._candidate_by_key[key]["estado_facturacion"] = app.BILLING_INVOICED
                self.table.item(row, 11).setText(label)
        self.confirmed_receipt_ids.update(confirmed)
        self._update_invoice_action()
        app.FloatingToast(f"{len(confirmed)} recibo(s) confirmados como facturados", self).show()

    def _update_summary(self, visible_count: int, message: str | None = None):
        selected_count = len(self.selected_candidate_keys)
        selected_total = sum(
            float(self._candidate_by_key[key].get("total_snapshot")
                  or self._candidate_by_key[key].get("total") or 0)
            for key in self.selected_candidate_keys
            if key in self._candidate_by_key
        )
        detail = f"Resultados: {visible_count} · Seleccionados: {selected_count}"
        if selected_count:
            detail += f" · RD$ {selected_total:,.2f}"
        if message:
            detail += f" · {message}"
        self.results_label.setText(detail)
        self.show_selected_button.setText(
            "Ver todos" if self._show_selected_only
            else f"Ver seleccionados ({selected_count})"
        )
        self.clear_selection_button.setEnabled(bool(selected_count))
        self.add_selected_button.setText(f"Añadir seleccionados ({selected_count})")
        self.add_selected_button.setEnabled(bool(selected_count))

    def _checkbox_changed(self, item):
        if self._updating_checkboxes or item.column() != 1:
            return
        key_item = self.table.item(item.row(), 0)
        if key_item is None:
            return
        candidate_key = key_item.text()
        if item.checkState() == Qt.Checked:
            self.selected_candidate_keys.add(candidate_key)
        else:
            self.selected_candidate_keys.discard(candidate_key)
        self._apply_filter()
        self._update_invoice_action()

    def _clear_search(self, _checked=False):
        self.search_input.clear()
        self._show_selected_only = False
        self._apply_filter()

    def _toggle_selected_view(self, _checked=False):
        self._show_selected_only = not self._show_selected_only
        self._apply_filter()

    def _clear_selection(self, _checked=False):
        if not self.selected_candidate_keys:
            return
        if QMessageBox.question(
            self,
            "Limpiar selección",
            "Se desmarcarán todos los pacientes seleccionados. ¿Deseas continuar?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self._updating_checkboxes = True
        try:
            self.selected_candidate_keys.clear()
            for row in range(self.table.rowCount()):
                self.table.item(row, 1).setCheckState(Qt.Unchecked)
        finally:
            self._updating_checkboxes = False
        self._apply_filter()

    def _accept_selected(self, _checked=False):
        if not self.selected_candidate_keys:
            return
        self.accept()


class MonthlyBatchWorker(QThread):
    """Ejecuta cargas y mutaciones del expediente sin bloquear la interfaz."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, operation, parent=None):
        super().__init__(parent)
        self.operation = operation

    def run(self):
        try:
            self.succeeded.emit(self.operation())
        except Exception as exc:
            self.failed.emit(str(exc))


class MonthlyBillingListsPage(QWidget):
    """Estación de preparación y emisión de expedientes mensuales por ARS."""

    # Emitted from MonthlyBatchWorker; Qt queues it to the loading label.
    correction_progress = Signal(str)

    def __init__(self, current_user: dict, parent=None):
        super().__init__(parent)
        self.current_user = current_user
        self.current_batch_id = None
        self.current_batch = None
        self.current_receipts = []
        self.available_receipts = []
        self._configuration_loading = False
        self._monthly_workers = set()
        self._batch_load_token = 0
        self._batches_load_pending = False
        self._patients_loading = False
        self.setObjectName("MonthlyBillingListsPage")

        root = QVBoxLayout(self)
        self.monthly_root_layout = root
        root.setContentsMargins(18, 12, 18, 12)
        root.setSpacing(10)

        header_card = QWidget()
        header_card.setObjectName("ModernHeaderCard")
        header_layout = QHBoxLayout(header_card)
        header_layout.setContentsMargins(18, 11, 18, 11)
        header_layout.setSpacing(14)
        header_icon = QLabel()
        header_icon.setObjectName("ModernHeaderIcon")
        header_icon.setAlignment(Qt.AlignCenter)
        header_icon.setPixmap(
            self.style().standardIcon(QStyle.SP_FileDialogDetailedView).pixmap(27, 27)
        )
        title = QLabel("Preparación y emisión de listados ARS")
        title.setObjectName("ModernTitle")
        header_layout.addWidget(header_icon)
        header_layout.addWidget(title, 1)
        root.addWidget(header_card)

        self.section_tabs = QTabWidget()
        self.section_tabs.setObjectName("MonthlySectionTabs")
        self.section_tabs.setDocumentMode(True)
        self.section_tabs.setIconSize(QSize(24, 24))
        self.section_tabs.tabBar().setExpanding(True)
        self.section_tabs.tabBar().setUsesScrollButtons(False)
        self.section_tabs.setMinimumWidth(0)
        self.section_tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        root.addWidget(self.section_tabs, 1)
        prepare_page = QWidget()
        prepare_layout = QVBoxLayout(prepare_page)
        prepare_layout.setContentsMargins(0, 6, 0, 0)
        prepare_layout.setSpacing(10)
        intro = QLabel(
            "Selecciona un expediente mensual, revisa los pacientes, completa "
            "los datos fiscales y emite en un solo Excel la relación detallada "
            "y la factura global. Durante esta validación, los candidatos se "
            "obtienen de los recibos históricos guardados."
        )
        intro.setWordWrap(True)
        intro.setObjectName("ModernInfoBand")
        prepare_layout.addWidget(intro)

        main_splitter = QSplitter(Qt.Horizontal)
        self.monthly_main_splitter = main_splitter
        main_splitter.setObjectName("MonthlyMainSplitter")
        main_splitter.setChildrenCollapsible(False)
        main_splitter.setHandleWidth(8)
        main_splitter.setMinimumWidth(0)
        main_splitter.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        prepare_layout.addWidget(main_splitter, 1)

        navigator = QWidget()
        self.monthly_navigator = navigator
        navigator.setObjectName("ModernCard")
        navigator.setMinimumWidth(280)
        navigator.setMaximumWidth(360)
        nav = QVBoxLayout(navigator)
        nav.setContentsMargins(14, 12, 14, 12)
        nav.setSpacing(9)
        navigator_title = QLabel("Expedientes mensuales")
        navigator_title.setObjectName("ModernSectionTitle")
        nav.addWidget(navigator_title)
        self.batch_search = QLineEdit()
        self.batch_search.setObjectName("ModernSearch")
        self.batch_search.setPlaceholderText("Buscar mes o ARS...")
        nav.addWidget(self.batch_search)
        self.batches = QTableWidget(0, 5)
        self.batches.setObjectName("ModernDataTable")
        self.batches.setHorizontalHeaderLabels(
            ["ID", "Período", "ARS", "Pacientes", "Estado"]
        )
        self.batches.setColumnHidden(0, True)
        self.batches.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.batches.setSelectionMode(QAbstractItemView.SingleSelection)
        self.batches.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.batches.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeToContents
        )
        self.batches.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.batches.setColumnWidth(3, 75)
        self.batches.setColumnWidth(4, 90)
        nav.addWidget(self.batches, 1)
        self.navigator_summary = QLabel("No hay un expediente seleccionado.")
        self.navigator_summary.setWordWrap(True)
        self.navigator_summary.setObjectName("AuditSummary")
        nav.addWidget(self.navigator_summary)
        nav_actions = QGridLayout()
        self.create_button = QPushButton("Nuevo expediente")
        self.edit_batch_button = QPushButton("Editar expediente")
        self.delete_batch_button = QPushButton("Eliminar expediente")
        self.refresh_button = QPushButton("Actualizar")
        app.set_button_role(self.create_button, "info")
        app.set_button_role(self.edit_batch_button, "info")
        app.set_button_role(self.delete_batch_button, "danger")
        app.set_button_role(self.refresh_button, "neutral")
        self.edit_batch_button.setEnabled(False)
        self.delete_batch_button.setEnabled(False)
        nav_actions.addWidget(self.create_button, 0, 0)
        nav_actions.addWidget(self.edit_batch_button, 0, 1)
        nav_actions.addWidget(self.delete_batch_button, 1, 0)
        nav_actions.addWidget(self.refresh_button, 1, 1)
        nav.addLayout(nav_actions)
        main_splitter.addWidget(navigator)

        self.steps = QTabWidget()
        self.steps.setObjectName("MonthlyWorkflowSteps")
        self.steps.setDocumentMode(True)
        self.steps.setMinimumWidth(0)
        self.steps.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.steps.addTab(self._build_configuration_tab(), "1 · Datos del envío")
        self.steps.addTab(self._build_patients_tab(), "2 · Pacientes")
        self.steps.addTab(self._build_export_tab(), "3 · Emitir Excel")
        main_splitter.addWidget(self.steps)
        main_splitter.setStretchFactor(0, 0)
        main_splitter.setStretchFactor(1, 1)
        if parent is not None and hasattr(parent, "display_layout"):
            main_splitter.splitterMoved.connect(
                lambda _position, _index: parent.display_layout.save_splitter(
                    main_splitter,
                    "monthly_lists",
                )
            )
        self.section_tabs.addTab(
            prepare_page,
            self.style().standardIcon(QStyle.SP_FileDialogNewFolder),
            "Preparar listado",
        )
        self.section_tabs.addTab(
            self._build_saved_batches_tab(),
            self.style().standardIcon(QStyle.SP_FileDialogDetailedView),
            "Listados guardados",
        )

        self.batches.itemSelectionChanged.connect(self.load_selected_batch)
        self.batch_search.textChanged.connect(self.filter_batches)
        self.create_button.clicked.connect(self.create_batch)
        self.edit_batch_button.clicked.connect(self.edit_current_batch)
        self.delete_batch_button.clicked.connect(self.delete_current_batch)
        self.refresh_button.clicked.connect(
            lambda: self.load_batches_async(self.current_batch_id)
        )
        self._reset_configuration_form()
        from monthly_workspace_design import MonthlyWorkspace
        self.monthly_workspace = MonthlyWorkspace(self)
        self.load_batches_async()
        parent_window = self.parentWidget()
        while parent_window is not None and not hasattr(parent_window, "is_dark_mode"):
            parent_window = parent_window.parentWidget()
        if hasattr(parent_window, "theme_toggled"):
            parent_window.theme_toggled.connect(self.apply_monthly_theme)
        self.apply_monthly_theme(bool(getattr(parent_window, "is_dark_mode", False)))

    @Slot(bool)
    def apply_monthly_theme(self, is_dark):
        """Aplica la misma gramática visual sin tocar datos ni flujos de listados."""
        tokens = app.visual_theme_tokens(bool(is_dark))
        self.setStyleSheet(
            app.get_stylesheet(bool(is_dark))
            + app.modern_module_stylesheet(bool(is_dark))
            + f"""
            QTabWidget#MonthlySectionTabs::pane {{
                border: 1px solid {tokens["border"]}; border-radius: 10px;
                top: -1px; background: {tokens["input_bg"]};
            }}
            QTabWidget#MonthlySectionTabs QTabBar::tab {{
                min-height: 20px; padding: 6px 16px; margin: 0 4px 0 0;
                border: 1px solid {tokens["border"]}; border-radius: 8px 8px 0 0;
                background: {tokens["alt_bg"]}; color: {tokens["text"]}; font-weight: 800;
            }}
            QTabWidget#MonthlySectionTabs QTabBar::tab:selected {{
                background: {tokens["input_bg"]}; color: {tokens["title_color"]};
                border-bottom: 3px solid {tokens["title_color"]};
            }}
            QTabWidget#MonthlySectionTabs QTabBar::tab:!selected:hover {{
                background: {tokens["sel_bg"]}; color: {tokens["sel_text"]};
            }}
            QTableWidget#MonthlySavedTable {{ border-radius: 9px; }}
            QTabWidget#MonthlyWorkflowSteps::pane {{
                background: {tokens["input_bg"]}; border: 1px solid {tokens["border"]}; border-radius: 9px;
            }}
            QTabWidget#MonthlyWorkflowSteps QTabBar::tab {{
                padding: 8px 14px; min-width: 110px; font-weight: 800;
            }}
            QWidget#MonthlySavedFilters {{
                background: {tokens["input_bg"]}; border: 1px solid {tokens["border"]}; border-radius: 10px;
            }}
            QSplitter#MonthlyMainSplitter::handle {{
                background: {tokens["border_subtle"]}; margin: 0 3px;
            }}
            QWidget#ModernHeaderCard[compact="true"] {{ min-height: 0px; }}
            QLabel#ModernHeaderIcon[compact="true"] {{
                min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px;
                border-radius: 8px;
            }}
            QLabel#ModernTitle[compact="true"] {{ font-size: 14pt; }}
            QFrame#AvailableCandidatesBar {{
                background: {tokens["surface_subtle"]};
                border: 1px solid {tokens["border_subtle"]};
                border-left: 3px solid {tokens["accent"]}; border-radius: 8px;
            }}
            QFrame#AvailableCandidatesBar QLabel {{ background: transparent; border: none; }}
            QLabel#AvailableCandidatesTitle {{
                color: {tokens["text_primary"]}; font-weight: 800;
            }}
            QLabel#AvailableCandidatesCount {{ color: {tokens["text_secondary"]}; }}
            QLabel#MonthlyHint {{ color: {tokens["text_muted"]}; font-size: 8pt; }}
            QLabel#MonthlyLoadingLabel {{
                color: {tokens["accent"]}; font-weight: 700; padding: 6px;
            }}
            QLabel#MonthlyConfigurationStatus {{ font-weight: 700; padding: 6px; }}
            QLabel#MonthlyConfigurationStatus[tone="success"] {{
                color: {tokens["success_text"]};
            }}
            QLabel#MonthlyExportChecklist {{ border-radius: 7px; padding: 10px; }}
            QLabel#MonthlyExportChecklist[tone="danger"] {{
                background: {tokens["danger_bg"]}; color: {tokens["danger_text"]};
                border: 1px solid {tokens["danger_soft_border"]};
            }}
            QLabel#MonthlyExportChecklist[tone="success"] {{
                background: {tokens["success_bg"]}; color: {tokens["success_text"]};
                border: 1px solid {tokens["total_border"]}; font-weight: 700;
            }}
            """
        )
        app.refresh_button_roles(self, bool(is_dark))
        from monthly_workspace_design import apply_monthly_design_theme

        apply_monthly_design_theme(self, is_dark)
        self._render_patient_metrics()

    def apply_layout_profile(self, snapshot):
        compact = snapshot.applied_profile in (PROFILE_VERY_COMPACT, PROFILE_COMPACT)
        standard = snapshot.applied_profile == PROFILE_STANDARD
        margin = 7 if compact else 12 if standard else 18
        spacing = 6 if compact else 9
        self.monthly_root_layout.setContentsMargins(
            margin, margin, margin, margin
        )
        self.monthly_root_layout.setSpacing(spacing)
        # Section and step tabs stay content-sized so they do not compete
        # with the full-width module tabs above them.
        self.section_tabs.tabBar().setExpanding(False)
        self.section_tabs.tabBar().setUsesScrollButtons(compact)
        self.steps.tabBar().setExpanding(False)
        self.steps.tabBar().setUsesScrollButtons(compact)
        nav_width = 225 if compact else 280 if standard else 320
        self.monthly_navigator.setMinimumWidth(nav_width)
        self.monthly_navigator.setMaximumWidth(
            285 if compact else 360
        )
        self.monthly_main_splitter.setHandleWidth(5 if compact else 8)
        owner = self.parentWidget()
        while owner is not None and not hasattr(owner, "display_layout"):
            owner = owner.parentWidget()
        if owner is not None:
            owner.display_layout.restore_splitter(
                self.monthly_main_splitter,
                "monthly_lists",
                (0.25 if compact else 0.23, 0.75 if compact else 0.77),
                (nav_width, 480 if compact else 620),
            )
        row_height = 30 if compact else 34
        self.saved_batches.verticalHeader().setDefaultSectionSize(row_height)
        # Batch cards paint two lines (ARS, then period and count).
        self.batches.verticalHeader().setDefaultSectionSize(44 if compact else 48)
        for table in (self.batches, self.saved_batches):
            table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
            table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.saved_filters_layout.setHorizontalSpacing(6 if compact else 10)
        self.saved_filters_layout.setVerticalSpacing(6)

    def _build_saved_batches_tab(self):
        page = QWidget()
        page.setObjectName("MonthlySavedListsPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        filters_card = QWidget()
        filters_card.setObjectName("MonthlySavedFilters")
        filters = QGridLayout(filters_card)
        self.saved_filters_layout = filters
        filters.setContentsMargins(14, 12, 14, 12)
        self.saved_ars_filter = QComboBox()
        self.saved_year_filter = QComboBox()
        self.saved_month_filter = QComboBox()
        self.saved_status_filter = QComboBox()
        self.saved_ars_filter.addItem("Todas las ARS", "")
        self.saved_year_filter.addItem("Todos los años", None)
        self.saved_month_filter.addItem("Todos los meses", None)
        for number, name in enumerate(app.CreateMonthlyBatchDialog.MONTHS, 1):
            self.saved_month_filter.addItem(f"{number:02d} - {name}", number)
        self.saved_status_filter.addItem("Todos", "")
        self.saved_status_filter.addItem("Pendientes", app.BATCH_PENDING)
        self.saved_status_filter.addItem("Enviados", app.BATCH_SENT)
        filters.addWidget(QLabel("ARS:"), 0, 0)
        filters.addWidget(self.saved_ars_filter, 0, 1)
        filters.addWidget(QLabel("Año:"), 0, 2)
        filters.addWidget(self.saved_year_filter, 0, 3)
        filters.addWidget(QLabel("Mes:"), 0, 4)
        filters.addWidget(self.saved_month_filter, 0, 5)
        filters.addWidget(QLabel("Estado:"), 0, 6)
        filters.addWidget(self.saved_status_filter, 0, 7)
        filters.setColumnStretch(1, 2)
        filters.setColumnStretch(3, 1)
        filters.setColumnStretch(5, 1)
        filters.setColumnStretch(7, 1)
        layout.addWidget(filters_card)

        self.saved_batches = QTableWidget(0, 10)
        self.saved_batches.setObjectName("ModernDataTable")
        self.saved_batches.setHorizontalHeaderLabels([
            "ID", "Período", "ARS", "Versión", "Registros", "Total",
            "Estado", "Creado", "Enviado", "Usuario que envió",
        ])
        self.saved_batches.setColumnHidden(0, True)
        self.saved_batches.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.saved_batches.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.saved_batches.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.saved_batches.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for column, width in {1: 105, 3: 70, 4: 80, 5: 110, 6: 95, 7: 145, 8: 145, 9: 145}.items():
            self.saved_batches.setColumnWidth(column, width)
        layout.addWidget(self.saved_batches, 1)

        actions_card = QWidget()
        actions_card.setObjectName("ModernActionBar")
        actions = QHBoxLayout(actions_card)
        actions.setContentsMargins(10, 8, 10, 8)
        self.saved_open_button = QPushButton("Abrir")
        self.saved_edit_button = QPushButton("Editar")
        self.saved_delete_button = QPushButton("Eliminar")
        self.saved_export_button = QPushButton("Exportar")
        self.saved_confirm_button = QPushButton("Confirmar como enviado")
        self.saved_report_button = QPushButton("Generar reporte")
        app.set_button_role(self.saved_open_button, "neutral")
        app.set_button_role(self.saved_edit_button, "info")
        app.set_button_role(self.saved_delete_button, "danger")
        app.set_button_role(self.saved_export_button, "report")
        app.set_button_role(self.saved_confirm_button, "success")
        app.set_button_role(self.saved_report_button, "report")
        for button in (
            self.saved_open_button, self.saved_edit_button,
            self.saved_delete_button, self.saved_export_button,
            self.saved_confirm_button, self.saved_report_button,
        ):
            button.setEnabled(False)
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addWidget(actions_card)

        self.saved_ars_filter.currentIndexChanged.connect(self._filter_saved_batches)
        self.saved_year_filter.currentIndexChanged.connect(self._filter_saved_batches)
        self.saved_month_filter.currentIndexChanged.connect(self._filter_saved_batches)
        self.saved_status_filter.currentIndexChanged.connect(self._filter_saved_batches)
        self.saved_batches.itemSelectionChanged.connect(self._update_saved_actions)
        self.saved_batches.doubleClicked.connect(self._open_saved_batch)
        self.saved_open_button.clicked.connect(self._open_saved_batch)
        self.saved_edit_button.clicked.connect(self._edit_saved_batch)
        self.saved_delete_button.clicked.connect(self._delete_saved_batch)
        self.saved_export_button.clicked.connect(self._export_saved_batch)
        self.saved_confirm_button.clicked.connect(self._confirm_saved_batch)
        self.saved_report_button.clicked.connect(self.generate_saved_batches_report)
        return page

    def _selected_saved_batch(self):
        row = self.saved_batches.currentRow()
        if row < 0 or not self.saved_batches.item(row, 0):
            return None
        return self.saved_batches.item(row, 0).data(Qt.UserRole)

    def _selected_saved_batches(self):
        selection = self.saved_batches.selectionModel()
        if selection is None:
            return []
        rows = sorted({index.row() for index in selection.selectedRows(0)})
        return [
            self.saved_batches.item(row, 0).data(Qt.UserRole)
            for row in rows
            if self.saved_batches.item(row, 0)
            and not self.saved_batches.isRowHidden(row)
        ]

    def _fill_saved_batches(self, rows):
        ars_value = self.saved_ars_filter.currentData()
        year_value = self.saved_year_filter.currentData()
        ars_names = sorted(
            {str(row.get("ars_display_name") or row.get("ars") or "") for row in rows},
            key=str.casefold,
        )
        years = sorted({int(row["period_year"]) for row in rows}, reverse=True)
        self.saved_ars_filter.blockSignals(True)
        self.saved_year_filter.blockSignals(True)
        self.saved_ars_filter.clear()
        self.saved_ars_filter.addItem("Todas las ARS", "")
        for name in ars_names:
            self.saved_ars_filter.addItem(name, app.normalize_monthly_ars_name(name))
        self.saved_year_filter.clear()
        self.saved_year_filter.addItem("Todos los años", None)
        for year in years:
            self.saved_year_filter.addItem(str(year), year)
        ars_index = self.saved_ars_filter.findData(ars_value)
        year_index = self.saved_year_filter.findData(year_value)
        self.saved_ars_filter.setCurrentIndex(max(0, ars_index))
        self.saved_year_filter.setCurrentIndex(max(0, year_index))
        self.saved_ars_filter.blockSignals(False)
        self.saved_year_filter.blockSignals(False)

        self.saved_batches.setRowCount(0)
        for data in rows:
            row = self.saved_batches.rowCount()
            self.saved_batches.insertRow(row)
            period = f"{int(data['period_month']):02d}-{int(data['period_year']):04d}"
            values = [
                data["id"], period,
                data.get("ars_display_name") or data.get("ars") or "",
                data.get("version") or 1, data.get("receipts") or 0,
                f"RD$ {float(data.get('total') or 0):,.2f}",
                app.batch_status_label(data.get("status")),
                str(data.get("created_at") or ""),
                str(data.get("sent_at") or ""),
                str(data.get("sent_by") or ""),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.UserRole, dict(data))
                if column == 6:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.saved_batches.setItem(row, column, item)
        self._filter_saved_batches()
        if self.saved_batches.rowCount():
            self.saved_batches.selectRow(0)
        else:
            self._update_saved_actions()

    def _filter_saved_batches(self, _index=None):
        ars_filter = str(self.saved_ars_filter.currentData() or "")
        year_filter = self.saved_year_filter.currentData()
        month_filter = self.saved_month_filter.currentData()
        status_filter = str(self.saved_status_filter.currentData() or "")
        for row in range(self.saved_batches.rowCount()):
            data = self.saved_batches.item(row, 0).data(Qt.UserRole) or {}
            normalized_status = app.batch_status_label(data.get("status"))
            hidden = bool(
                (
                    ars_filter
                    and app.normalize_monthly_ars_name(
                        data.get("ars_display_name") or data.get("ars")
                    ) != ars_filter
                )
                or (year_filter is not None and int(data.get("period_year") or 0) != int(year_filter))
                or (month_filter is not None and int(data.get("period_month") or 0) != int(month_filter))
                or (status_filter and normalized_status != status_filter)
            )
            self.saved_batches.setRowHidden(row, hidden)
        self._update_saved_actions()

    def _update_saved_actions(self):
        selected = self._selected_saved_batches()
        batch = selected[0] if len(selected) == 1 else None
        editable = bool(batch and app.batch_is_editable(batch))
        exists = bool(batch)
        pending = bool(
            batch and app.normalize_batch_status(batch.get("status")) == app.BATCH_PENDING
        )
        self.saved_open_button.setEnabled(exists)
        self.saved_edit_button.setEnabled(editable)
        self.saved_delete_button.setEnabled(editable)
        self.saved_export_button.setEnabled(exists)
        self.saved_confirm_button.setEnabled(
            pending
            and bool(batch.get("last_export_path"))
            and os.path.isfile(str(batch.get("last_export_path") or ""))
        )
        self.saved_report_button.setEnabled(
            any(app.batch_status_label(item.get("status")) == app.BATCH_SENT for item in selected)
        )

    def _select_batch_in_preparation(self, batch_id: int, step=None):
        self.section_tabs.setCurrentIndex(0)
        for row in range(self.batches.rowCount()):
            if int(self.batches.item(row, 0).text()) == int(batch_id):
                self.batches.selectRow(row)
                if step is not None:
                    QTimer.singleShot(250, lambda: self.steps.setCurrentIndex(step))
                return True
        return False

    def _open_saved_batch(self, _index=None):
        batch = self._selected_saved_batch()
        if batch:
            self._select_batch_in_preparation(int(batch["id"]))

    def _edit_saved_batch(self):
        batch = self._selected_saved_batch()
        if batch and self._select_batch_in_preparation(int(batch["id"]), 0):
            QTimer.singleShot(300, self.edit_current_batch)

    def _delete_saved_batch(self):
        batch = self._selected_saved_batch()
        if batch and self._select_batch_in_preparation(int(batch["id"])):
            QTimer.singleShot(300, self.delete_current_batch)

    def _export_saved_batch(self):
        batch = self._selected_saved_batch()
        if not batch:
            return
        if app.batch_is_editable(batch):
            if self._select_batch_in_preparation(int(batch["id"]), 2):
                QTimer.singleShot(
                    100,
                    lambda batch_id=int(batch["id"]): self._export_when_loaded(batch_id),
                )
        else:
            path = str(batch.get("last_export_path") or "")
            if path and os.path.isfile(path):
                os.startfile(path)
            else:
                QMessageBox.warning(self, "Exportar", "El archivo exportado no está disponible.")

    def _export_when_loaded(self, batch_id: int, attempts: int = 30):
        if int(self.current_batch_id or 0) == int(batch_id) and self.current_batch:
            self.export_workbook()
            return
        if attempts > 0:
            QTimer.singleShot(
                100,
                lambda: self._export_when_loaded(batch_id, attempts - 1),
            )

    def _confirm_saved_batch(self):
        batch = self._selected_saved_batch()
        if batch and self._select_batch_in_preparation(int(batch["id"]), 2):
            QTimer.singleShot(350, self.confirm_current_batch_sent)

    def generate_saved_batches_report(self):
        selected = self._selected_saved_batches()
        sent_ids = [
            int(item["id"]) for item in selected
            if app.batch_status_label(item.get("status")) == app.BATCH_SENT
        ]
        if not sent_ids:
            QMessageBox.information(
                self, "Generar reporte",
                "Selecciona uno o varios listados ENVIADOS.",
            )
            return
        output_dir = QFileDialog.getExistingDirectory(
            self, "Guardar reporte de listados enviados", app.REPORTS_DIR,
        )
        if not output_dir:
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_path = os.path.join(output_dir, f"Reporte_Listados_Enviados_{stamp}")
        generated_by = str(self.current_user.get("username") or "Sistema")
        self.saved_report_button.setEnabled(False)

        def operation():
            rows = app.list_sent_billing_batches_report(batch_ids=sent_ids)
            if not rows:
                raise ValueError("Los listados seleccionados ya no están ENVIADOS.")
            return create_sent_batches_reports(
                base_path, rows, generated_by, app.LOGO_PATH,
            )

        def completed(paths):
            self._update_saved_actions()
            pdf_path, xlsx_path = paths
            QMessageBox.information(
                self, "Reporte generado",
                "Se generaron correctamente:\n"
                f"• PDF: {pdf_path}\n"
                f"• Excel: {xlsx_path}",
            )

        def failed(message):
            self._update_saved_actions()
            QMessageBox.critical(self, "Generar reporte", message)

        self._start_monthly_worker(operation, completed, failed)

    def _build_configuration_tab(self):
        scroll = QScrollArea()
        scroll.setObjectName("MonthlyConfigurationScroll")
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setMinimumWidth(0)
        scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        content = QWidget()
        content.setObjectName("MonthlyConfigurationContent")
        content.setMinimumWidth(0)
        content.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        grid = QGridLayout(content)
        grid.setContentsMargins(12, 12, 12, 12)
        grid.setSpacing(12)

        fiscal_box = QGroupBox("Datos fiscales de este envío")
        fiscal_box.setObjectName("ModernCard")
        fiscal = QFormLayout(fiscal_box)
        self.invoice_date = QDateEdit()
        self.invoice_date.setCalendarPopup(True)
        self.invoice_date.setDisplayFormat("dd-MM-yyyy")
        self.invoice_date.setDate(QDate.currentDate())
        self.invoice_number = QLineEdit()
        self.invoice_number.setPlaceholderText("Ej.: 505")
        self.ncf = QLineEdit()
        self.ncf.setPlaceholderText("Ej.: B0100000505")
        self.ncf_expiration = QLineEdit()
        self.ncf_expiration.setPlaceholderText("DD-MM-AAAA (opcional)")
        fiscal.addRow("Fecha de factura:", self.invoice_date)
        fiscal.addRow("Número de factura:", self.invoice_number)
        fiscal.addRow("NCF:", self.ncf)
        fiscal.addRow("Vencimiento NCF:", self.ncf_expiration)
        grid.addWidget(fiscal_box, 0, 0)

        ars_box = QGroupBox("Datos de la ARS")
        ars_box.setObjectName("ModernCard")
        ars_form = QFormLayout(ars_box)
        self.ars_display_name = QLineEdit()
        self.ars_rnc = QLineEdit()
        self.ars_phone = QLineEdit()
        self.ars_email = QLineEdit()
        self.ars_address = QTextEdit()
        self.ars_administrative_notes = QTextEdit()
        self.ars_address.setMaximumHeight(72)
        self.ars_administrative_notes.setMaximumHeight(58)
        self.ars_address.setPlaceholderText(
            "Dirección que aparecerá en la factura global"
        )
        ars_form.addRow("Nombre para imprimir:", self.ars_display_name)
        ars_form.addRow("RNC de la ARS:", self.ars_rnc)
        ars_form.addRow("Teléfono:", self.ars_phone)
        ars_form.addRow("Correo:", self.ars_email)
        ars_form.addRow("Dirección:", self.ars_address)
        ars_form.addRow("Notas administrativas:", self.ars_administrative_notes)
        grid.addWidget(ars_box, 0, 1)

        institution_box = QGroupBox("Prestador y firma institucional")
        institution_box.setObjectName("ModernCard")
        institution = QGridLayout(institution_box)
        self.provider_code = QLineEdit()
        self.provider_name = QLineEdit()
        self.provider_rnc = QLineEdit()
        self.director_name = QLineEdit()
        self.director_title = QLineEdit()
        self.service_description = QLineEdit()
        self.specialty_default = QLineEdit()
        institution.addWidget(QLabel("Código prestador:"), 0, 0)
        institution.addWidget(self.provider_code, 0, 1)
        institution.addWidget(QLabel("RNC del centro:"), 0, 2)
        institution.addWidget(self.provider_rnc, 0, 3)
        institution.addWidget(QLabel("Nombre prestador:"), 1, 0)
        institution.addWidget(self.provider_name, 1, 1, 1, 3)
        institution.addWidget(QLabel("Directora:"), 2, 0)
        institution.addWidget(self.director_name, 2, 1)
        institution.addWidget(QLabel("Cargo:"), 2, 2)
        institution.addWidget(self.director_title, 2, 3)
        institution.addWidget(QLabel("Descripción global:"), 3, 0)
        institution.addWidget(self.service_description, 3, 1)
        institution.addWidget(QLabel("Especialidad predeterminada:"), 3, 2)
        institution.addWidget(self.specialty_default, 3, 3)
        institution.setColumnStretch(1, 1)
        institution.setColumnStretch(3, 1)
        grid.addWidget(institution_box, 1, 0, 1, 2)

        totals_box = QGroupBox("Ajustes de la factura global")
        totals_box.setObjectName("ModernCard")
        totals = QHBoxLayout(totals_box)
        self.discount = QDoubleSpinBox()
        self.discount.setRange(0, 999999999)
        self.discount.setDecimals(2)
        self.discount.setPrefix("RD$ ")
        self.itbis = QDoubleSpinBox()
        self.itbis.setRange(0, 999999999)
        self.itbis.setDecimals(2)
        self.itbis.setPrefix("RD$ ")
        totals.addWidget(QLabel("Descuento:"))
        totals.addWidget(self.discount)
        totals.addSpacing(18)
        totals.addWidget(QLabel("ITBIS:"))
        totals.addWidget(self.itbis)
        totals.addStretch(1)
        grid.addWidget(totals_box, 2, 0, 1, 2)

        save_row = QHBoxLayout()
        self.save_profile = QCheckBox(
            "Guardar estos datos institucionales como predeterminados para esta ARS"
        )
        self.save_profile.setChecked(True)
        self.save_configuration_button = QPushButton("Guardar datos del envío")
        app.set_button_role(self.save_configuration_button, "success")
        self.save_configuration_button.clicked.connect(self.save_configuration)
        self.invoice_date.dateChanged.connect(
            self._update_configuration_save_state
        )
        self.ars_display_name.textChanged.connect(
            self._update_configuration_save_state
        )
        save_row.addWidget(self.save_profile)
        save_row.addStretch(1)
        save_row.addWidget(self.save_configuration_button)
        grid.addLayout(save_row, 3, 0, 1, 2)
        self.configuration_status = QLabel()
        self.configuration_status.setObjectName("MonthlyConfigurationStatus")
        self.configuration_status.setWordWrap(True)
        grid.addWidget(self.configuration_status, 4, 0, 1, 2)
        grid.setRowStretch(5, 1)
        scroll.setWidget(content)
        return scroll

    def _build_patients_tab(self):
        page = QWidget()
        page.setObjectName("MonthlyPatientsPage")
        layout = QVBoxLayout(page)
        top = QHBoxLayout()
        self.patient_search = QLineEdit()
        self.patient_search.setPlaceholderText(
            "Buscar paciente, NSS, cédula, recibo o autorización..."
        )
        self.patient_search.textChanged.connect(self._filter_patients)
        self.patient_metrics = QLabel()
        top.addWidget(self.patient_search, 1)
        top.addWidget(self.patient_metrics)
        layout.addLayout(top)

        filters = QHBoxLayout()
        filters.addWidget(QLabel("Fecha de servicio:"))
        self.candidate_date_filter = QComboBox()
        self.candidate_date_filter.addItem("No aplicar límite", "NONE")
        self.candidate_date_filter.addItem("Últimos 15 días", 15)
        self.candidate_date_filter.addItem("Últimos 30 días", 30)
        self.candidate_date_filter.addItem("Últimos 60 días", 60)
        self.candidate_date_filter.addItem("Últimos 90 días", 90)
        self.candidate_date_filter.addItem("Rango personalizado", "CUSTOM")
        self.candidate_date_filter.setCurrentIndex(5)
        # Until a batch opens, the current month; each batch then uses its own.
        month_start = QDate.currentDate().addDays(1 - QDate.currentDate().day())
        self.candidate_date_from = QDateEdit(month_start)
        self.candidate_date_to = QDateEdit(month_start.addMonths(1).addDays(-1))
        for date_edit in (self.candidate_date_from, self.candidate_date_to):
            date_edit.setCalendarPopup(True)
            date_edit.setDisplayFormat("dd-MM-yyyy")
            date_edit.setMinimumWidth(145)
            date_edit.setSizePolicy(QSizePolicy.MinimumExpanding, QSizePolicy.Fixed)
            date_edit.setVisible(True)
        self.candidate_date_label = QLabel("")
        self.candidate_date_label.setObjectName("AuditSummary")
        filters.addWidget(self.candidate_date_filter)
        filters.addWidget(self.candidate_date_from)
        filters.addWidget(QLabel("a"))
        filters.itemAt(filters.count() - 1).widget().setVisible(False)
        self.candidate_date_separator = filters.itemAt(filters.count() - 1).widget()
        filters.addWidget(self.candidate_date_to)
        self.search_candidates_button = QPushButton("Buscar pacientes")
        app.set_button_role(self.search_candidates_button, "info")
        self.search_candidates_button.setAutoDefault(False)
        self.search_candidates_button.setDefault(False)
        self.search_candidates_button.clicked.connect(self._load_candidates_async)
        filters.addWidget(self.search_candidates_button)
        filters.addStretch(1)
        layout.addLayout(filters)

        self.patients_loading_label = QLabel("Cargando pacientes…")
        self.patients_loading_label.setObjectName("MonthlyLoadingLabel")
        self.patients_loading_label.setVisible(False)
        self.correction_progress.connect(self.patients_loading_label.setText)
        layout.addWidget(self.patients_loading_label)

        self.patients = QTableWidget(0, 10)
        self.patients.setHorizontalHeaderLabels(
            [
                "ID",
                "Estado",
                "Recibo",
                "Tipo doc.",
                "NSS / cédula",
                "Paciente",
                "Fecha servicio",
                "Autorización",
                "Especialidad",
                "Valor",
            ]
        )
        self.patients.setColumnHidden(0, True)
        self.patients.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.patients.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.patients.setContextMenuPolicy(Qt.CustomContextMenu)
        self.patients.customContextMenuRequested.connect(
            self._show_patients_context_menu
        )
        self.patients.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.patients.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        for column, width in {
            1: 85,
            2: 75,
            3: 85,
            4: 135,
            6: 105,
            7: 125,
            8: 150,
            9: 110,
        }.items():
            self.patients.setColumnWidth(column, width)
        self.patients.doubleClicked.connect(self.edit_selected_patient)
        layout.addWidget(self.patients, 1)

        hint = QLabel(
            "Doble clic en un paciente para corregir NSS/cédula, autorización "
            "o especialidad. El nombre, la fecha y el valor provienen del recibo "
            "auditado y permanecen protegidos."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        actions = QHBoxLayout()
        self.edit_patient_button = QPushButton("Corregir identificación")
        self.invoice_selected_button = QPushButton("Confirmar como facturado (0)")
        app.set_button_role(self.invoice_selected_button, "success")
        self.invoice_selected_button.setToolTip(
            "Revisa y confirma como facturados los pacientes seleccionados "
            "cuyo recibo sigue pendiente."
        )
        self.invoice_selected_button.clicked.connect(self.confirm_selected_as_invoiced)
        self.add_receipt_button = QPushButton("Añadir pacientes de la ARS")
        self.add_all_receipts_button = QPushButton("Agregar todo (0)")
        self.candidate_results_label = QLabel("")
        self.remove_receipt_button = QPushButton("Retirar del expediente")
        app.set_button_role(self.edit_patient_button, "info")
        app.set_button_role(self.add_receipt_button, "success")
        app.set_button_role(self.add_all_receipts_button, "success")
        app.set_button_role(self.remove_receipt_button, "danger")
        self.edit_patient_button.clicked.connect(self.edit_selected_patient)
        self.add_receipt_button.clicked.connect(self.add_available_receipt)
        self.add_all_receipts_button.clicked.connect(self.add_all_available_receipts)
        self.remove_receipt_button.clicked.connect(self.remove_selected_receipt)
        self.patients.itemSelectionChanged.connect(self._update_patient_actions)
        self.candidate_date_filter.currentIndexChanged.connect(
            self._candidate_filter_changed
        )
        self.candidate_date_from.dateChanged.connect(
            self._candidate_custom_date_changed
        )
        self.candidate_date_to.dateChanged.connect(self._candidate_custom_date_changed)
        actions.addWidget(self.edit_patient_button)
        actions.addWidget(self.invoice_selected_button)
        actions.addWidget(self.add_receipt_button)
        actions.addWidget(self.add_all_receipts_button)
        actions.addWidget(self.candidate_results_label)
        actions.addWidget(self.candidate_date_label, 1)
        actions.addWidget(self.remove_receipt_button)
        layout.addLayout(actions)
        return page

    def _filter_patients(self, text):
        if hasattr(self, "monthly_workspace"):
            self.monthly_workspace.filter_rows(text)
            return
        app.filter_table_widget(self.patients, text)
        self._update_patient_actions()

    def _update_patient_actions(self):
        selected = self._selected_receipts()
        editable = self._is_current_batch_editable() and not self._patients_loading
        self.edit_patient_button.setEnabled(
            editable and len(selected) == 1 and bool(selected[0].get("recibo_id"))
        )
        self.remove_receipt_button.setEnabled(editable and bool(selected))
        self.remove_receipt_button.setText(f"Retirar ({len(selected)})")
        self.remove_receipt_button.setToolTip(
            "Retirar los seleccionados solo del listado; conservar recibos e historial."
        )
        can_invoice = app.user_has_permission(
            self.current_user, app.PERMISSION_VALIDATE_RECEIPT
        )
        to_invoice = self._invoice_pending_selection() if can_invoice else []
        self.invoice_selected_button.setVisible(can_invoice)
        self.invoice_selected_button.setText(
            f"Confirmar como facturado ({len(to_invoice)})"
        )
        self.invoice_selected_button.setEnabled(
            bool(to_invoice) and not self._patients_loading
        )
        if hasattr(self, "monthly_workspace"):
            self.monthly_workspace.update_details()

    def _invoice_pending_selection(self):
        return [
            receipt for receipt in self._selected_receipts()
            if receipt.get("recibo_id") and invoice_pending(receipt)
        ]

    def confirm_selected_as_invoiced(self, _checked=False):
        receipts = self._invoice_pending_selection()
        if not receipts or self._patients_loading:
            return
        confirmed = confirm_receipts_as_invoiced(
            self, [int(receipt["recibo_id"]) for receipt in receipts], self.current_user
        )
        if not confirmed:
            return
        self.load_selected_batch()
        app.FloatingToast(
            f"{len(confirmed)} recibo(s) confirmados como facturados", self
        ).show()

    def _patients_context_menu(self):
        menu = QMenu(self)
        for button in (
            self.edit_patient_button,
            self.invoice_selected_button,
            self.search_candidates_button,
            self.add_receipt_button,
            self.add_all_receipts_button,
        ):
            action = menu.addAction(button.text())
            action.setEnabled(button.isEnabled())
            action.triggered.connect(button.click)
        self._add_document_type_menu(menu)
        menu.addSeparator()
        select_all = menu.addAction("Seleccionar todos los visibles")
        select_all.setEnabled(
            bool(self.current_receipts) and not self._patients_loading
        )
        select_all.triggered.connect(self.patients.selectAll)
        clear = menu.addAction("Limpiar selección")
        clear.setEnabled(bool(self._selected_receipts()) and not self._patients_loading)
        clear.triggered.connect(self.patients.clearSelection)
        menu.addSeparator()
        remove = menu.addAction(
            f"Retirar seleccionados ({len(self._selected_receipts())})"
        )
        remove.setEnabled(self.remove_receipt_button.isEnabled())
        remove.triggered.connect(self.remove_receipt_button.click)
        return menu

    def _add_document_type_menu(self, menu):
        from monthly_receipt_fields import document_type_key, list_document_options

        selected = self._selected_receipts()
        submenu = menu.addMenu(f"Cambiar tipo de identificación ({len(selected)})")
        submenu.setObjectName("MonthlyDocumentTypeMenu")
        submenu.setToolTipsVisible(True)
        submenu.setEnabled(
            bool(selected)
            and self._is_current_batch_editable()
            and not self._patients_loading
            and app.user_has_permission(self.current_user, app.PERMISSION_MANAGE_BILLING_LISTS)
        )
        kinds = {
            document_type_key(receipt.get("document_type_snapshot") or "NSS")
            for receipt in selected
            if receipt.get("recibo_id")
        }
        for kind in list_document_options((self.current_batch or {}).get("ars")):
            action = submenu.addAction(kind)
            # A type every selected receipt already has is nothing to change.
            action.setEnabled(kinds != {document_type_key(kind)})
            action.triggered.connect(
                lambda _checked=False, kind=kind: self.change_selected_document_type(kind)
            )
        return submenu

    def _show_patients_context_menu(self, position):
        index = self.patients.indexAt(position)
        if (
            index.isValid()
            and not self.patients.item(index.row(), index.column()).isSelected()
        ):
            self.patients.selectRow(index.row())
        menu = self._patients_context_menu()
        menu.exec(self.patients.viewport().mapToGlobal(position))
        menu.deleteLater()

    def _build_export_tab(self):
        page = QWidget()
        page.setObjectName("MonthlyExportPage")
        layout = QVBoxLayout(page)
        heading = QLabel("Expediente listo para entregar")
        heading.setObjectName("ModernTitle")
        layout.addWidget(heading)
        description = QLabel(
            "El archivo incluye dos hojas listas para imprimir: la relación "
            "completa de Emergencias y la factura global de la ARS. Los totales "
            "de ambas hojas permanecen vinculados por fórmulas."
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        self.export_summary = QLabel()
        self.export_summary.setObjectName("AuditSummary")
        self.export_summary.setWordWrap(True)
        layout.addWidget(self.export_summary)
        self.export_checklist = QLabel()
        self.export_checklist.setObjectName("MonthlyExportChecklist")
        self.export_checklist.setWordWrap(True)
        self.export_checklist.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.export_checklist)

        cards = QHBoxLayout()
        relation_card = QGroupBox("Hoja 1 · Relación Emergencias")
        relation_layout = QVBoxLayout(relation_card)
        relation_layout.addWidget(QLabel(
            "Logo institucional, datos del prestador, NCF/factura, pacientes, "
            "NSS o cédula, autorización, especialidad y total reclamado."
        ))
        invoice_card = QGroupBox("Hoja 2 · Factura Global")
        invoice_layout = QVBoxLayout(invoice_card)
        invoice_layout.addWidget(QLabel(
            "Datos fiscales, RNC y dirección de la ARS, cantidad de pacientes, "
            "subtotal, descuento, ITBIS, total general y firma de la directora."
        ))
        cards.addWidget(relation_card)
        cards.addWidget(invoice_card)
        layout.addLayout(cards)

        export_actions = QHBoxLayout()
        self.export_button = QPushButton("Generar Excel completo")
        self.open_export_button = QPushButton("Abrir último Excel")
        self.confirm_sent_button = QPushButton("Confirmar como enviado")
        app.set_button_role(self.export_button, "report")
        app.set_button_role(self.open_export_button, "neutral")
        app.set_button_role(self.confirm_sent_button, "success")
        self.export_button.setMinimumHeight(48)
        self.open_export_button.setMinimumHeight(48)
        self.confirm_sent_button.setMinimumHeight(48)
        self.export_button.clicked.connect(self.export_workbook)
        self.open_export_button.clicked.connect(self.open_last_export)
        self.confirm_sent_button.clicked.connect(self.confirm_current_batch_sent)
        export_actions.addWidget(self.export_button)
        export_actions.addWidget(self.open_export_button)
        export_actions.addWidget(self.confirm_sent_button)
        export_actions.addStretch(1)
        layout.addLayout(export_actions)
        layout.addStretch(1)
        return page

    def _apply_batches(self, rows, select_id=None):
        self._batch_periods = {
            int(data["id"]): (int(data["period_year"]), int(data["period_month"]))
            for data in rows
        }
        self._fill_saved_batches(rows)
        self.batches.blockSignals(True)
        self.batches.setRowCount(0)
        selected_row = -1
        for data in rows:
            row = self.batches.rowCount()
            self.batches.insertRow(row)
            values = [
                data["id"],
                f"{app.CreateMonthlyBatchDialog.MONTHS[int(data['period_month']) - 1]} "
                f"{data['period_year']}",
                data.get("ars_display_name") or data["ars"],
                data.get("receipts", 0),
                app.batch_status_label(data["status"]),
            ]
            for column, value in enumerate(values):
                self.batches.setItem(row, column, QTableWidgetItem(str(value)))
            if select_id and int(data["id"]) == int(select_id):
                selected_row = row
        self.filter_batches()
        if self.batches.rowCount():
            self.batches.selectRow(selected_row if selected_row >= 0 else 0)
            self.batches.blockSignals(False)
            self.load_selected_batch()
        else:
            self.batches.blockSignals(False)
            self._reset_configuration_form()
            self.navigator_summary.setText(
                "Aún no hay expedientes. Pulsa «Nuevo expediente» para comenzar."
            )

    def load_batches(self, select_id=None):
        """Compatibility path retained for post-mutation callers."""
        self._apply_batches(app.list_monthly_billing_batches(), select_id)

    def load_batches_async(self, select_id=None):
        """Fetches Listados data after navigation has painted."""
        if self._batches_load_pending:
            return
        self._batches_load_pending = True
        self.refresh_button.setEnabled(False)

        def completed(rows):
            self._batches_load_pending = False
            self.refresh_button.setEnabled(True)
            self._apply_batches(rows or [], select_id)

        def failed(message):
            self._batches_load_pending = False
            self.refresh_button.setEnabled(True)
            app.write_runtime_log(f"Listados ARS: carga de expedientes: {message}")
            self.navigator_summary.setText(
                "No se pudieron actualizar los expedientes. Intenta nuevamente."
            )

        self._start_monthly_worker(app.list_monthly_billing_batches, completed, failed)

    def filter_batches(self, _text=None):
        text = self.batch_search.text().strip().casefold()
        for row in range(self.batches.rowCount()):
            haystack = " ".join(
                self.batches.item(row, column).text()
                for column in range(1, self.batches.columnCount())
                if self.batches.item(row, column)
            ).casefold()
            self.batches.setRowHidden(row, bool(text and text not in haystack))

    def _set_configuration(self, batch: dict):
        profile = app.get_ars_billing_profile(str(batch.get("ars") or ""))

        def configured(batch_key: str, profile_key: str | None = None, default=""):
            value = batch.get(batch_key)
            if value is None or (isinstance(value, str) and not value.strip()):
                value = profile.get(profile_key or batch_key)
            if value is None or (isinstance(value, str) and not value.strip()):
                value = default
            return value

        self._configuration_loading = True
        try:
            invoice_date_value = configured("invoice_date")
            if not invoice_date_value:
                invoice_date_value = str(batch.get("created_at") or "")[:10]
            date_value = QDate.fromString(
                str(invoice_date_value or ""), "yyyy-MM-dd"
            )
            self.invoice_date.setDate(
                date_value if date_value.isValid() else QDate.currentDate()
            )
            self.invoice_number.setText(str(batch.get("invoice_number") or ""))
            self.ncf.setText(str(batch.get("ncf") or ""))
            expiry = str(batch.get("ncf_expiration_date") or "")
            try:
                expiry = datetime.strptime(expiry, "%Y-%m-%d").strftime("%d-%m-%Y") if expiry else ""
            except ValueError:
                pass
            self.ncf_expiration.setText(expiry)
            self.ars_display_name.setText(
                str(configured("ars_display_name", "display_name", batch.get("ars") or ""))
            )
            self.ars_rnc.setText(str(configured("ars_rnc")))
            self.ars_phone.setText(str(configured("ars_phone")))
            self.ars_email.setText(str(configured("ars_email")))
            self.ars_address.setPlainText(str(configured("ars_address")))
            self.ars_administrative_notes.setPlainText(
                str(configured("administrative_notes"))
            )
            self.provider_code.setText(str(configured("provider_code")))
            self.provider_name.setText(str(configured("provider_name")))
            self.provider_rnc.setText(str(configured("provider_rnc")))
            self.director_name.setText(str(configured("director_name")))
            self.director_title.setText(str(configured("director_title", default="DIRECTORA")))
            self.service_description.setText(
                str(configured("service_description", default="EMERGENCIA"))
            )
            self.specialty_default.setText(
                str(configured("specialty_default", default="EMERGENCIOLOGÍA"))
            )
            self.discount.setValue(float(batch.get("discount") or 0))
            self.itbis.setValue(float(batch.get("itbis") or 0))
        finally:
            self._configuration_loading = False

    def _configuration_widgets(self):
        return (
            self.invoice_date, self.invoice_number, self.ncf,
            self.ncf_expiration, self.ars_display_name, self.ars_rnc,
            self.ars_phone, self.ars_email, self.ars_address,
            self.ars_administrative_notes, self.provider_code, self.provider_name,
            self.provider_rnc, self.director_name, self.director_title,
            self.service_description, self.specialty_default,
            self.discount, self.itbis, self.save_profile,
        )

    def _is_current_batch_editable(self) -> bool:
        return bool(
            self.current_batch_id
            and self.current_batch
            and app.batch_is_editable(self.current_batch)
            and app.user_has_permission(self.current_user, app.PERMISSION_MANAGE_BILLING_LISTS)
        )

    def _update_configuration_save_state(self, *_args):
        if self._configuration_loading:
            return
        required_complete = bool(
            self.invoice_date.date().isValid()
            and self.ars_display_name.text().strip()
        )
        self.save_configuration_button.setEnabled(
            self._is_current_batch_editable() and required_complete
        )

    def _reset_configuration_form(self):
        self.current_batch_id = None
        self.current_batch = None
        self.current_receipts = []
        self.available_receipts = []
        self._configuration_loading = True
        try:
            self.invoice_date.setDate(QDate.currentDate())
            for widget in (
                self.invoice_number, self.ncf, self.ncf_expiration,
                self.ars_display_name, self.ars_rnc, self.ars_phone,
                self.ars_email, self.provider_code,
                self.provider_name, self.provider_rnc, self.director_name,
                self.director_title, self.service_description,
                self.specialty_default,
            ):
                widget.clear()
            self.ars_address.clear()
            self.ars_administrative_notes.clear()
            self.discount.setValue(0)
            self.itbis.setValue(0)
            self.save_profile.setChecked(True)
        finally:
            self._configuration_loading = False
        self.steps.setEnabled(False)
        for widget in self._configuration_widgets():
            widget.setEnabled(False)
        self.save_configuration_button.setEnabled(False)
        self.edit_batch_button.setEnabled(False)
        self.delete_batch_button.setEnabled(False)
        self.search_candidates_button.setEnabled(False)
        self.add_receipt_button.setEnabled(False)
        self.add_all_receipts_button.setEnabled(False)
        self.add_all_receipts_button.setText("Agregar todo (0)")
        self.export_button.setEnabled(False)
        self.open_export_button.setEnabled(False)
        self.confirm_sent_button.setEnabled(False)
        self.candidate_results_label.clear()
        self.configuration_status.clear()

    def _configuration_values(self) -> dict:
        return {
            "invoice_date": self.invoice_date.date().toString("yyyy-MM-dd"),
            "invoice_number": self.invoice_number.text().strip(),
            "ncf": self.ncf.text().strip(),
            "ncf_expiration_date": self.ncf_expiration.text().strip(),
            "ars_display_name": self.ars_display_name.text().strip(),
            "ars_rnc": self.ars_rnc.text().strip(),
            "ars_address": self.ars_address.toPlainText().strip(),
            "ars_phone": self.ars_phone.text().strip(),
            "ars_email": self.ars_email.text().strip(),
            "administrative_notes": self.ars_administrative_notes.toPlainText().strip(),
            "provider_code": self.provider_code.text().strip(),
            "provider_name": self.provider_name.text().strip(),
            "provider_rnc": self.provider_rnc.text().strip(),
            "director_name": self.director_name.text().strip(),
            "director_title": self.director_title.text().strip(),
            "service_description": self.service_description.text().strip(),
            "specialty_default": self.specialty_default.text().strip(),
            "discount": self.discount.value(),
            "itbis": self.itbis.value(),
        }

    @staticmethod
    def _receipt_problems(receipt: dict) -> list[str]:
        problems = []
        if not str(receipt.get("document_number_snapshot") or "").strip():
            problems.append("identificación")
        if not str(receipt.get("authorization_snapshot") or "").strip():
            problems.append("autorización")
        if not str(receipt.get("service_date_snapshot") or "").strip():
            problems.append("fecha")
        if float(receipt.get("total_snapshot") or 0) <= 0:
            problems.append("valor")
        return problems

    def _fill_patients(self, receipts):
        self.patients.setRowCount(0)
        complete = 0
        total = 0.0
        for data in receipts:
            row = self.patients.rowCount()
            self.patients.insertRow(row)
            problems = self._receipt_problems(data)
            if not problems:
                complete += 1
            temporary = not data.get("recibo_id") and data.get("admission_attention_id")
            status = (
                "POR REVISAR" if temporary else ("LISTO" if not problems else "REVISAR")
            )
            entry_key = monthly_batch_candidate_key(data)
            values = [
                entry_key,
                status,
                data.get("numero", ""),
                data.get("document_type_snapshot") or "NSS",
                data.get("document_number_snapshot") or "PENDIENTE",
                data.get("patient_snapshot") or data.get("nombre") or "",
                data.get("service_date_snapshot") or "",
                data.get("authorization_snapshot") or "PENDIENTE",
                _specialty_with_area(data) or "PENDIENTE",
                f"RD$ {float(data.get('total_snapshot') or 0):,.2f}",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 1:
                    item.setForeground(QColor("#0B6B45" if not problems else "#A32121"))
                    item.setToolTip(
                        "Registro completo"
                        if not problems
                        else "Falta: " + ", ".join(problems)
                    )
                self.patients.setItem(row, column, item)
            total += float(data.get("total_snapshot") or 0)
        self._patient_metric_values = (len(receipts), complete, total)
        self._render_patient_metrics()
        if hasattr(self, "monthly_workspace"):
            self.monthly_workspace.filled(receipts)

    def _render_patient_metrics(self):
        count, complete, total = getattr(self, "_patient_metric_values", None) or (
            0, 0, 0.0
        )
        tokens = app.visual_theme_tokens(bool(getattr(self, "_monthly_design_dark", False)))
        self.patient_metrics.setText(
            f"<b>{count}</b> pacientes · "
            f"<span style='color:{tokens['success_text']}'>{complete} listos</span> · "
            f"<span style='color:{tokens['danger_text']}'>{count - complete} por revisar</span> · "
            f"<b>RD$ {total:,.2f}</b>"
        )

    def _candidate_date_bounds(self):
        mode = self.candidate_date_filter.currentData()
        today = QDate.currentDate()
        if mode == "NONE":
            bounds = (None, None)
            label = "Mostrando todos los recibos guardados, incluso sin fecha disponible."
        elif mode == "CUSTOM":
            start = self.candidate_date_from.date()
            end = self.candidate_date_to.date()
            if start > end:
                raise ValueError("La fecha inicial no puede ser posterior a la final.")
            bounds = (start.toString("yyyy-MM-dd"), end.toString("yyyy-MM-dd"))
            label = (
                f"Filtro activo: {start.toString('dd-MM-yyyy')} a "
                f"{end.toString('dd-MM-yyyy')}."
            )
        else:
            days = int(mode)
            start = today.addDays(-(days - 1))
            bounds = (start.toString("yyyy-MM-dd"), today.toString("yyyy-MM-dd"))
            label = f"Filtro activo: últimos {days} días según la fecha del recibo."
        self.candidate_date_label.setText(label)
        return bounds

    def _candidate_filter_changed(self, _index=None):
        custom = self.candidate_date_filter.currentData() == "CUSTOM"
        self.candidate_date_from.setVisible(custom)
        self.candidate_date_separator.setVisible(custom)
        self.candidate_date_to.setVisible(custom)
        try:
            self._candidate_date_bounds()
        except ValueError as exc:
            self.candidate_date_label.setText(str(exc))
            return

    def _set_candidate_range_to_batch_month(self, batch_id):
        """Opening a batch shows the receipts of its month; reloads keep the
        range the user chose by hand."""
        self._candidate_range_batch_id = batch_id
        period = getattr(self, "_batch_periods", {}).get(int(batch_id))
        if not period:
            return
        start = QDate(period[0], period[1], 1)
        controls = (
            self.candidate_date_filter,
            self.candidate_date_from,
            self.candidate_date_to,
        )
        for control in controls:
            control.blockSignals(True)
        try:
            self.candidate_date_filter.setCurrentIndex(
                self.candidate_date_filter.findData("CUSTOM")
            )
            self.candidate_date_from.setDate(start)
            self.candidate_date_to.setDate(start.addMonths(1).addDays(-1))
        finally:
            for control in controls:
                control.blockSignals(False)
        for control in (
            self.candidate_date_from,
            self.candidate_date_separator,
            self.candidate_date_to,
        ):
            control.setVisible(True)

    def _candidate_custom_date_changed(self, _date=None):
        if self.candidate_date_filter.currentData() == "CUSTOM":
            self._candidate_filter_changed()

    def _start_monthly_worker(self, operation, on_success, on_error):
        worker = MonthlyBatchWorker(operation, self)
        self._monthly_workers.add(worker)
        worker.succeeded.connect(on_success)
        worker.failed.connect(on_error)

        def release():
            self._monthly_workers.discard(worker)
            worker.deleteLater()

        worker.finished.connect(release)
        worker.start()
        return worker

    def _set_patients_loading(self, loading: bool, text="Cargando pacientes…"):
        self._patients_loading = loading
        self._update_patient_actions()
        self.patients_loading_label.setText(text)
        self.patients_loading_label.setVisible(loading)
        if loading:
            self.add_receipt_button.setEnabled(False)
            self.add_all_receipts_button.setEnabled(False)
            self.search_candidates_button.setEnabled(False)
        else:
            selectable = bool(
                self.current_batch
                and app.monthly_ars_is_selectable(self.current_batch.get("ars"))
            )
            self.search_candidates_button.setEnabled(
                self._is_current_batch_editable() and selectable
            )

    def _update_candidate_results(self):
        count = len(self.available_receipts)
        total = sum(
            float(row.get("total_snapshot") or row.get("total") or 0)
            for row in self.available_receipts
        )
        self.candidate_results_label.setText(
            f"{count} recibo(s) disponible(s) · RD$ {total:,.2f}"
        )
        self.add_all_receipts_button.setText(f"Agregar todo ({count})")

    def _load_candidates_async(self):
        if not self.current_batch_id or not self.current_batch:
            return
        if not app.monthly_ars_is_selectable(self.current_batch.get("ars")):
            self.available_receipts = []
            self._update_candidate_results()
            self.candidate_date_label.setText(
                "Esta carga inicial no incluye SENASA SUBSIDIADO."
            )
            self.add_receipt_button.setEnabled(False)
            self.add_all_receipts_button.setEnabled(False)
            self.search_candidates_button.setEnabled(False)
            return
        try:
            date_from, date_to = self._candidate_date_bounds()
        except ValueError as exc:
            QMessageBox.warning(self, "Filtro de fechas", str(exc))
            return
        batch_id = int(self.current_batch_id)
        batch = dict(self.current_batch)
        self._batch_load_token += 1
        token = self._batch_load_token
        self._set_patients_loading(True, "Actualizando pacientes disponibles…")

        def completed(rows):
            if token != self._batch_load_token or batch_id != self.current_batch_id:
                return
            self.available_receipts = rows or []
            self._set_patients_loading(False)
            self._update_candidate_results()
            self.patients_loading_label.setText(
                f"{len(self.available_receipts)} recibo(s) encontrado(s)."
                if self.available_receipts
                else "No se encontraron recibos de esta ARS dentro del rango seleccionado."
            )
            self.patients_loading_label.setVisible(True)
            self.add_receipt_button.setEnabled(
                self._is_current_batch_editable() and bool(self.available_receipts)
            )
            self.add_all_receipts_button.setEnabled(
                self._is_current_batch_editable() and bool(self.available_receipts)
            )

        def failed(message):
            if token != self._batch_load_token:
                return
            self._set_patients_loading(False)
            self.patients_loading_label.setText(
                "No se pudieron consultar los recibos guardados. Intenta nuevamente."
            )
            self.patients_loading_label.setVisible(True)
            app.write_runtime_log(f"Candidatos históricos de Listados ARS: {message}")
            QMessageBox.warning(
                self, "Buscar pacientes",
                "No se pudieron consultar los recibos guardados. Intenta nuevamente.",
            )

        self._start_monthly_worker(
            lambda: app.obtener_candidatos_listado_ars(
                batch_id,
                date_from=date_from,
                date_to=date_to,
                batch=batch,
            ),
            completed,
            failed,
        )

    def _apply_batch_workspace(self, workspace):
        if not workspace:
            self._reset_configuration_form()
            return
        batch = workspace["batch"]
        if int(batch["id"]) != int(self.current_batch_id or 0):
            return
        self.current_batch = batch
        self.current_receipts = workspace["receipts"]
        self.available_receipts = workspace["available"]
        self.steps.setEnabled(True)
        self._set_configuration(batch)
        self._fill_patients(self.current_receipts)
        total = sum(
            float(item.get("total_snapshot") or 0)
            for item in self.current_receipts
        )
        month_name = app.CreateMonthlyBatchDialog.MONTHS[
            int(batch["period_month"]) - 1
        ]
        self.navigator_summary.setText(
            f"<b>{batch.get('ars_display_name') or batch['ars']}</b><br>"
            f"{month_name} {batch['period_year']} · "
            f"Versión {batch['version']}<br>"
            f"{len(self.current_receipts)} pacientes · RD$ {total:,.2f}"
        )
        row = self.batches.currentRow()
        if row >= 0 and self.batches.item(row, 3):
            self.batches.item(row, 3).setText(str(len(self.current_receipts)))
        editable = self._is_current_batch_editable()
        selectable = app.monthly_ars_is_selectable(batch.get("ars"))
        for widget in self._configuration_widgets():
            widget.setEnabled(editable)
        for widget in (
            self.edit_patient_button, self.add_receipt_button,
            self.add_all_receipts_button,
            self.remove_receipt_button,
        ):
            widget.setEnabled(editable)
        self.edit_batch_button.setEnabled(editable)
        self.delete_batch_button.setEnabled(editable)
        self.add_receipt_button.setEnabled(
            editable and selectable and bool(self.available_receipts)
        )
        self.add_all_receipts_button.setEnabled(
            editable and selectable and bool(self.available_receipts)
        )
        if not selectable:
            self.available_receipts = []
            self.candidate_date_label.setText(
                "Esta carga inicial no incluye SENASA SUBSIDIADO."
            )
        self._update_candidate_results()
        self._update_configuration_save_state()
        self.refresh_export_status(batch, self.current_receipts)
        self._set_patients_loading(False)

    def load_selected_batch(self):
        row = self.batches.currentRow()
        if row < 0 or not self.batches.item(row, 0):
            self._reset_configuration_form()
            return
        batch_id = int(self.batches.item(row, 0).text())
        if batch_id != getattr(self, "_candidate_range_batch_id", None):
            self._set_candidate_range_to_batch_month(batch_id)
        self.current_batch_id = batch_id
        self.current_batch = None
        self.current_receipts = []
        self.available_receipts = []
        self.steps.setEnabled(False)
        self.edit_batch_button.setEnabled(False)
        self.delete_batch_button.setEnabled(False)
        try:
            date_from, date_to = self._candidate_date_bounds()
        except ValueError as exc:
            QMessageBox.warning(self, "Filtro de fechas", str(exc))
            return
        self._batch_load_token += 1
        token = self._batch_load_token
        self._set_patients_loading(True)

        def completed(workspace):
            if token != self._batch_load_token or batch_id != self.current_batch_id:
                return
            self._apply_batch_workspace(workspace)

        def failed(message):
            if token != self._batch_load_token:
                return
            self._set_patients_loading(False)
            self._reset_configuration_form()
            QMessageBox.critical(self, "Cargar expediente", message)

        self._start_monthly_worker(
            lambda: app.load_monthly_batch_workspace(
                batch_id, date_from=date_from, date_to=date_to
            ),
            completed,
            failed,
        )

    def save_configuration(self, _checked=False, *, silent=False):
        if not self._is_current_batch_editable():
            return False
        if not (
            self.invoice_date.date().isValid()
            and self.ars_display_name.text().strip()
        ):
            self._update_configuration_save_state()
            return False
        try:
            app.update_monthly_batch_configuration(
                self.current_batch_id,
                self._configuration_values(),
                self.current_user,
                save_as_profile=self.save_profile.isChecked(),
            )
            self.current_batch = app.get_monthly_billing_batch(self.current_batch_id)
            self.configuration_status.setText(
                "✓ Datos guardados. La relación y la factura global usarán esta información."
            )
            app.set_label_tone(self.configuration_status, "success")
            if not silent:
                app.FloatingToast("Datos del envío guardados", self).show()
                self.load_batches(self.current_batch_id)
            else:
                self.refresh_export_status()
            return True
        except Exception as exc:
            if silent:
                QMessageBox.critical(self, "Guardar datos del envío", str(exc))
            else:
                QMessageBox.critical(self, "Guardar datos del envío", str(exc))
            return False

    def create_batch(self):
        dialog = app.CreateMonthlyBatchDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        if not dialog.ars.currentText().strip():
            QMessageBox.warning(
                self, "ARS requerida",
                "Primero registra al menos una ARS en Gestión ARS.",
            )
            return
        try:
            batch_id = app.create_monthly_billing_batch(
                user=self.current_user, **dialog.values()
            )
            self.load_batches(batch_id)
            self.steps.setCurrentIndex(0)
            app.FloatingToast(
                "Expediente creado; completa ahora los datos fiscales",
                self,
            ).show()
        except Exception as exc:
            QMessageBox.critical(self, "Crear expediente", str(exc))

    def edit_current_batch(self):
        if not self._is_current_batch_editable():
            return
        self.steps.setCurrentIndex(0)
        self.invoice_date.setFocus(Qt.OtherFocusReason)
        self.configuration_status.setText(
            "Editando expediente pendiente. Guarda los cambios para aplicarlos."
        )
        app.set_label_tone(self.configuration_status, "info")

    def delete_current_batch(self):
        if not self._is_current_batch_editable():
            return
        batch_id = int(self.current_batch_id)
        batch = dict(self.current_batch)
        ars_name = batch.get("ars_display_name") or batch.get("ars") or "ARS"
        month_name = app.CreateMonthlyBatchDialog.MONTHS[
            int(batch.get("period_month") or 1) - 1
        ]
        answer = QMessageBox.question(
            self,
            "Eliminar expediente pendiente",
            f"Se eliminará el expediente {ars_name} de {month_name} "
            f"{batch.get('period_year')} y sus {len(self.current_receipts)} "
            "asignaciones. Los recibos originales no se eliminarán.\n\n"
            "¿Deseas continuar?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._batch_load_token += 1
        self.edit_batch_button.setEnabled(False)
        self.delete_batch_button.setEnabled(False)
        self._set_patients_loading(True, "Eliminando expediente pendiente…")

        def completed(_result):
            self._set_patients_loading(False)
            self._reset_configuration_form()
            self.load_batches()
            app.FloatingToast("Expediente pendiente eliminado", self).show()

        def failed(message):
            self._set_patients_loading(False)
            editable = self._is_current_batch_editable()
            self.edit_batch_button.setEnabled(editable)
            self.delete_batch_button.setEnabled(editable)
            QMessageBox.critical(self, "Eliminar expediente", message)

        self._start_monthly_worker(
            lambda: app.delete_monthly_billing_batch(batch_id, self.current_user),
            completed,
            failed,
        )

    def _selected_receipts(self):
        if not self.current_batch_id:
            return []
        keys = {
            self.patients.item(index.row(), 0).text()
            for index in self.patients.selectionModel().selectedRows()
            if not self.patients.isRowHidden(index.row())
            and self.patients.item(index.row(), 0) is not None
        }
        return [
            receipt
            for receipt in self.current_receipts
            if monthly_batch_candidate_key(receipt) in keys
        ]

    def _selected_receipt(self):
        selected = self._selected_receipts()
        return selected[0] if len(selected) == 1 else None

    def edit_selected_patient(self, _index=None):
        if not self._is_current_batch_editable() or self._patients_loading:
            return
        receipt = self._selected_receipt()
        if not receipt:
            app.FloatingToast("Selecciona un paciente", self, is_error=True).show()
            return
        if not receipt.get("recibo_id"):
            app.FloatingToast(
                "Esta atención está POR REVISAR; se completará al facturarla.",
                self,
            ).show()
            return
        dialog = MonthlyReceiptEditorDialog(receipt, self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        self._run_receipt_corrections(
            [receipt],
            lambda _receipt: values,
            busy_text="Guardando corrección…",
            title="Corregir datos",
            saved_text=lambda count: "Corrección guardada en el expediente",
        )

    def change_selected_document_type(self, kind):
        """Change only the identification type of every selected patient."""
        from monthly_document_type_bulk import (
            document_type_correction_values,
            receipts_needing_document_type,
        )

        if not self._is_current_batch_editable() or self._patients_loading:
            return
        selected = self._selected_receipts()
        receipts = receipts_needing_document_type(selected, kind)
        if not receipts:
            app.FloatingToast(
                f"Los seleccionados ya usan {kind} o están POR REVISAR", self
            ).show()
            return
        skipped = len(selected) - len(receipts)
        note = (
            f"\n\n{skipped} seleccionado(s) se omitirán: ya usan {kind} "
            "o todavía no tienen recibo."
            if skipped
            else ""
        )
        answer = QMessageBox.question(
            self,
            "Cambiar tipo de identificación",
            f"Se cambiará el tipo de identificación a {kind} en "
            f"{len(receipts)} paciente(s).\n\nEl número no cambia; solo cambia "
            "cómo se identifica en el listado. La corrección queda registrada "
            f"en cada recibo.{note}\n\n¿Deseas continuar?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._run_receipt_corrections(
            receipts,
            lambda receipt: document_type_correction_values(receipt, kind),
            busy_text=f"Cambiando a {kind}…",
            title="Cambiar tipo de identificación",
            saved_text=lambda count: f"{count} paciente(s) ahora usan {kind}",
        )

    def _run_receipt_corrections(
        self, receipts, values_for, *, busy_text, title, saved_text
    ):
        """Save corrections and reload the batch without freezing the window."""
        from monthly_document_type_bulk import failure_report, save_corrections

        try:
            date_from, date_to = self._candidate_date_bounds()
        except ValueError as exc:
            QMessageBox.warning(self, "Filtro de fechas", str(exc))
            return
        batch_id = int(self.current_batch_id)
        user = self.current_user
        view = self._patient_view_state()
        self._batch_load_token += 1
        token = self._batch_load_token
        self._set_patients_loading(True, busy_text)
        many = len(receipts) > 1

        def update(receipt_id, **values):
            app.update_monthly_batch_receipt_export_data(
                batch_id, receipt_id, user=user, **values
            )

        def progress(position, total):
            if many:
                self.correction_progress.emit(f"{busy_text} {position} de {total}")

        def operation():
            started = perf_counter()
            saved, failures = save_corrections(receipts, values_for, update, progress)
            # Measured so a slow bulk change in the field shows up in the log.
            logging.getLogger("hospital.billing.monthly").info(
                "MONTHLY_CORRECTIONS_SAVED count=%s saved=%s failed=%s elapsed_ms=%.0f",
                len(receipts),
                len(saved),
                len(failures),
                (perf_counter() - started) * 1000.0,
            )
            workspace = app.load_monthly_batch_workspace(
                batch_id, date_from=date_from, date_to=date_to
            )
            return saved, failures, workspace

        def completed(result):
            saved, failures, workspace = result
            if token == self._batch_load_token and batch_id == self.current_batch_id:
                self._apply_batch_workspace(workspace)
                self._restore_patient_view(view)
            if saved:
                refresh_admission = getattr(
                    self.window(), "_refresh_admission_billing_views", None
                )
                if callable(refresh_admission):
                    refresh_admission()
                app.FloatingToast(saved_text(len(saved)), self).show()
            if failures:
                heading = (
                    f"No se pudo corregir {len(failures)} de {len(receipts)} "
                    "paciente(s):\n\n"
                    if many
                    else ""
                )
                QMessageBox.critical(
                    self,
                    title,
                    heading + (failure_report(failures) if many else failures[0][1]),
                )

        def failed(message):
            if token == self._batch_load_token:
                self._set_patients_loading(False)
            QMessageBox.critical(self, title, message)
            # Receipts saved before the error are already in the database.
            self.load_selected_batch()

        self._start_monthly_worker(operation, completed, failed)

    def _patient_view_state(self):
        keys = {
            self.patients.item(index.row(), 0).text()
            for index in self.patients.selectionModel().selectedRows()
            if self.patients.item(index.row(), 0) is not None
        }
        return keys, self.patients.verticalScrollBar().value()

    def _restore_patient_view(self, view):
        """Keep the user's place in a long list after a correction reloads it."""
        keys, scroll = view
        selection = self.patients.selectionModel()
        flags = (
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows
        )
        self.patients.clearSelection()
        for row in range(self.patients.rowCount()):
            item = self.patients.item(row, 0)
            if item is not None and item.text() in keys:
                selection.select(self.patients.model().index(row, 0), flags)
        self.patients.verticalScrollBar().setValue(scroll)

    def remove_selected_receipt(self):
        receipts = self._selected_receipts()
        if (
            not receipts
            or not self._is_current_batch_editable()
            or self._patients_loading
        ):
            return
        count = len(receipts)
        reason, accepted = QInputDialog.getText(
            self,
            f"Retirar {count} paciente(s) del expediente",
            "Solo se retirarán del listado de esta ARS; los recibos y datos "
            "del historial se conservarán.\nMotivo del retiro (quedará registrado):",
        )
        if not accepted:
            return
        reason = reason.strip()
        if not reason:
            QMessageBox.warning(
                self, "Retirar pacientes", "Indica el motivo del retiro."
            )
            return
        try:
            date_from, date_to = self._candidate_date_bounds()
        except ValueError as exc:
            QMessageBox.warning(self, "Filtro de fechas", str(exc))
            return
        batch_id = int(self.current_batch_id)
        self._batch_load_token += 1
        token = self._batch_load_token
        self._set_patients_loading(True, f"Retirando {count} paciente(s)…")

        def operation():
            app.remove_selected_entries_from_monthly_batch(
                batch_id, receipts, self.current_user, reason
            )
            return app.load_monthly_batch_workspace(
                batch_id, date_from=date_from, date_to=date_to
            )

        def completed(workspace):
            if token == self._batch_load_token and batch_id == self.current_batch_id:
                self._apply_batch_workspace(workspace)
                app.FloatingToast(
                    f"{count} paciente(s) retirado(s) del expediente", self
                ).show()

        def failed(message):
            if token == self._batch_load_token:
                self._set_patients_loading(False)
                QMessageBox.critical(self, "Retirar pacientes", message)

        self._start_monthly_worker(operation, completed, failed)

    def add_all_available_receipts(self):
        if not self.available_receipts:
            app.FloatingToast("No hay pacientes elegibles en el filtro actual", self).show()
            return
        count = len(self.available_receipts)
        total = sum(
            float(row.get("total_snapshot") or 0)
            for row in self.available_receipts
        )
        answer = QMessageBox.question(
            self,
            "Agregar todo",
            f"Se agregarán hasta {count} paciente(s) elegibles por "
            f"RD$ {total:,.2f}.\n\n"
            "Omitidos detectados: 0. Al confirmar se revalidarán ARS, rango, "
            "estado, eliminación y duplicados; cualquier cambio se omitirá. "
            "¿Deseas continuar?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            date_from, date_to = self._candidate_date_bounds()
        except Exception as exc:
            QMessageBox.critical(self, "Agregar todo", str(exc))
            return
        receipt_ids = sorted({
            int(row["recibo_id"])
            for row in self.available_receipts
            if row.get("recibo_id") is not None
        })
        batch_id = int(self.current_batch_id)
        self._batch_load_token += 1
        token = self._batch_load_token
        self._set_patients_loading(True, f"Agregando hasta {len(receipt_ids)} paciente(s)…")

        def operation():
            summary = app.add_all_receipts_to_monthly_batch(
                batch_id,
                receipt_ids,
                self.current_user,
                date_from=date_from,
                date_to=date_to,
            )
            workspace = app.load_monthly_batch_workspace(
                batch_id, date_from=date_from, date_to=date_to
            )
            return summary, workspace

        def completed(result):
            summary, workspace = result
            if token != self._batch_load_token or batch_id != self.current_batch_id:
                return
            self._apply_batch_workspace(workspace)
            added = int((summary or {}).get("added") or 0)
            omitted = int((summary or {}).get("omitted") or 0)
            QMessageBox.information(
                self,
                "Agregar todo",
                f"Agregados: {added}\nOmitidos por dejar de ser elegibles: {omitted}",
            )

        def failed(message):
            if token == self._batch_load_token:
                self._set_patients_loading(False)
                enabled = self._is_current_batch_editable() and bool(self.available_receipts)
                self.add_receipt_button.setEnabled(enabled)
                self.add_all_receipts_button.setEnabled(enabled)
            QMessageBox.critical(self, "Agregar todo", message)

        self._start_monthly_worker(operation, completed, failed)

    def add_available_receipt(self):
        if not self.available_receipts:
            app.FloatingToast(
                "No hay recibos guardados disponibles para esta ARS y rango",
                self,
            ).show()
            return
        dialog = MonthlyBatchCandidateSelectionDialog(self.available_receipts, self)
        result = dialog.exec()
        for candidate in self.available_receipts:
            if candidate.get("recibo_id") in dialog.confirmed_receipt_ids:
                candidate["estado_facturacion"] = app.BILLING_INVOICED
        if result != QDialog.Accepted:
            return
        try:
            candidate_keys = dialog.selected_keys_in_source_order()
            if not candidate_keys:
                app.FloatingToast("Selecciona al menos un paciente", self, is_error=True).show()
                return
            date_from, date_to = self._candidate_date_bounds()
        except Exception as exc:
            QMessageBox.critical(self, "Añadir pacientes", str(exc))
            return
        batch_id = int(self.current_batch_id)
        self._batch_load_token += 1
        token = self._batch_load_token
        self._set_patients_loading(
            True, f"Añadiendo {len(candidate_keys)} paciente(s)…"
        )

        def operation():
            receipt_ids = [
                int(key.split(":", 1)[1])
                for key in candidate_keys if key.startswith("R:")
            ]
            admission_keys = [
                key for key in candidate_keys if key.startswith("A:")
            ]
            summary = {"added": 0, "omitted": 0}
            if receipt_ids:
                receipt_summary = app.add_receipts_to_monthly_batch(
                    batch_id, receipt_ids, self.current_user,
                    date_from=date_from, date_to=date_to,
                    skip_ineligible=True, return_summary=True,
                )
                summary["added"] += int(receipt_summary.get("added") or 0)
                summary["omitted"] += int(receipt_summary.get("omitted") or 0)
            if admission_keys:
                admission_summary = app.add_admission_candidates_to_monthly_batch(
                    batch_id, admission_keys, self.current_user,
                    date_from=date_from, date_to=date_to,
                    skip_ineligible=True, return_summary=True,
                )
                summary["added"] += int(admission_summary.get("added") or 0)
                summary["omitted"] += int(admission_summary.get("omitted") or 0)
            workspace = app.load_monthly_batch_workspace(
                batch_id, date_from=date_from, date_to=date_to
            )
            return summary, workspace

        def completed(result):
            summary, workspace = result
            if token == self._batch_load_token and batch_id == self.current_batch_id:
                self._apply_batch_workspace(workspace)
                QMessageBox.information(
                    self,
                    "Añadir pacientes",
                    "Agregados: {added}\n"
                    "Omitidos por dejar de ser elegibles: {omitted}".format(
                        added=int(summary.get("added") or 0),
                        omitted=int(summary.get("omitted") or 0),
                    ),
                )

        def failed(message):
            if token == self._batch_load_token:
                self._set_patients_loading(False)
                self.add_receipt_button.setEnabled(
                    self._is_current_batch_editable()
                    and bool(self.available_receipts)
                )
                self.add_all_receipts_button.setEnabled(
                    self._is_current_batch_editable()
                    and bool(self.available_receipts)
                )
            QMessageBox.critical(self, "Añadir pacientes", message)

        self._start_monthly_worker(operation, completed, failed)

    def refresh_export_status(self, batch=None, receipts=None):
        if not self.current_batch_id:
            self.export_button.setEnabled(False)
            self.open_export_button.setEnabled(False)
            self.confirm_sent_button.setEnabled(False)
            return
        batch = batch or app.get_monthly_billing_batch(self.current_batch_id)
        receipts = (
            receipts
            if receipts is not None
            else app.list_monthly_batch_receipts(self.current_batch_id)
        )
        problems = validate_export_payload(batch, receipts)
        total = sum(float(row.get("total_snapshot") or 0) for row in receipts)
        self.export_summary.setText(
            f"<b>{batch.get('ars_display_name') or batch['ars']}</b> · "
            f"{len(receipts)} pacientes · RD$ {total:,.2f}<br>"
            "Se generarán: <b>Relación Emergencias</b> + <b>Factura Global</b>."
        )
        if problems:
            shown = problems[:12]
            extra = len(problems) - len(shown)
            text = "<b>Antes de emitir, corrige:</b><br>• " + "<br>• ".join(shown)
            if extra > 0:
                text += f"<br>• …y {extra} observaciones adicionales."
            self.export_checklist.setText(text)
            app.set_label_tone(self.export_checklist, "danger")
        else:
            self.export_checklist.setText(
                "✓ Expediente completo. Todos los pacientes tienen documento, "
                "fecha, autorización y valor; los datos fiscales están listos."
            )
            app.set_label_tone(self.export_checklist, "success")
        self.export_button.setEnabled(
            app.batch_is_editable(batch) and bool(receipts)
        )
        last_path = str(batch.get("last_export_path") or "")
        self.open_export_button.setEnabled(bool(last_path and os.path.isfile(last_path)))
        self.confirm_sent_button.setEnabled(
            app.batch_is_editable(batch)
            and bool(receipts)
            and not problems
            and bool(last_path and os.path.isfile(last_path))
        )

    def export_workbook(self):
        if not self.current_batch_id:
            return
        if not self.save_configuration(silent=True):
            return
        batch = app.get_monthly_billing_batch(self.current_batch_id)
        receipts = app.list_monthly_batch_receipts(self.current_batch_id)
        problems = validate_export_payload(batch, receipts)
        if problems:
            self.refresh_export_status()
            answer = QMessageBox.question(
                self,
                "Exportar borrador",
                "El expediente todavía tiene datos pendientes:\n\n"
                + "\n".join(f"• {item}" for item in problems[:12])
                + "\n\n¿Deseas generar un Excel de borrador?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        default_name = safe_export_filename(
            batch["ars"],
            int(batch["period_year"]),
            int(batch["period_month"]),
        )
        default_path = os.path.join(app.REPORTS_DIR, default_name)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Guardar relación y factura global",
            default_path,
            "Libro de Excel (*.xlsx)",
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            create_private_ars_workbook(
                path,
                batch,
                receipts,
                logo_path=app.LOGO_PATH,
                allow_incomplete=bool(problems),
            )
            app.record_monthly_batch_export(
                self.current_batch_id, path, self.current_user
            )
            self.load_batches(self.current_batch_id)
            self.steps.setCurrentIndex(2)
            QMessageBox.information(
                self,
                "Expediente generado",
                "Se creó correctamente el Excel con:\n"
                "• Relación Emergencias\n"
                "• Factura Global\n\n"
                "El expediente continúa PENDIENTE hasta pulsar "
                "«Confirmar como enviado».\n\n"
                f"{path}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Generar Excel", str(exc))

    def confirm_current_batch_sent(self):
        if not self.current_batch_id:
            return
        batch = app.get_monthly_billing_batch(self.current_batch_id)
        receipts = app.list_monthly_batch_receipts(self.current_batch_id)
        if not batch or not app.batch_is_editable(batch):
            QMessageBox.warning(
                self, "Confirmar como enviado",
                "Este expediente ya no está pendiente.",
            )
            return
        month_name = app.CreateMonthlyBatchDialog.MONTHS[int(batch["period_month"]) - 1]
        total = sum(float(row.get("total_snapshot") or 0) for row in receipts)
        answer = QMessageBox.warning(
            self,
            "Confirmar como enviado",
            f"ARS: {batch.get('ars_display_name') or batch['ars']}\n"
            f"Período: {month_name} {batch['period_year']}\n"
            f"Registros: {len(receipts)}\n"
            f"Total: RD$ {total:,.2f}\n\n"
            f"NCF: {batch.get('ncf') or 'PENDIENTE'}\n"
            f"Número de factura: {batch.get('invoice_number') or 'PENDIENTE'}\n\n"
            "Puedes confirmar aunque hayas editado el Excel generado.\n"
            "Los cambios hechos en Excel no se importan al sistema. Se marcarán "
            "como enviados los pacientes y los importes de este expediente.\n\n"
            "Esta confirmación congela la cantidad, el total y los datos fiscales.\n"
            "Al confirmar, el expediente quedará bloqueado y no podrá "
            "editarse, eliminarse, añadir ni retirar recibos desde esta pantalla.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            app.confirm_monthly_batch_sent(self.current_batch_id, self.current_user)
            self.load_batches(self.current_batch_id)
            self.section_tabs.setCurrentIndex(1)
            app.FloatingToast("Expediente confirmado como ENVIADO", self).show()
        except Exception as exc:
            QMessageBox.critical(self, "Confirmar como enviado", str(exc))

    def open_last_export(self):
        if not self.current_batch_id:
            return
        batch = app.get_monthly_billing_batch(self.current_batch_id)
        path = str(batch.get("last_export_path") or "")
        if not path or not os.path.isfile(path):
            QMessageBox.warning(
                self, "Archivo no disponible",
                "El último Excel ya no está en su ubicación original.",
            )
            return
        try:
            os.startfile(path)
        except OSError as exc:
            QMessageBox.critical(self, "Abrir Excel", str(exc))
