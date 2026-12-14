"""Reportes: the reports and dashboard dialog and its background workers.

Moved out of CALCULOS_QT.py unchanged in behaviour. The dialog still uses the
report queries, charts, widgets and helpers that live in CALCULOS_QT and
reaches them as ``app.<name>``: CALCULOS_QT binds its own module object with
``bind_application`` before it imports these names. The dialog cannot simply
``import CALCULOS_QT``: the executable runs that file as ``__main__``, so the
import would load a second copy with its own connection pool and state. Going
through the module object also keeps tests that patch ``CALCULOS_QT.<name>``
effective here.
"""

import copy
import json
import os
import shutil
import traceback
from datetime import datetime
from types import ModuleType

from PySide6.QtCore import QDate, Qt, QThread, Signal, Slot  # type: ignore
from PySide6.QtGui import QAction, QColor  # type: ignore
from PySide6.QtWidgets import (  # type: ignore
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from admin_workspace_design import (
    AdminSplit,
    RecordInspector,
    admin_heading,
    admin_label,
    admin_styles,
    admin_table,
    fit_admin_dialog,
    selected_table_row,
)
import service_area
from historical_documents import normalize_report_record
from report_documents import (
    ReportDocumentError,
    ReportSnapshotMissingError,
    export_report_snapshot_xlsx,
    load_current_report_snapshot,
    load_latest_report_snapshot,
    render_report_snapshot_pdf,
)
from report_engine import (
    ANALYSIS_OPTIONS,
    DATE_BASIS_LABELS,
    ReportHTMLRenderer,
    analysis_definition,
    export_panel_xlsx,
)

# The running CALCULOS_QT module; set by bind_application before any use.
app: ModuleType | None = None


def bind_application(module: ModuleType) -> None:
    """Give this module the CALCULOS_QT module whose helpers it calls."""
    global app
    app = module


class LegacyReportsDialog(QDialog):
    def __init__(self, current_user: dict, parent=None):
        super().__init__(parent)
        self.current_user = current_user
        self._report_document_worker = None
        self._report_document_export_worker = None
        self.setWindowTitle("Reportes y Estadísticas")
        self.setMinimumSize(1100, 750)
        lay = QVBoxLayout(self)

        config_box = QGroupBox("Generar reporte")
        cfg = QGridLayout(config_box) 
        
        self.report_type = QComboBox()
        self.report_type.addItems(["Diario", "Semanal", "Mensual", "Anual"])
        self.report_type.addItem("Período personalizado")
        
        self.date_from = QDateEdit(); self.date_from.setCalendarPopup(True); self.date_from.setDisplayFormat("dd-MM-yyyy"); self.date_from.setDate(QDate.currentDate())
        self.date_to = QDateEdit(); self.date_to.setCalendarPopup(True); self.date_to.setDisplayFormat("dd-MM-yyyy"); self.date_to.setDate(QDate.currentDate())
        self.date_to.dateChanged.connect(self._on_date_to_changed)
        
        self.ars_filter = QComboBox()
        self.ars_filter.addItem("Todas las ARS")
        self.ars_filter.addItems(app.ars_list())
        
        self.user_filter = QComboBox()
        self.user_filter.addItem("Todos los Usuarios")
        self.user_filter.addItems(app.list_usernames())
        
        self.btn_generate = QPushButton("Generar reporte")
        self.btn_generate.setMinimumHeight(40)
        
        self.date_from.dateChanged.connect(self._on_date_from_changed)
        
        cfg.addWidget(QLabel("Tipo de Reporte:"), 0, 0)
        cfg.addWidget(self.report_type, 0, 1)
        
        cfg.addWidget(QLabel("Filtro ARS:"), 1, 0)
        cfg.addWidget(self.ars_filter, 1, 1)
        cfg.addWidget(QLabel("Filtro Usuario:"), 1, 2)
        cfg.addWidget(self.user_filter, 1, 3)
        
        cfg.addWidget(QLabel("Desde la fecha:"), 2, 0)
        cfg.addWidget(self.date_from, 2, 1)
        cfg.addWidget(QLabel("Hasta la fecha:"), 2, 2)
        cfg.addWidget(self.date_to, 2, 3)
        cfg.addWidget(self.date_to, 2, 3)
        
        cfg.addWidget(self.btn_generate, 3, 0, 1, 4)
        lay.addWidget(config_box)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍 Buscar reporte...")
        self.search_edit.textChanged.connect(lambda t: app.filter_table_widget(self.table, t))
        lay.addWidget(self.search_edit)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(["Tipo", "Desde", "Hasta", "Generado en la fecha", "Por", "Archivo", "JSON", "ID", "Tabla"])
        self.table.setColumnHidden(6, True)
        self.table.setColumnHidden(7, True)
        self.table.setColumnHidden(8, True)
        
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 180)
        self.table.setColumnWidth(1, 100)
        self.table.setColumnWidth(2, 100)
        self.table.setColumnWidth(3, 150)
        self.table.setColumnWidth(4, 150)
        
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        
        self.table.itemDoubleClicked.connect(self.open_selected)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)

        lay.addWidget(self.table, 1)

        btnrow = QHBoxLayout()
        self.btn_open = QPushButton("Abrir archivo PDF")
        self.btn_export_xlsx = QPushButton("Exportar Excel")
        self.btn_delete = QPushButton("Eliminar reporte")
        self.btn_close = QPushButton("Cerrar")
        btnrow.addWidget(self.btn_open)
        btnrow.addWidget(self.btn_export_xlsx)
        btnrow.addWidget(self.btn_delete)
        btnrow.addStretch(1)
        btnrow.addWidget(self.btn_close)
        lay.addLayout(btnrow)

        self.report_type.currentTextChanged.connect(self.sync_dates_for_type)
        self.btn_generate.clicked.connect(self.generate_selected_report)
        self.btn_open.clicked.connect(self.open_selected)
        self.btn_export_xlsx.clicked.connect(self.export_selected_report_xlsx)
        self.btn_delete.clicked.connect(self.delete_selected_report)
        self.btn_close.clicked.connect(self.close)

        app.set_button_role(self.btn_generate, 'report')
        app.set_button_role(self.btn_open, 'report')
        app.set_button_role(self.btn_export_xlsx, 'success')
        app.set_button_role(self.btn_delete, 'danger')
        app.set_button_role(self.btn_close, 'neutral')

        self.load_rows()

    def _on_date_from_changed(self, new_date):
        if self.report_type.currentText() == "Diario":
            self.date_to.setDate(new_date)
        # Auto-switch to "Período personalizado" when date is manually changed
        if self.report_type.currentText() != "Período personalizado":
            self.report_type.setCurrentText("Período personalizado")

    def _on_date_to_changed(self, new_date):
        # Auto-switch to "Período personalizado" when date is manually changed
        if self.report_type.currentText() != "Período personalizado":
            self.report_type.setCurrentText("Período personalizado")

    def sync_dates_for_type(self, report_type: str):
        today = QDate.currentDate()
        self.date_from.blockSignals(True)
        self.date_to.blockSignals(True)
        self.date_from.setEnabled(True)
        
        if report_type == "Diario":
            self.date_from.setDate(today)
            self.date_to.setDate(today)
            self.date_to.setEnabled(False) 
        elif report_type == "Semanal":
            start = today.addDays(-(today.dayOfWeek() - 1))
            end = start.addDays(6)
            self.date_from.setDate(start)
            self.date_to.setDate(end)
            self.date_to.setEnabled(True)
        elif report_type == "Mensual":
            start = QDate(today.year(), today.month(), 1)
            end = start.addMonths(1).addDays(-1)
            self.date_from.setDate(start)
            self.date_to.setDate(end)
            self.date_to.setEnabled(True)
        elif report_type == "Anual":
            self.date_from.setDate(QDate(today.year(), 1, 1))
            self.date_to.setDate(QDate(today.year(), 12, 31))
            self.date_to.setEnabled(True)
        else:
            self.date_to.setEnabled(True)
            
        self.date_from.blockSignals(False)
        self.date_to.blockSignals(False)

    def generate_selected_report(self):
        report_type = self.report_type.currentText()
        ars_filter = self.ars_filter.currentText()
        user_filter = self.user_filter.currentText()

        start_date = self.date_from.date().toString("yyyy-MM-dd")
        end_date = self.date_to.date().toString("yyyy-MM-dd")
        if end_date < start_date:
            app.FloatingToast("Fechas inválidas", self, is_error=True).show()
            return
        try:
            user_id = self.current_user.get("user_id") or self.current_user.get("id")
            if report_type == "Diario": path = app.generate_daily_report_pdf(start_date, self.current_user['username'], None, ars_filter, user_filter, generated_by_user_id=user_id)
            else: path = app.generate_period_report_pdf(report_type, start_date, end_date, self.current_user['username'], None, ars_filter, user_filter, generated_by_user_id=user_id)
            if not path:
                QMessageBox.information(self, "Reportes", "No hay datos para ese período.")
                return
            self.load_rows()
            app.FloatingToast("✅ Reporte generado", self).show()
            if not app.open_file_path(path):
                QMessageBox.warning(self, "Reportes", f"El reporte se generó, pero no se pudo abrir automáticamente:\n{path}")
        except app.EmptyReportDatasetError as exc:
            QMessageBox.information(self, "Reportes", str(exc))
        except Exception as e:
            QMessageBox.critical(self, "Reportes", f"No se pudo generar el reporte:\n{e}")

    def load_rows(self):
        self.table.setRowCount(0)
        for raw_row in app.list_report_history():
            row = dict(raw_row or {})
            normalized = normalize_report_record(row)
            r = self.table.rowCount()
            self.table.insertRow(r)

            stored_path = row.get("filepath", "")
            display_path = app.stable_storage_path(app.REPORTS_DIR, stored_path) if stored_path else ""

            vals = [
                row.get("report_type", "Diario"), 
                row.get("start_date", ""), 
                row.get("end_date", ""), 
                row.get("generated_at", ""), 
                row.get("generated_by", ""), 
                display_path,
                row.get("totals_json", "{}"),
                row.get("record_id", ""),
                row.get("source_table", "")
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(str(val))
                if c == 7:
                    item.setData(Qt.UserRole, normalized.source_key)
                self.table.setItem(r, c, item)

        if self.table.rowCount() > 0:
            self.table.selectRow(0)

    def show_context_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        self.table.selectRow(row)

        menu = QMenu(self)
        a_open = QAction("📄 Abrir PDF", self)
        a_delete = QAction("❌ Eliminar reporte", self)

        a_open.triggered.connect(self.open_selected)
        a_delete.triggered.connect(self.delete_selected_report)

        source_item = self.table.item(row, 8)
        if source_item and source_item.text().strip() == "billing_shift_closures":
            a_delete.setText("Reporte de control protegido")
            a_delete.setEnabled(False)

        menu.addAction(a_open)
        menu.addSeparator()
        menu.addAction(a_delete)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def open_selected(self):
        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un reporte", self, is_error=True).show()
            return

        source_table, source_key_value, filename_hint = self._selected_report_reference(row)
        if self._report_document_worker and self._report_document_worker.isRunning():
            app.FloatingToast("El reporte se está preparando", self).show()
            return
        self.btn_open.setEnabled(False)
        self.btn_open.setText("Preparando reporte…")
        worker = app.ReportDocumentOpenWorker(
            source_table, source_key_value, filename_hint, self
        )
        self._report_document_worker = worker
        worker.ready.connect(self._report_document_open_ready)
        worker.failed.connect(self._report_document_open_failed)
        worker.finished.connect(self._report_document_open_finished)
        worker.start()

    def _selected_report_reference(self, row: int):
        stored_path = self.table.item(row, 5).text().strip()
        source_table = self.table.item(row, 8).text().strip()
        record_item = self.table.item(row, 7)
        source_key_value = (
            str(record_item.data(Qt.UserRole) or record_item.text()).strip()
            if record_item else ""
        )
        return source_table, source_key_value, os.path.basename(stored_path)

    @Slot(str)
    def _report_document_open_ready(self, path: str):
        try:
            preview = app.ComparisonPdfDialog(
                path,
                self,
                dialog_title="Reporte histórico",
                detail_text="Reporte guardado. Puede revisarlo, imprimirlo o guardar una copia.",
            )
            self._report_preview_dialog = preview
            preview.setAttribute(Qt.WA_DeleteOnClose)
            preview.setWindowModality(Qt.WindowModal)
            preview.show()
            preview.raise_()
            preview.activateWindow()
        except Exception as exc:
            QMessageBox.warning(
                self, "Reportes", f"No se pudo abrir el reporte:\n{exc}"
            )

    def _report_document_open_failed(self, message: str):
        QMessageBox.warning(self, "Reportes", str(message))

    def _report_document_open_finished(self):
        self.btn_open.setEnabled(True)
        self.btn_open.setText("Abrir PDF")
        worker = self._report_document_worker
        self._report_document_worker = None
        if worker is not None:
            worker.deleteLater()

    def export_selected_report_xlsx(self):
        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un reporte", self, is_error=True).show()
            return
        if (
            getattr(self, "_report_document_export_worker", None)
            and self._report_document_export_worker.isRunning()
        ):
            app.FloatingToast("La exportación histórica ya está en proceso", self).show()
            return
        source_table = self.table.item(row, 8).text().strip()
        record_item = self.table.item(row, 7)
        source_key_value = (
            str(record_item.data(Qt.UserRole) or record_item.text()).strip()
            if record_item else ""
        )
        default_name = f"reporte_historico_{source_key_value}.xlsx"
        destination, _ = QFileDialog.getSaveFileName(
            self, "Exportar reporte histórico a Excel", default_name, "Excel (*.xlsx)"
        )
        if not destination:
            return
        if not destination.lower().endswith(".xlsx"):
            destination += ".xlsx"
        button = self._historical_xlsx_button()
        button.setEnabled(False)
        button.setText("Exportando Excel…")
        worker = app.ReportDocumentExportWorker(
            source_table,
            source_key_value,
            destination,
            app.LOGO_PATH or "",
            self,
        )
        self._report_document_export_worker = worker
        worker.ready.connect(self._report_document_export_ready)
        worker.failed.connect(self._report_document_export_failed)
        worker.finished.connect(self._report_document_export_finished)
        worker.start()

    def _report_document_export_ready(self, _path: str):
        app.FloatingToast("Excel histórico exportado", self).show()

    def _report_document_export_failed(self, message: str):
        QMessageBox.warning(self, "Exportar Excel", str(message))

    def _report_document_export_finished(self):
        button = self._historical_xlsx_button()
        button.setEnabled(True)
        button.setText("Exportar Excel")
        worker = getattr(self, "_report_document_export_worker", None)
        self._report_document_export_worker = None
        if worker is not None:
            worker.deleteLater()

    def _historical_xlsx_button(self):
        """Return the history export action for legacy and modern report dialogs."""
        return (
            self.btn_history_xlsx
            if hasattr(self, "btn_history_xlsx")
            else self.btn_export_xlsx
        )

    def delete_selected_report(self):
        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un reporte para eliminar", self, is_error=True).show()
            return

        record_item = self.table.item(row, 7)
        source_item = self.table.item(row, 8)
        filepath_item = self.table.item(row, 5)

        record_id = int(record_item.text()) if record_item and record_item.text().strip() else 0
        source_table = source_item.text().strip() if source_item else ""
        filepath = filepath_item.text().strip() if filepath_item else ""
        report_type = self.table.item(row, 0).text() if self.table.item(row, 0) else "reporte"

        if source_table == "billing_shift_closures":
            QMessageBox.information(
                self,
                "Reporte protegido",
                "Los reportes automÃ¡ticos de cierre forman parte del control del turno "
                "y no pueden eliminarse desde la aplicaciÃ³n.",
            )
            return

        if not record_id or not source_table:
            QMessageBox.warning(self, "Reportes", "No se pudo identificar el reporte seleccionado.")
            return

        if not app.is_administrator(self.current_user):
            QMessageBox.information(
                self,
                "Reportes",
                "Solo un administrador puede eliminar reportes del historial.",
            )
            return

        confirm = QMessageBox.question(
            self,
            "Eliminar reporte",
            f"¿Seguro que deseas eliminar este reporte?\n\n{report_type}\n\n"
            "Esta acción ocultará el registro del historial. La instantánea estructurada se conserva para auditoría.",
            QMessageBox.Yes | QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return

        try:
            app.delete_report_record(
                source_table, record_id, filepath, actor=self.current_user
            )
            app.log_action(self.current_user["username"], "Eliminar reporte", f"{report_type} | {os.path.basename(filepath)}")
            app.FloatingToast("✅ Reporte eliminado", self).show()
            self.load_rows()
        except Exception as e:
            QMessageBox.critical(self, "Reportes", f"No se pudo eliminar el reporte:\n{e}")


class DashboardLoadWorker(QThread):
    """Carga agregaciones del panel sin bloquear el hilo de la interfaz."""

    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, parameters: tuple, parent=None):
        super().__init__(parent)
        self.parameters = parameters

    def run(self):
        try:
            self.loaded.emit(app.get_dashboard_statistics(*self.parameters))
        except Exception as exc:
            technical = app._sanitize_audit_details(
                f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            )
            self.failed.emit(technical)


class DashboardExportWorker(QThread):
    """Genera Excel o PDF fuera del hilo visual y conserva el mismo snapshot."""

    exported = Signal(str)
    failed = Signal(str)

    def __init__(
        self, mode, data, path, username, logo_path, parent=None,
        source_table="", source_key_value="",
    ):
        super().__init__(parent)
        self.mode = mode
        self.data = data
        self.path = path
        self.username = username
        self.logo_path = logo_path
        self.source_table = str(source_table or "")
        self.source_key_value = str(source_key_value or "")

    def run(self):
        try:
            if self.source_table and self.source_key_value:
                with app.db_connect() as con:
                    try:
                        document = load_current_report_snapshot(
                            con, self.source_table, self.source_key_value
                        )
                    except ReportSnapshotMissingError:
                        document = load_latest_report_snapshot(
                            con, self.source_table, self.source_key_value
                        )
                if self.mode == "xlsx":
                    result = export_report_snapshot_xlsx(
                        document, self.path, self.logo_path
                    )
                else:
                    cached_path = render_report_snapshot_pdf(
                        document, logo_path=self.logo_path
                    )
                    shutil.copy2(cached_path, self.path)
                    result = self.path
            elif self.mode == "xlsx":
                result = export_panel_xlsx(
                    self.data, self.path, self.username, self.logo_path
                )
            else:
                view = self.data.get("view", {})
                context = {
                    "mode": "panel",
                    "title": service_area.area_title("PANEL DE REPORTES Y GRÁFICOS"),
                    "subtitle": (
                        f"Período analizado: {self.data['start_date']} al "
                        f"{self.data['end_date']}"
                    ),
                    "generated_by": self.username,
                    "logo_path": self.logo_path,
                    "data": self.data,
                    "ars_metric": view.get("ars_metric", "total"),
                    "evolution_metric": view.get("evolution_metric", "total"),
                }
                result = ReportHTMLRenderer().render_pdf(
                    context, self.path, landscape=True
                )
            self.exported.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class ReportsDialog(LegacyReportsDialog):
    """Centro moderno de reportes, estadísticas e historial."""

    def __init__(self, current_user: dict, parent=None):
        QDialog.__init__(self, parent)
        self.setObjectName("ReportsDialog")
        self.current_user = current_user
        self._report_document_worker = None
        self._report_document_export_worker = None
        self.panel_access = app.is_administrator(current_user)
        self.dashboard_data = None
        self._dashboard_snapshot_record_id = None
        self._dashboard_worker = None
        self._dashboard_export_worker = None
        self._report_generation_in_progress = False
        self._reports_hint_labels = []
        self._dashboard_state_kind = "info"
        self.setWindowTitle("Centro de Reportes y Estadísticas")
        fit_admin_dialog(self, (1370, 860))

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        self.btn_logout = None
        close_top = QPushButton("Cerrar")
        close_top.clicked.connect(self.close)
        app.set_button_role(close_top, "neutral")
        self.reports_header = admin_heading(
            "Centro de reportes y estadísticas",
            "Analiza un período, genera un PDF o recupera un reporte guardado.",
            close_top,
        )
        root.addWidget(self.reports_header)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("ReportsMainTabs")
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs, 1)
        if self.panel_access:
            self._build_dashboard_tab()
        self._build_generation_tab()
        self._build_history_tab()
        self.apply_reports_theme(bool(getattr(parent, "is_dark_mode", False)))
        if parent and hasattr(parent, "theme_toggled"):
            parent.theme_toggled.connect(self.apply_reports_theme)

        self.load_rows()
        if self.panel_access:
            self.update_dashboard_period(refresh=False)
            self.refresh_dashboard()

    def _report_theme(self):
        return app.visual_theme_tokens(bool(getattr(self.parent(), "is_dark_mode", False)))

    def _set_dashboard_state_style(self, kind="info"):
        self._dashboard_state_kind = kind
        if not hasattr(self, "dashboard_results_state"):
            return
        theme = self._report_theme()
        is_dark = bool(getattr(self.parent(), "is_dark_mode", False))
        if kind == "warning":
            bg, text = theme["warning_bg"], theme["warning_text"]
            border = "#80652E" if is_dark else "#E7C775"
        elif kind == "error":
            bg, text = theme["danger_bg"], theme["danger_text"]
            border = "#74404A" if is_dark else "#E7B0B0"
        else:
            bg, text, border = theme["audit_bg"], theme["audit_text"], theme["border"]
        self.dashboard_results_state.setStyleSheet(
            f"background: {bg}; color: {text}; border: 1px solid {border}; "
            "border-radius: 8px; padding: 11px 13px; font-weight: 700;"
        )

    @Slot(bool)
    def apply_reports_theme(self, is_dark):
        """Actualiza estilos locales sin recargar datos ni perder filtros."""
        theme = app.visual_theme_tokens(bool(is_dark))
        surface, alt, text = theme["input_bg"], theme["alt_bg"], theme["text"]
        border, title, muted = (
            theme["border"], theme["title_color"], theme["muted_text"]
        )
        self.setStyleSheet(
            app.get_stylesheet(bool(is_dark)) + app.modern_module_stylesheet(bool(is_dark))
            + admin_styles(bool(is_dark))
        )
        self.tabs.setStyleSheet(
            f"QTabWidget#ReportsMainTabs::pane {{ background: {surface}; "
            f"border: 1px solid {border}; border-radius: 7px; }} "
            f"QTabWidget#ReportsMainTabs QTabBar::tab {{ min-width: 112px; "
            f"padding: 9px 14px; font-weight: 800; color: {text}; "
            f"background: {alt}; border: 1px solid {border}; }} "
            f"QTabWidget#ReportsMainTabs QTabBar::tab:hover {{ background: {theme['sel_bg']}; "
            f"color: {theme['sel_text']}; }} "
            f"QTabWidget#ReportsMainTabs QTabBar::tab:selected {{ background: {surface}; "
            f"color: {title}; border-bottom: 3px solid {title}; }}"
        )
        if hasattr(self, "dashboard_scroll"):
            self.dashboard_scroll.setStyleSheet(
                f"QScrollArea {{ background: {surface}; border: none; }} "
                f"QScrollArea > QWidget > QWidget {{ background: {surface}; }}"
            )
        if hasattr(self, "dashboard_content"):
            self.dashboard_content.setStyleSheet(f"background: {surface}; color: {text};")
        if hasattr(self, "dashboard_actions_widget"):
            self.dashboard_actions_widget.setStyleSheet(
                f"QWidget {{ background: {surface}; border: 1px solid {border}; "
                "border-radius: 9px; } QPushButton { border-radius: 6px; }"
            )
        info_style = (
            f"background: {theme['audit_bg']}; color: {theme['audit_text']}; "
            f"border: 1px solid {border}; border-radius: 8px; "
            "padding: 9px 12px; font-weight: 700;"
        )
        for name in (
            "dashboard_filter_summary", "shift_summary_text",
            "dashboard_comparison_periods", "report_intro", "report_filter_hint",
        ):
            label = getattr(self, name, None)
            if label is not None:
                label.setStyleSheet(info_style)
        if hasattr(self, "dashboard_guide"):
            self.dashboard_guide.setStyleSheet(
                f"font-size: 10.5pt; color: {text}; background: {alt}; "
                f"border: 1px solid {border}; border-radius: 8px; padding: 13px;"
            )
        if hasattr(self, "report_preview"):
            self.report_preview.setStyleSheet(
                f"font-size: 11pt; padding: 12px; color: {text}; background: transparent;"
            )
        if hasattr(self, "history_count"):
            self.history_count.setStyleSheet(f"font-weight: 800; color: {title};")
        if hasattr(self, "dashboard_status"):
            self.dashboard_status.setStyleSheet(
                f"color: {muted}; padding: 5px 2px; font-size: 9.5pt;"
            )
        if hasattr(self, "dashboard_compare_summary"):
            self.dashboard_compare_summary.setStyleSheet(
                f"color: {muted}; background: transparent; border: none; padding: 4px 2px;"
            )
        if hasattr(self, "btn_dashboard_advanced"):
            self.btn_dashboard_advanced.setStyleSheet(
                f"QToolButton {{ color: {title}; border: none; background: transparent; "
                "font-weight: 800; padding: 6px 2px; text-align: left; } "
                f"QToolButton:hover {{ color: {'#6DDEB8' if is_dark else '#0B7A5A'}; }}"
            )
        for label in self._reports_hint_labels:
            label.setStyleSheet(f"color: {muted}; font-size: 8.5pt;")
        for name in ("dashboard_action_query_label", "dashboard_action_docs_label"):
            label = getattr(self, name, None)
            if label is not None:
                label.setStyleSheet(
                    f"color: {muted}; background: transparent; border: none; "
                    "font-size: 8pt; font-weight: 900; letter-spacing: .5px; padding: 2px;"
                )
        for card_label in (
            getattr(self, "kpi_receipts", None), getattr(self, "kpi_total", None),
            getattr(self, "kpi_average", None), getattr(self, "kpi_room", None),
        ):
            if card_label is None:
                continue
            card_label._card_widget.setStyleSheet(
                f"QWidget {{ background: {surface}; border: 1px solid {border}; "
                "border-radius: 11px; } QLabel { border: none; background: transparent; }"
            )
            card_label.setStyleSheet(
                f"color: {text}; font-size: 19pt; font-weight: 900;"
            )
            accent = getattr(card_label._title_label, "_base_color", title)
            if is_dark:
                accent = {
                    "#123F83": "#90CAF9",
                    "#0B7A5A": "#6DDEB8",
                    "#D16619": "#FFB170",
                    "#6B35C8": "#C9A7FF",
                }.get(str(accent).upper(), title)
            card_label._title_label.setStyleSheet(
                f"color: {accent}; font-size: 9pt; font-weight: 900;"
            )
        self._set_dashboard_state_style(self._dashboard_state_kind)
        self.update()

    def _ensure_panel_access(self, show_message=True) -> bool:
        allowed = app.is_administrator(self.current_user)
        if not allowed and show_message:
            QMessageBox.warning(
                self,
                "Acceso restringido",
                "El Panel y gráficos está disponible exclusivamente para administradores.",
            )
        return allowed

    def _build_dashboard_tab(self):
        if not self._ensure_panel_access(show_message=False):
            return
        tab = QWidget()
        outer = QVBoxLayout(tab)
        outer.setContentsMargins(4, 10, 4, 4)

        scroll = QScrollArea()
        self.dashboard_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        self.dashboard_content = content
        content.setMinimumWidth(0)
        content.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout = QVBoxLayout(content)
        layout.setSpacing(13)

        self._updating_dashboard_dates = False

        self.dashboard_period_box = QGroupBox("Período de consulta")
        self.dashboard_period_box.setObjectName("ModernCard")
        self.dashboard_period_layout = QGridLayout(self.dashboard_period_box)
        self.dashboard_period_selector = app.PeriodSelectorWidget()
        self.dashboard_period_layout.addWidget(self.dashboard_period_selector, 0, 0)
        self.dashboard_period_fields = []

        self.dashboard_main_box = QGroupBox("Criterios de análisis")
        self.dashboard_main_box.setObjectName("ModernCard")
        self.dashboard_main_layout = QGridLayout(self.dashboard_main_box)
        self.dashboard_ars = app.MultiSelectFilter(
            app.ars_list(), "Todas las ARS", "ARS", feminine=True
        )
        self.dashboard_user = app.MultiSelectFilter(
            app.list_usernames(), "Todos los facturadores", "facturador"
        )
        self.dashboard_coverage = QComboBox()
        self.dashboard_coverage.addItems(["Todas", "Asegurados", "No asegurados"])
        self.dashboard_analysis = QComboBox()
        for key, definition in ANALYSIS_OPTIONS.items():
            self.dashboard_analysis.addItem(definition["label"], key)
        self.dashboard_main_fields = [
            (QLabel("Tipo de análisis:"), self.dashboard_analysis),
            (QLabel("ARS:"), self.dashboard_ars),
            (QLabel("Facturadores:"), self.dashboard_user),
            (QLabel("Cobertura:"), self.dashboard_coverage),
        ]
        self.btn_dashboard_advanced = QToolButton()
        self.btn_dashboard_advanced.setCheckable(True)
        self.btn_dashboard_advanced.setText("▸ Más filtros")
        self.btn_dashboard_advanced.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.btn_dashboard_advanced.setMaximumWidth(250)
        self.btn_dashboard_advanced.setStyleSheet(
            "QToolButton { color: #123F83; border: none; background: transparent; "
            "font-weight: 800; padding: 6px 2px; text-align: left; } "
            "QToolButton:hover { color: #0B7A5A; }"
        )

        self.dashboard_advanced_box = QGroupBox("Filtros adicionales")
        self.dashboard_advanced_box.setObjectName("ModernCard")
        self.dashboard_advanced_layout = QGridLayout(self.dashboard_advanced_box)
        self.dashboard_category = QComboBox()
        self.dashboard_category.addItem("Todas las categorías")
        self.dashboard_category.addItems(app.ALL_CATEGORIES + ["Sala de Emergencia"])
        self.dashboard_granularity = QComboBox()
        self.dashboard_granularity.addItems(["Automático", "Diario", "Semanal", "Mensual"])
        self.dashboard_advanced_fields = [
            (QLabel("Categoría de servicio:"), self.dashboard_category),
            (QLabel("Mostrar evolución por:"), self.dashboard_granularity),
        ]
        self.dashboard_advanced_box.setVisible(False)

        self.btn_dashboard_compare = QPushButton("Comparar período actual")
        self.btn_dashboard_compare.setCheckable(True)
        self.btn_dashboard_refresh = QPushButton("Actualizar panel")
        self.btn_dashboard_clear = QPushButton("Restablecer filtros")
        self.btn_export_excel = QPushButton("Exportar Excel")
        self.btn_export_panel_pdf = QPushButton("Exportar panel PDF")
        self.btn_dashboard_export = QToolButton()
        self.btn_dashboard_export.setText("Exportar")
        self.btn_dashboard_export.setPopupMode(QToolButton.InstantPopup)
        export_menu = QMenu(self.btn_dashboard_export)
        export_excel_action = export_menu.addAction("Exportar a Excel")
        export_pdf_action = export_menu.addAction("Exportar panel a PDF")
        export_excel_action.triggered.connect(self.export_dashboard_excel)
        export_pdf_action.triggered.connect(self.export_dashboard_pdf)
        self.btn_dashboard_export.setMenu(export_menu)
        self.btn_dashboard_export.setStyleSheet(
            "QToolButton { background: #2E7D32; color: white; border: none; border-radius: 6px; "
            "padding: 8px 14px; font-weight: 800; } "
            "QToolButton:hover { background: #1F6424; } "
            "QToolButton:disabled { background: #B0BEC5; color: #757575; }"
        )
        self.btn_print_comparison = QPushButton("Imprimir comparación")
        self.btn_print_comparison.setEnabled(False)
        self.dashboard_compare_summary = QLabel()
        self.dashboard_compare_summary.setWordWrap(True)
        self.dashboard_compare_summary.setStyleSheet(
            "color: #36516E; background: transparent; border: none; padding: 4px 2px;"
        )
        self.dashboard_compare_summary.setVisible(False)
        self.dashboard_action_query_label = QLabel("CONSULTA")
        self.dashboard_action_docs_label = QLabel("DOCUMENTOS")
        for label in (self.dashboard_action_query_label, self.dashboard_action_docs_label):
            label.setStyleSheet(
                "color: #66788A; background: transparent; border: none; "
                "font-size: 8pt; font-weight: 900; letter-spacing: .5px; padding: 2px;"
            )
        app.set_button_role(self.btn_dashboard_refresh, "info")
        app.set_button_role(self.btn_dashboard_compare, "neutral")
        app.set_button_role(self.btn_dashboard_clear, "neutral")
        app.set_button_role(self.btn_export_excel, "success")
        app.set_button_role(self.btn_export_panel_pdf, "report")
        app.set_button_role(self.btn_print_comparison, "report")
        self.btn_dashboard_clear.setMaximumWidth(180)
        self.btn_dashboard_clear.setStyleSheet(
            "QPushButton { background: #FFF3E0; color: #8A4B08; border: 1px solid #E7B36D; "
            "border-radius: 6px; padding: 8px 12px; font-weight: 800; } "
            "QPushButton:hover { background: #FFE2B8; border-color: #D99538; } "
            "QPushButton:pressed { background: #F8CE92; }"
        )
        self.btn_dashboard_clear.setCursor(Qt.PointingHandCursor)
        for button in (self.btn_dashboard_refresh, self.btn_dashboard_compare,
                       self.btn_export_excel, self.btn_export_panel_pdf,
                       self.btn_print_comparison):
            button.setMinimumHeight(38)
        self.btn_dashboard_export.setMinimumHeight(38)

        self.dashboard_filter_fields = self.dashboard_main_fields + self.dashboard_advanced_fields
        self.dashboard_filter_buttons = [
            self.btn_dashboard_refresh, self.btn_dashboard_compare, self.btn_dashboard_clear,
            self.btn_print_comparison, self.btn_dashboard_export,
        ]
        self.dashboard_actions_widget = QWidget()
        self.dashboard_actions_widget.setObjectName("ModernToolbarCard")
        self.dashboard_actions_widget.setStyleSheet(
            "QWidget { background: #FFFFFF; border: 1px solid #D7E2F0; border-radius: 9px; } "
            "QPushButton { border-radius: 6px; }"
        )
        dashboard_actions = QGridLayout(self.dashboard_actions_widget)
        self.dashboard_actions_layout = dashboard_actions
        dashboard_actions.setContentsMargins(10, 8, 10, 9)
        dashboard_actions.setSpacing(8)
        for _label, field in self.dashboard_filter_fields:
            field.setMinimumWidth(120)
            field.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            if isinstance(field, QComboBox):
                field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                field.setMinimumContentsLength(12)
        self._arrange_dashboard_filters(False)
        self.dashboard_filter_summary = QLabel()
        self.dashboard_filter_summary.setWordWrap(True)
        self.dashboard_filter_summary.setStyleSheet(
            "background: #EDF4FD; color: #24415F; border: 1px solid #C4D7EF; "
            "border-radius: 9px; padding: 9px 13px; font-weight: 700;"
        )
        self.btn_dashboard_filters = QPushButton("Editar filtros")
        app.set_button_role(
            self.btn_dashboard_filters,
            "secondary",
            is_dark=bool(getattr(self.parent(), "is_dark_mode", False)),
        )
        self.btn_dashboard_filters.setCheckable(True)
        self.btn_dashboard_filters.setAutoDefault(False)
        filter_bar = QHBoxLayout()
        filter_bar.addWidget(self.dashboard_filter_summary, 1)
        filter_bar.addWidget(self.btn_dashboard_filters)
        layout.addLayout(filter_bar)
        self.dashboard_filter_options = QWidget()
        options = QVBoxLayout(self.dashboard_filter_options)
        options.setContentsMargins(0, 0, 0, 0)
        options.addWidget(self.dashboard_period_box)
        options.addWidget(self.dashboard_main_box)
        options.addWidget(self.dashboard_advanced_box)
        self.dashboard_filter_options.hide()
        self.btn_dashboard_filters.toggled.connect(self._show_dashboard_filters)
        layout.addWidget(self.dashboard_filter_options)
        layout.addWidget(self.dashboard_actions_widget)

        self.dashboard_status = QLabel("Preparando estadísticas...")
        self.dashboard_status.setStyleSheet(
            "color: #52657A; padding: 5px 2px; font-size: 9.5pt;"
        )
        layout.addWidget(self.dashboard_status)

        self.dashboard_results_state = QLabel(
            "Cargando la información del período seleccionado..."
        )
        self.dashboard_results_state.setWordWrap(True)
        self.dashboard_results_state.setStyleSheet(
            "background: #EDF4FD; color: #24415F; border: 1px solid #C4D7EF; "
            "border-radius: 8px; padding: 11px 13px; font-weight: 700;"
        )
        layout.addWidget(self.dashboard_results_state)

        self.dashboard_results_tabs = QTabWidget()
        self.dashboard_results_tabs.setTabBar(app.NoWheelTabBar(self.dashboard_results_tabs))
        self.dashboard_results_tabs.setObjectName("DashboardResultsTabs")
        self.dashboard_results_tabs.setDocumentMode(True)
        self.dashboard_results_tabs.setMinimumHeight(420)
        self.dashboard_results_tabs.setMinimumWidth(0)
        self.dashboard_results_tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.dashboard_summary_page = QWidget()
        self.dashboard_distribution_page = QWidget()
        self.dashboard_evolution_page = QWidget()
        self.dashboard_comparison_page = QWidget()
        self.dashboard_detail_page = QWidget()
        for page in (
            self.dashboard_summary_page, self.dashboard_distribution_page,
            self.dashboard_evolution_page, self.dashboard_comparison_page,
            self.dashboard_detail_page,
        ):
            page.setMinimumWidth(0)
            page.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.dashboard_summary_layout = QVBoxLayout(self.dashboard_summary_page)
        self.dashboard_distribution_layout = QVBoxLayout(self.dashboard_distribution_page)
        self.dashboard_evolution_layout = QVBoxLayout(self.dashboard_evolution_page)
        self.dashboard_evolution_layout.setContentsMargins(8, 8, 8, 8)
        self.dashboard_evolution_layout.setSpacing(8)
        self.dashboard_comparison_page_layout = QVBoxLayout(self.dashboard_comparison_page)
        self.dashboard_detail_layout = QVBoxLayout(self.dashboard_detail_page)
        self._add_dashboard_section_titles()
        self.dashboard_summary_tab_index = self.dashboard_results_tabs.addTab(
            self.dashboard_summary_page, "Resumen"
        )
        self.dashboard_distribution_tab_index = self.dashboard_results_tabs.addTab(
            self.dashboard_distribution_page, "Distribuciones"
        )
        self.dashboard_evolution_tab_index = self.dashboard_results_tabs.addTab(
            self.dashboard_evolution_page, "Evolución"
        )
        self.dashboard_comparison_tab_index = self.dashboard_results_tabs.addTab(
            self.dashboard_comparison_page, "Comparación"
        )
        self.dashboard_detail_tab_index = self.dashboard_results_tabs.addTab(
            self.dashboard_detail_page, "Detalle"
        )
        self.dashboard_results_tabs.setTabVisible(self.dashboard_comparison_tab_index, False)
        layout.addWidget(self.dashboard_results_tabs)

        kpis = QGridLayout()
        self.dashboard_kpi_layout = kpis
        self.kpi_receipts = self._create_kpi_card(kpis, 0, "TOTAL DE RECIBOS", "0", "#123F83")
        self.kpi_total = self._create_kpi_card(kpis, 1, "TOTAL EMITIDO", "RD$ 0.00", "#0B7A5A")
        self.kpi_average = self._create_kpi_card(kpis, 2, "PROMEDIO POR RECIBO", "RD$ 0.00", "#D16619")
        self.kpi_room = self._create_kpi_card(kpis, 3, "SALA DE EMERGENCIA", "RD$ 0.00", "#6B35C8")
        self.dashboard_kpi_cards = [
            self.kpi_receipts._card_widget,
            self.kpi_total._card_widget,
            self.kpi_average._card_widget,
            self.kpi_room._card_widget,
        ]
        self.dashboard_summary_layout.addLayout(kpis)

        self.shift_summary_box = QGroupBox("Seguimiento del turno actual")
        self.shift_summary_box.setObjectName("ModernCard")
        shift_layout = QVBoxLayout(self.shift_summary_box)
        self.shift_summary_text = QLabel()
        self.shift_summary_text.setWordWrap(True)
        self.shift_summary_text.setStyleSheet(
            "background: #EDF4FD; color: #24415F; padding: 10px 12px; "
            "border-radius: 8px; font-weight: 800;"
        )
        shift_layout.addWidget(self.shift_summary_text)
        self.shift_summary_table = QTableWidget(0, 5)
        admin_table(self.shift_summary_table, {}, stretch=0)
        self.shift_summary_table.setHorizontalHeaderLabels(
            ["ARS", "Admitidos", "Facturados", "Pendientes", "Requieren corrección"]
        )
        self.shift_summary_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, 5):
            self.shift_summary_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents
            )
        self.shift_summary_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.shift_summary_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.shift_summary_table.setAlternatingRowColors(True)
        self.shift_summary_table.setMinimumHeight(170)
        shift_layout.addWidget(self.shift_summary_table)
        self.dashboard_summary_layout.addWidget(self.shift_summary_box)

        self.dashboard_comparison_panel = QGroupBox("Comparación con período anterior")
        comparison_panel_layout = QVBoxLayout(self.dashboard_comparison_panel)
        self.dashboard_comparison_periods = QLabel()
        self.dashboard_comparison_periods.setWordWrap(True)
        self.dashboard_comparison_periods.setStyleSheet(
            "background: #EDF4FD; color: #24415F; border: 1px solid #C4D7EF; "
            "border-radius: 7px; padding: 9px 12px; font-weight: 700;"
        )
        comparison_panel_layout.addWidget(self.dashboard_comparison_periods)

        self.dashboard_comparison_table = QTableWidget(0, 5)
        admin_table(self.dashboard_comparison_table, {}, stretch=0)
        self.dashboard_comparison_table.setHorizontalHeaderLabels(
            ["Indicador", "Actual", "Anterior", "Diferencia", "Variación"]
        )
        self.dashboard_comparison_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, 5):
            self.dashboard_comparison_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents
            )
        self.dashboard_comparison_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.dashboard_comparison_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.dashboard_comparison_table.setAlternatingRowColors(True)
        self.dashboard_comparison_table.setMinimumHeight(190)
        comparison_panel_layout.addWidget(self.dashboard_comparison_table)

        categories_comparison_box = QGroupBox("Comparación por categorías")
        self.dashboard_categories_comparison_box = categories_comparison_box
        categories_comparison_layout = QVBoxLayout(categories_comparison_box)
        self.dashboard_categories_comparison = QTableWidget(0, 2)
        admin_table(self.dashboard_categories_comparison, {}, stretch=0)
        self.dashboard_categories_comparison.setHorizontalHeaderLabels(["Categoría", "Variación"])
        self.dashboard_categories_comparison.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.dashboard_categories_comparison.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.dashboard_categories_comparison.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.dashboard_categories_comparison.setSelectionMode(QAbstractItemView.NoSelection)
        self.dashboard_categories_comparison.setAlternatingRowColors(True)
        self.dashboard_categories_comparison.setMinimumHeight(210)
        categories_comparison_layout.addWidget(self.dashboard_categories_comparison)
        comparison_panel_layout.addWidget(categories_comparison_box)
        self.dashboard_comparison_panel.setVisible(False)
        self.dashboard_comparison_page_layout.addWidget(self.dashboard_comparison_panel)
        self.dashboard_comparison_page_layout.addStretch(1)

        charts = QGridLayout()
        charts.setHorizontalSpacing(13)
        charts.setVerticalSpacing(13)
        self.dashboard_charts_layout = charts

        donut_box = QGroupBox("Distribución porcentual por categoría")
        self.donut_box = donut_box
        donut_layout = QVBoxLayout(donut_box)
        donut_hint = QLabel("Participación de cada categoría sobre el total clasificado, incluida Sala de Emergencia.")
        donut_hint.setWordWrap(True)
        donut_hint.setStyleSheet("color: #66788A; font-size: 8.5pt;")
        self._reports_hint_labels.append(donut_hint)
        donut_layout.addWidget(donut_hint)
        self.donut_chart = app.DonutChart()
        donut_layout.addWidget(self.donut_chart)

        category_box = QGroupBox("Distribución por categorías - Total emitido")
        self.category_box = category_box
        category_layout = QVBoxLayout(category_box)
        category_hint = QLabel("Monto acumulado por categoría, expresado en pesos dominicanos (RD$).")
        category_hint.setStyleSheet("color: #66788A; font-size: 8.5pt;")
        category_hint.setWordWrap(True)
        self._reports_hint_labels.append(category_hint)
        category_layout.addWidget(category_hint)
        self.category_bar_chart = app.ModernBarChart("#0B7A5A")
        category_layout.addWidget(self.category_bar_chart)

        comparison_box = QGroupBox("Distribución porcentual por ARS")
        self.comparison_box = comparison_box
        comparison_layout = QVBoxLayout(comparison_box)
        comparison_controls = QHBoxLayout()
        self.dashboard_comparison_metric = QComboBox()
        self.dashboard_comparison_metric.addItems(
            ["Total emitido", "Cantidad de recibos"]
        )
        comparison_controls.addWidget(QLabel("Porcentaje según:"))
        comparison_controls.addWidget(self.dashboard_comparison_metric, 1)
        comparison_layout.addLayout(comparison_controls)
        self.comparison_chart = app.HorizontalBarChart("#174A96")
        comparison_layout.addWidget(self.comparison_chart)

        line_box = QGroupBox("Evolución diaria")
        self.line_box = line_box
        line_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        line_layout = QVBoxLayout(line_box)
        line_layout.setContentsMargins(12, 10, 12, 12)
        line_layout.setSpacing(8)
        line_hint = QLabel("Cada punto representa el intervalo seleccionado; coloca el cursor para consultar el valor exacto.")
        line_hint.setWordWrap(True)
        line_hint.setStyleSheet("color: #66788A; font-size: 8.5pt;")
        self._reports_hint_labels.append(line_hint)
        line_layout.addWidget(line_hint)
        evolution_controls = QHBoxLayout()
        self.dashboard_evolution_metric = QComboBox()
        self.dashboard_evolution_metric.addItems(
            ["Total emitido", "Total de recibos", "Promedio por recibo"]
        )
        evolution_controls.addWidget(QLabel("Evolución de:"))
        evolution_controls.addWidget(self.dashboard_evolution_metric, 1)
        line_layout.addLayout(evolution_controls)
        self.line_chart = app.ModernLineChart()
        line_layout.addWidget(self.line_chart, 1)

        coverage_box = QGroupBox("Distribución por tipo de cobertura")
        self.coverage_box = coverage_box
        coverage_layout = QVBoxLayout(coverage_box)
        coverage_hint = QLabel("Porcentaje de recibos asegurados y no asegurados dentro del período.")
        coverage_hint.setWordWrap(True)
        coverage_hint.setStyleSheet("color: #66788A; font-size: 8.5pt;")
        self._reports_hint_labels.append(coverage_hint)
        coverage_layout.addWidget(coverage_hint)
        self.coverage_chart = app.HorizontalBarChart("#0B7A5A")
        coverage_layout.addWidget(self.coverage_chart)

        self._dashboard_chart_widgets = [donut_box, category_box, comparison_box, coverage_box]
        charts.addWidget(donut_box, 0, 0)
        charts.addWidget(category_box, 0, 1)
        charts.addWidget(comparison_box, 1, 0, 1, 2)
        charts.addWidget(coverage_box, 2, 0, 1, 2)
        charts.setColumnStretch(0, 1)
        charts.setColumnStretch(1, 1)
        self.dashboard_distribution_layout.addLayout(charts)
        self.dashboard_evolution_layout.addWidget(line_box, 1)

        table_box = QGroupBox("Resultados por ARS")
        self.dashboard_table_box = table_box
        table_layout = QVBoxLayout(table_box)
        self.dashboard_table = QTableWidget(0, 6)
        admin_table(self.dashboard_table, {0: 190, 1: 130, 2: 75, 3: 98, 4: 98, 5: 130}, stretch=0)
        self.dashboard_table.setHorizontalHeaderLabels(
            ["ARS", "Total emitido", "Recibos", "% del dinero", "% de recibos", "Promedio / recibo"]
        )
        self.dashboard_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.dashboard_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.dashboard_table.setAlternatingRowColors(True)
        self.dashboard_table.setMinimumHeight(220)
        table_layout.addWidget(self.dashboard_table)
        self.dashboard_detail_layout.addWidget(table_box)

        guide_box = QGroupBox("Lectura guiada de los resultados")
        guide_layout = QVBoxLayout(guide_box)
        self.dashboard_guide = QLabel("Selecciona los filtros para analizar el período.")
        self.dashboard_guide.setWordWrap(True)
        self.dashboard_guide.setStyleSheet(
            "font-size: 10.5pt; color: #354C65; background: #F7FAFE; "
            "border-radius: 8px; padding: 13px;"
        )
        guide_layout.addWidget(self.dashboard_guide)
        self.dashboard_summary_layout.addWidget(guide_box)
        self.dashboard_summary_layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.tabs.addTab(tab, "Panel y gráficos")

        self.dashboard_period_selector.periodChanged.connect(self.update_dashboard_period)
        for combo in (
            self.dashboard_analysis, self.dashboard_coverage,
            self.dashboard_category, self.dashboard_granularity,
        ):
            combo.currentTextChanged.connect(self._mark_dashboard_stale)
        self.dashboard_ars.selectionChanged.connect(self._mark_dashboard_stale)
        self.dashboard_user.selectionChanged.connect(self._mark_dashboard_stale)
        self.btn_dashboard_compare.toggled.connect(self._dashboard_compare_toggled)
        self.btn_dashboard_advanced.toggled.connect(self._toggle_dashboard_advanced)
        self.dashboard_comparison_metric.currentTextChanged.connect(self.render_dashboard)
        self.dashboard_evolution_metric.currentTextChanged.connect(self.render_dashboard)
        self.btn_dashboard_refresh.clicked.connect(self.refresh_dashboard)
        self.btn_dashboard_clear.clicked.connect(self.clear_dashboard_filters)
        self.btn_export_excel.clicked.connect(self.export_dashboard_excel)
        self.btn_export_panel_pdf.clicked.connect(self.export_dashboard_pdf)
        self.btn_print_comparison.clicked.connect(self.print_dashboard_comparison)
        self.update_dashboard_period(refresh=False)

    def _show_dashboard_filters(self, visible):
        self.dashboard_filter_options.setVisible(visible)
        self.btn_dashboard_filters.setText(
            "Ocultar filtros" if visible else "Editar filtros"
        )

    def _add_dashboard_section_titles(self):
        for section, heading, hint in (
            (
                self.dashboard_summary_layout,
                "Indicadores del período",
                "Totales de la consulta y seguimiento del turno.",
            ),
            (
                self.dashboard_distribution_layout,
                "Composición del total",
                "Consulta la participación por categoría, ARS y cobertura.",
            ),
            (
                self.dashboard_evolution_layout,
                "Tendencia del período",
                "Cambia el indicador para explorar la serie.",
            ),
            (
                self.dashboard_comparison_page_layout,
                "Variación entre períodos",
                "Revisa el cambio por indicador y por categoría.",
            ),
            (
                self.dashboard_detail_layout,
                "Detalle por aseguradora",
                "Consulta montos, cantidad de recibos y participación.",
            ),
        ):
            section.addWidget(admin_label(heading, "Section"))
            section.addWidget(admin_label(hint))

    def _create_kpi_card(self, grid, column, title, initial, color):
        card = QWidget()
        card.setStyleSheet(
            f"QWidget {{ background: white; border: 1px solid #D7E2F0; border-radius: 11px; }} "
            f"QLabel {{ border: none; background: transparent; }}"
        )
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 13, 16, 13)
        title_label = QLabel(title)
        title_label._base_color = color
        title_label.setStyleSheet(f"color: {color}; font-size: 9pt; font-weight: 900;")
        value_label = QLabel(initial)
        value_label.setWordWrap(True)
        value_label.setStyleSheet("color: #1D2B3D; font-size: 19pt; font-weight: 900;")
        card_layout.addWidget(title_label)
        card_layout.addWidget(value_label)
        grid.addWidget(card, 0, column)
        value_label._card_widget = card
        value_label._title_label = title_label
        return value_label

    def _arrange_dashboard_filters(self, compact):
        for button in self.dashboard_filter_buttons:
            self.dashboard_actions_layout.removeWidget(button)
        self.dashboard_actions_layout.removeWidget(self.dashboard_compare_summary)
        self.dashboard_actions_layout.removeWidget(self.dashboard_action_query_label)
        self.dashboard_actions_layout.removeWidget(self.dashboard_action_docs_label)
        for column in range(7):
            self.dashboard_actions_layout.setColumnStretch(column, 0)
        self.dashboard_action_query_label.setVisible(not compact)
        self.dashboard_action_docs_label.setVisible(not compact)
        if compact:
            self.dashboard_actions_layout.addWidget(self.btn_dashboard_refresh, 0, 0)
            self.dashboard_actions_layout.addWidget(self.btn_dashboard_compare, 0, 1)
            self.dashboard_actions_layout.addWidget(self.btn_dashboard_clear, 0, 2)
            self.dashboard_actions_layout.addWidget(
                self.btn_print_comparison, 1, 0, 1, 2, Qt.AlignLeft
            )
            self.dashboard_actions_layout.addWidget(self.btn_dashboard_export, 1, 2)
            self.dashboard_actions_layout.addWidget(
                self.dashboard_compare_summary, 2, 0, 1, 4
            )
            self.dashboard_actions_layout.setColumnStretch(3, 1)
        else:
            self.dashboard_actions_layout.addWidget(self.dashboard_action_query_label, 0, 0, 1, 3)
            self.dashboard_actions_layout.addWidget(self.dashboard_action_docs_label, 0, 4, 1, 3)
            self.dashboard_actions_layout.addWidget(self.btn_dashboard_refresh, 1, 0)
            self.dashboard_actions_layout.addWidget(self.btn_dashboard_compare, 1, 1)
            self.dashboard_actions_layout.addWidget(self.btn_dashboard_clear, 1, 2)
            self.dashboard_actions_layout.addWidget(self.btn_print_comparison, 1, 4)
            self.dashboard_actions_layout.addWidget(self.btn_dashboard_export, 1, 5, 1, 2)
            self.dashboard_actions_layout.addWidget(self.dashboard_compare_summary, 2, 0, 1, 7)
            self.dashboard_actions_layout.setColumnStretch(3, 1)

        def clear_fields(target_layout, fields):
            for label, field in fields:
                target_layout.removeWidget(label)
                target_layout.removeWidget(field)

        clear_fields(self.dashboard_main_layout, self.dashboard_main_fields)
        clear_fields(self.dashboard_advanced_layout, self.dashboard_advanced_fields)
        self.dashboard_main_layout.removeWidget(self.btn_dashboard_advanced)

        if compact:
            for row, (label, field) in enumerate(self.dashboard_main_fields):
                self.dashboard_main_layout.addWidget(label, row, 0)
                self.dashboard_main_layout.addWidget(field, row, 1)
            self.dashboard_main_layout.addWidget(
                self.btn_dashboard_advanced, len(self.dashboard_main_fields), 0, 1, 2, Qt.AlignLeft
            )
            self.dashboard_main_layout.setColumnStretch(1, 1)

            for row, (label, field) in enumerate(self.dashboard_advanced_fields):
                self.dashboard_advanced_layout.addWidget(label, row, 0)
                self.dashboard_advanced_layout.addWidget(field, row, 1)
            self.dashboard_advanced_layout.setColumnStretch(1, 1)
        else:
            for column, (label, field) in enumerate(self.dashboard_main_fields):
                self.dashboard_main_layout.addWidget(label, 0, column)
                self.dashboard_main_layout.addWidget(field, 1, column)
                self.dashboard_main_layout.setColumnStretch(column, 1)
            self.dashboard_main_layout.addWidget(
                self.btn_dashboard_advanced, 2, 0, 1, 3, Qt.AlignLeft
            )

            for column, (label, field) in enumerate(self.dashboard_advanced_fields):
                self.dashboard_advanced_layout.addWidget(label, 0, column)
                self.dashboard_advanced_layout.addWidget(field, 1, column)
                self.dashboard_advanced_layout.setColumnStretch(column, 1)

    def _build_generation_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 14, 10, 10)
        intro = admin_label(
            "Elige el período y revisa el resumen antes de generar el documento.",
            "Section",
        )
        self.report_intro = intro
        layout.addWidget(intro)

        config_box = QGroupBox("Período y alcance")
        config_box.setObjectName("ModernCard")
        cfg = QGridLayout(config_box)
        self.report_period_selector = app.PeriodSelectorWidget()
        self.ars_filter = app.MultiSelectFilter(
            app.ars_list(), "Todas las ARS", "ARS", feminine=True
        )
        self.user_filter = app.MultiSelectFilter(
            app.list_usernames(), "Todos los facturadores", "facturador"
        )
        self.report_analysis = QComboBox()
        for key, definition in ANALYSIS_OPTIONS.items():
            self.report_analysis.addItem(definition["label"], key)
        self.report_coverage = QComboBox()
        self.report_coverage.addItems(["Todas", "Asegurados", "No asegurados"])
        self.btn_generate = QPushButton("Generar y abrir reporte PDF")
        self.btn_generate.setMinimumHeight(44)
        app.set_button_role(self.btn_generate, "report")
        report_filter_hint = QLabel(
            "Aplica la selección dentro de cada filtro de ARS o facturadores. "
            "El análisis elegido determina qué recibos y fechas usa el PDF."
        )
        report_filter_hint.setWordWrap(True)
        self.report_filter_hint = report_filter_hint
        report_filter_hint.setStyleSheet(
            "background: #F7FAFE; color: #52657A; border-radius: 7px; padding: 8px 10px;"
        )

        cfg.addWidget(self.report_period_selector, 0, 0, 1, 2)
        for index, (caption, control) in enumerate(
            (
                ("Tipo de análisis", self.report_analysis),
                ("Cobertura", self.report_coverage),
                ("ARS", self.ars_filter),
                ("Facturadores", self.user_filter),
            )
        ):
            row, column = divmod(index, 2)
            label = QLabel(caption)
            label.setBuddy(control)
            cfg.addWidget(label, 1 + row * 2, column)
            cfg.addWidget(control, 2 + row * 2, column)
            cfg.setColumnStretch(column, 1)
        cfg.addWidget(report_filter_hint, 5, 0, 1, 2)
        cfg.setRowStretch(6, 1)

        preview = QGroupBox("Resumen antes de generar")
        preview.setObjectName("ModernCard")
        preview_layout = QVBoxLayout(preview)
        self.report_preview = admin_label()
        preview_layout.addWidget(self.report_preview)
        preview_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setObjectName("AdminScroll")
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(AdminSplit(config_box, preview))
        layout.addWidget(scroll, 1)
        layout.addWidget(self.btn_generate, 0, Qt.AlignRight)
        self.tabs.addTab(tab, "Generar reporte PDF")

        self.report_period_selector.periodChanged.connect(self.update_report_preview)
        self.ars_filter.selectionChanged.connect(self.update_report_preview)
        self.user_filter.selectionChanged.connect(self.update_report_preview)
        self.report_analysis.currentIndexChanged.connect(self.update_report_preview)
        self.report_coverage.currentTextChanged.connect(self.update_report_preview)
        self.btn_generate.clicked.connect(self.generate_selected_report)
        self.update_report_preview()

    def _build_history_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 14, 10, 10)
        tools_card = QWidget()
        tools_card.setObjectName("ModernToolbarCard")
        tools = QHBoxLayout(tools_card)
        tools.setContentsMargins(12, 9, 12, 9)
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("AdminSearch")
        self.search_edit.setPlaceholderText("Buscar por tipo, fecha, usuario o archivo...")
        self.search_edit.setClearButtonEnabled(True)
        search_label = QLabel("Buscar reporte")
        search_label.setBuddy(self.search_edit)
        self.history_count = admin_label("0 reportes", "Status")
        self.btn_history_refresh = QPushButton("Actualizar")
        app.set_button_role(self.btn_history_refresh, "neutral")
        tools.addWidget(search_label)
        tools.addWidget(self.search_edit, 1)
        tools.addWidget(self.history_count)
        tools.addWidget(self.btn_history_refresh)
        layout.addWidget(tools_card)

        self.table = QTableWidget(0, 11)
        self.table.setHorizontalHeaderLabels(
            ["Tipo", "Desde", "Hasta", "Generado el", "Por", "Archivo", "JSON", "ID", "Tabla",
             "Período actual", "Comparado con"]
        )
        admin_table(
            self.table,
            {0: 116, 3: 150, 4: 142, 9: 245},
            stretch=9,
            hidden=(1, 2, 5, 6, 7, 8, 10),
        )
        header = self.table.horizontalHeader()
        header.moveSection(header.visualIndex(9), 1)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.report_inspector = RecordInspector(
            self.table,
            "Ficha del reporte",
            "Selecciona un reporte para consultar su período.",
            columns=(9, 10, 0, 1, 2, 3, 4),
        )
        layout.addWidget(AdminSplit(self.table, self.report_inspector), 1)

        buttons_card = QWidget()
        buttons_card.setObjectName("ModernActionBar")
        buttons = QHBoxLayout(buttons_card)
        buttons.setContentsMargins(10, 8, 10, 8)
        self.btn_open = QPushButton("Abrir PDF")
        self.btn_history_save = QPushButton("Guardar copia")
        self.btn_history_xlsx = QPushButton("Exportar Excel")
        self.btn_history_print = QPushButton("Vista previa e imprimir")
        self.btn_delete = QPushButton("Eliminar reporte")
        app.set_button_role(self.btn_open, "report")
        app.set_button_role(self.btn_history_save, "success")
        app.set_button_role(self.btn_history_xlsx, "success")
        app.set_button_role(self.btn_history_print, "report")
        app.set_button_role(self.btn_delete, "danger")
        buttons.addWidget(self.btn_open)
        buttons.addWidget(self.btn_history_save)
        buttons.addWidget(self.btn_history_xlsx)
        buttons.addWidget(self.btn_history_print)
        buttons.addWidget(self.btn_delete)
        buttons.addStretch(1)
        layout.addWidget(buttons_card)
        self.tabs.addTab(tab, "Historial de reportes")

        self.search_edit.textChanged.connect(self.filter_history)
        self.btn_history_refresh.clicked.connect(self.load_rows)
        self.btn_open.clicked.connect(self.open_selected)
        self.btn_history_save.clicked.connect(self.save_selected_report_copy)
        self.btn_history_xlsx.clicked.connect(self.export_selected_report_xlsx)
        self.btn_history_print.clicked.connect(self.print_selected_report)
        self.btn_delete.clicked.connect(self.delete_selected_report)
        self.table.itemDoubleClicked.connect(self.open_selected)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        self.table.itemSelectionChanged.connect(self._update_report_history_actions)
        self._update_report_history_actions()

    def _update_report_history_actions(self):
        enabled = selected_table_row(self.table) is not None
        for button in (
            self.btn_open,
            self.btn_history_save,
            self.btn_history_xlsx,
            self.btn_history_print,
            self.btn_delete,
        ):
            button.setEnabled(enabled)

    def update_dashboard_period(self, _definition=None, refresh=True):
        self._update_dashboard_compare_summary()
        self._mark_dashboard_stale()
        if refresh:
            self.dashboard_status.setText("Período ajustado. Pulsa Actualizar panel para aplicarlo.")

    def _dashboard_compare_toggled(self, checked):
        self.btn_dashboard_compare.setText(
            "✓ Comparación activada" if checked else "Comparar período actual"
        )
        app.set_button_role(self.btn_dashboard_compare, "report" if checked else "neutral")
        self._update_dashboard_compare_summary()
        self._mark_dashboard_stale()

    def _update_dashboard_compare_summary(self):
        if not hasattr(self, "dashboard_compare_summary"):
            return
        checked = self.btn_dashboard_compare.isChecked()
        self.dashboard_compare_summary.setVisible(checked)
        if checked:
            definition = self.dashboard_period_selector.definition()
            self.dashboard_compare_summary.setText(
                f"Comparando: {definition['period_label']} "
                f"({self._display_iso_date(definition['start_date'])}–"
                f"{self._display_iso_date(definition['end_date'])}) contra "
                f"{definition['comparison_label']} "
                f"({self._display_iso_date(definition['comparison_start'])}–"
                f"{self._display_iso_date(definition['comparison_end'])})"
            )

    def _toggle_dashboard_advanced(self, checked):
        self.dashboard_advanced_box.setVisible(checked)
        self._update_dashboard_filter_preview()
        self.btn_dashboard_advanced.setText(
            ("▾ Más filtros" if checked else "▸ Más filtros") + self._advanced_filter_count_text()
        )

    def _advanced_filter_count(self):
        return sum((
            self.dashboard_category.currentIndex() > 0,
            self.dashboard_granularity.currentIndex() > 0,
        ))

    def _advanced_filter_count_text(self):
        count = self._advanced_filter_count()
        return f" · {count} activo{'s' if count != 1 else ''}" if count else ""

    @staticmethod
    def _join_filter_values(values):
        values = list(values)
        if len(values) <= 1:
            return "".join(values)
        return ", ".join(values[:-1]) + " y " + values[-1]

    def _selection_preview(self, selector, all_text, subject):
        values = selector.selected_values()
        if not values:
            return all_text
        joined = self._join_filter_values(values)
        if selector.mode() == "exclude":
            return f"{all_text} excepto {joined}"
        return f"{subject}: {joined}"

    def _period_preview(self):
        return self.dashboard_period_selector.definition()["period_label"]

    @staticmethod
    def _display_iso_date(value):
        parsed = QDate.fromString(str(value or ""), "yyyy-MM-dd")
        return parsed.toString("dd/MM/yyyy") if parsed.isValid() else str(value or "")

    def _update_dashboard_filter_preview(self):
        if not hasattr(self, "dashboard_filter_summary"):
            return
        ars_text = self._selection_preview(self.dashboard_ars, "Todas las ARS", "ARS")
        users_text = self._selection_preview(
            self.dashboard_user, "Todos los facturadores", "Facturadores"
        )
        coverage_text = {
            "Todas": "Todas las coberturas",
            "Asegurados": "Solo asegurados",
            "No asegurados": "Solo no asegurados",
        }.get(self.dashboard_coverage.currentText(), self.dashboard_coverage.currentText())
        advanced_count = self._advanced_filter_count()
        advanced_text = (
            f"{advanced_count} filtro{'s' if advanced_count != 1 else ''} adicional"
            f"{'es' if advanced_count != 1 else ''}"
            if advanced_count else "Sin filtros adicionales"
        )
        self.dashboard_filter_summary.setText(
            f"Mostrando: {self._period_preview()} · {self.dashboard_analysis.currentText()} · "
            f"{ars_text} · {users_text} · "
            f"{coverage_text} · {advanced_text}"
        )
        self.btn_dashboard_advanced.setText(
            ("▾ Más filtros" if self.btn_dashboard_advanced.isChecked() else "▸ Más filtros")
            + self._advanced_filter_count_text()
        )

    def _dashboard_previous_period(self):
        definition = self.dashboard_period_selector.definition()
        return (
            QDate.fromString(definition["comparison_start"], "yyyy-MM-dd"),
            QDate.fromString(definition["comparison_end"], "yyyy-MM-dd"),
        )

    def _dashboard_trend_granularity(self):
        selected = self.dashboard_granularity.currentText()
        explicit = {"Diario": "day", "Semanal": "week", "Mensual": "month"}
        if selected in explicit:
            return explicit[selected]
        definition = self.dashboard_period_selector.definition()
        start = QDate.fromString(definition["start_date"], "yyyy-MM-dd")
        end = QDate.fromString(definition["end_date"], "yyyy-MM-dd")
        days = start.daysTo(end) + 1
        return "day" if days <= 45 else "week" if days <= 180 else "month"

    def refresh_dashboard(self, *_args):
        if not self._ensure_panel_access():
            return
        if self._dashboard_worker and self._dashboard_worker.isRunning():
            return
        definition = self.dashboard_period_selector.definition()
        start_date = definition["start_date"]
        end_date = definition["end_date"]
        if end_date < start_date:
            app.FloatingToast("La fecha final no puede ser anterior a la inicial", self, is_error=True).show()
            return
        previous_start, previous_end = self._dashboard_previous_period()
        parameters = (
            start_date,
            end_date,
            self.dashboard_ars.filter_data(),
            self.dashboard_user.filter_data(),
            "Todos los medicamentos",
            self.dashboard_category.currentText(),
            self._dashboard_trend_granularity(),
            self.dashboard_coverage.currentText(),
            self.btn_dashboard_compare.isChecked(),
            previous_start.toString("yyyy-MM-dd"),
            previous_end.toString("yyyy-MM-dd"),
            self.dashboard_analysis.currentData(),
        )
        self._set_dashboard_busy(True, "Consultando y agrupando los datos...")
        worker = DashboardLoadWorker(parameters, self)
        self._dashboard_worker = worker
        worker.loaded.connect(self._dashboard_loaded)
        worker.failed.connect(self._dashboard_failed)
        worker.finished.connect(lambda: self._set_dashboard_busy(False))
        worker.start()

    def _dashboard_loaded(self, data):
        data["period"] = copy.deepcopy(self.dashboard_period_selector.definition())
        try:
            data["shift_billing"] = app.load_current_shift_billing_summary()
        except Exception as exc:
            data["shift_billing"] = {}
            app.write_runtime_log(f"Resumen operativo del turno: {exc}")
        self.dashboard_data = data
        self._dashboard_snapshot_record_id = None
        self.render_dashboard()
        has_data = bool(
            data.get("summary", {}).get("receipts")
            or data.get("shift_billing", {}).get("admitted")
        )
        self.dashboard_results_tabs.setVisible(has_data)
        self.dashboard_results_state.setVisible(not has_data)
        if not has_data:
            self.dashboard_results_state.setText(
                "No se encontraron recibos para el período y los filtros seleccionados. "
                "Ajusta la consulta y pulsa Actualizar panel."
            )
            self._set_dashboard_state_style("warning")
        self.dashboard_status.setText(
            f"Datos actualizados: {datetime.now():%d/%m/%Y %H:%M:%S}"
        )

    def _dashboard_failed(self, error):
        self.dashboard_data = None
        self.dashboard_results_tabs.setVisible(False)
        self.dashboard_results_state.setVisible(True)
        self.dashboard_results_state.setText(
            "No fue posible cargar las estadísticas. Verifica la conexión e inténtalo nuevamente. "
            "Código: PANEL-DATA-001"
        )
        self._set_dashboard_state_style("error")
        self.dashboard_status.setText("No fue posible actualizar el panel.")
        self.dashboard_guide.setText(
            "No se pudieron cargar las estadísticas. Verifica la conexión y vuelve a intentarlo. "
            "Código: PANEL-DATA-001"
        )
        app.write_runtime_log(f"Panel de estadísticas [PANEL-DATA-001]: {error}")

    def _set_dashboard_busy(self, busy, message=None):
        self.btn_dashboard_refresh.setEnabled(not busy)
        self.btn_dashboard_compare.setEnabled(not busy)
        self.btn_dashboard_advanced.setEnabled(not busy)
        self.btn_dashboard_clear.setEnabled(not busy)
        can_export = bool(not busy and self.dashboard_data)
        self.btn_export_excel.setEnabled(can_export)
        self.btn_export_panel_pdf.setEnabled(can_export)
        self.btn_dashboard_export.setEnabled(can_export)
        self.btn_print_comparison.setEnabled(
            bool(can_export and self.btn_dashboard_compare.isChecked()
                 and self.dashboard_data.get("previous", {}).get("receipts"))
            if self.dashboard_data else False
        )
        self.dashboard_period_selector.setEnabled(not busy)
        for _label, field in self.dashboard_filter_fields:
            field.setEnabled(not busy)
        for field in (
            self.dashboard_comparison_metric,
            self.dashboard_evolution_metric,
        ):
            field.setEnabled(not busy)
        if message:
            self.dashboard_status.setText(message)
        if busy:
            self.dashboard_results_state.setVisible(True)
            self.dashboard_results_state.setText(
                message or "Cargando y organizando los resultados del período seleccionado..."
            )
            self._set_dashboard_state_style("info")
            if not self.dashboard_data:
                self.dashboard_results_tabs.setVisible(False)
        elif self.dashboard_data and (
            self.dashboard_data.get("summary", {}).get("receipts")
            or self.dashboard_data.get("shift_billing", {}).get("admitted")
        ):
            self.dashboard_results_state.setVisible(False)
            self.dashboard_results_tabs.setVisible(True)

    def clear_dashboard_filters(self):
        today = QDate.currentDate()
        self.dashboard_period_selector.period_type.setCurrentText("Mensual")
        self.dashboard_period_selector.month.setCurrentIndex(today.month() - 1)
        self.dashboard_period_selector.year.setValue(today.year())
        self.dashboard_ars.clear_selection()
        self.dashboard_user.clear_selection()
        self.dashboard_ars.set_mode("include")
        self.dashboard_user.set_mode("include")
        self.dashboard_analysis.setCurrentIndex(0)
        self.dashboard_coverage.setCurrentIndex(0)
        self.dashboard_category.setCurrentIndex(0)
        self.dashboard_granularity.setCurrentIndex(0)
        self.btn_dashboard_advanced.setChecked(False)
        self.btn_dashboard_compare.setChecked(False)
        self.dashboard_comparison_metric.setCurrentIndex(0)
        self.dashboard_evolution_metric.setCurrentIndex(0)
        self.update_dashboard_period(refresh=False)
        self.refresh_dashboard()

    def _mark_dashboard_stale(self, *_args):
        self._update_dashboard_filter_preview()
        if self._dashboard_worker and self._dashboard_worker.isRunning():
            return
        self.btn_export_excel.setEnabled(False)
        self.btn_export_panel_pdf.setEnabled(False)
        self.btn_dashboard_export.setEnabled(False)
        self.btn_print_comparison.setEnabled(False)
        self.dashboard_status.setText("Filtros modificados. Pulsa Actualizar panel para aplicarlos.")
        self.dashboard_results_state.setVisible(True)
        self.dashboard_results_state.setText(
            "Los filtros cambiaron. Los resultados visibles corresponden a la consulta anterior; "
            "pulsa Actualizar panel para aplicar los cambios."
        )
        self._set_dashboard_state_style("warning")
        if self.dashboard_data:
            self._arrange_dashboard_charts()

    def _comparison_metric_key(self):
        return "receipts" if self.dashboard_comparison_metric.currentText() == "Cantidad de recibos" else "total"

    def _evolution_metric_key(self):
        text = self.dashboard_evolution_metric.currentText()
        if text == "Total de recibos":
            return "receipts"
        if text == "Promedio por recibo":
            return "average"
        return "total"

    def render_dashboard(self, *_args):
        data = self.dashboard_data
        if not data:
            return
        summary = data["summary"]
        filters = data.get("filters", {})
        self.kpi_receipts._title_label.setText(filters.get("receipt_label", "TOTAL DE RECIBOS"))
        self.kpi_total._title_label.setText(filters.get("total_label", "TOTAL EMITIDO"))
        self.kpi_total.setText(f"RD$ {summary['total']:,.2f}")
        self.kpi_receipts.setText(f"{summary['receipts']:,}")
        self.kpi_average.setText(f"RD$ {summary['average']:,.2f}")
        self.kpi_room.setText(f"RD$ {summary.get('room', 0):,.2f}")

        shift = data.get("shift_billing") or {}
        shift_rows = list(shift.get("by_ars") or [])
        self.shift_summary_box.setVisible(bool(shift_rows))
        self.shift_summary_table.setRowCount(len(shift_rows))
        for row_index, row in enumerate(shift_rows):
            values = [
                row.get("ars", ""), row.get("admitted", 0),
                row.get("invoiced", 0), row.get("pending", 0),
                row.get("correction", 0),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column:
                    item.setTextAlignment(Qt.AlignCenter)
                self.shift_summary_table.setItem(row_index, column, item)
        self.shift_summary_text.setText(
            f"Turno actual: {shift.get('admitted', 0)} pacientes admitidos · "
            f"{shift.get('invoiced', 0)} facturados · "
            f"{shift.get('pending', 0)} pendientes de facturación · "
            f"{shift.get('correction', 0)} requieren corrección.  "
            f"Facturados hoy desde listados anteriores: "
            f"{shift.get('previous_day_invoiced', 0)} "
            f"(RD$ {shift.get('previous_day_total', 0):,.2f})."
        )

        previous = data.get("previous") or {}
        comparison_enabled = bool(data.get("filters", {}).get("compare_previous"))
        self.dashboard_comparison_table.setRowCount(0)
        self.dashboard_categories_comparison.setRowCount(0)

        def display_date(value):
            try:
                return datetime.strptime(value, "%Y-%m-%d").strftime("%d/%m/%Y")
            except (TypeError, ValueError):
                return str(value or "")

        def money_text(value, signed=False):
            value = float(value or 0)
            if signed:
                sign = "+" if value > 0 else "-" if value < 0 else ""
                return f"{sign}RD$ {abs(value):,.2f}"
            return f"RD$ {value:,.2f}"

        def variation_style(value):
            if value is None or abs(value) < 0.0001:
                return "•", QColor("#66788A"), QColor("#EEF2F6")
            if value > 0:
                return "▲", QColor("#0B7A5A"), QColor("#E6F5EF")
            return "▼", QColor("#C62828"), QColor("#FDECEC")

        if comparison_enabled and previous.get("receipts", 0):
            self.dashboard_comparison_table.setVisible(True)
            self.dashboard_categories_comparison_box.setVisible(True)
            metric_specs = [
                ("Recibos", "receipts", False),
                (filters.get("total_label", "Total emitido").title(), "total", True),
                ("Promedio por recibo", "average", True),
                ("Sala de emergencia", "room", True),
            ]
            period = data.get("period", {})
            self.dashboard_comparison_periods.setText(
                f"Actual: {period.get('period_label', 'Período actual')} · "
                f"{display_date(data['start_date'])} al {display_date(data['end_date'])}\n"
                f"Anterior: {period.get('comparison_label', 'Período anterior')} · "
                f"{display_date(data['previous_start'])} al {display_date(data['previous_end'])}"
            )
            self.dashboard_comparison_table.setRowCount(len(metric_specs))
            for row_index, (label, key, currency) in enumerate(metric_specs):
                current_value = float(summary.get(key, 0))
                previous_value = float(previous.get(key, 0))
                difference = current_value - previous_value
                variation = difference / previous_value * 100 if previous_value else None
                icon, color, background = variation_style(variation)
                values = [
                    label,
                    money_text(current_value) if currency else f"{int(current_value):,}",
                    money_text(previous_value) if currency else f"{int(previous_value):,}",
                    money_text(difference, signed=True) if currency else f"{difference:+,.0f}",
                    f"{icon} {variation:+.1f}%" if variation is not None else "• Sin base",
                ]
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setTextAlignment(
                        Qt.AlignLeft | Qt.AlignVCenter if column == 0
                        else Qt.AlignRight | Qt.AlignVCenter
                    )
                    if column in (3, 4):
                        item.setForeground(color)
                        item.setBackground(background)
                        font = item.font(); font.setBold(True); item.setFont(font)
                    self.dashboard_comparison_table.setItem(row_index, column, item)
                self.dashboard_comparison_table.setRowHeight(row_index, 36)

            category_rows = data.get("category_comparison", [])
            self.dashboard_categories_comparison.setRowCount(len(category_rows))
            self.dashboard_categories_comparison.setMinimumHeight(
                max(130, 42 + len(category_rows) * 32)
            )
            for row_index, row in enumerate(category_rows):
                current_value = float(row.get("current", 0))
                previous_value = float(row.get("previous", 0))
                variation = (
                    (current_value - previous_value) / previous_value * 100
                    if previous_value else None
                )
                icon, color, background = variation_style(variation)
                label_item = QTableWidgetItem(str(row.get("label", "")))
                variation_item = QTableWidgetItem(
                    f"{icon} {variation:+.1f}%" if variation is not None else "• Sin base comparable"
                )
                variation_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                variation_item.setForeground(color)
                variation_item.setBackground(background)
                font = variation_item.font(); font.setBold(True); variation_item.setFont(font)
                self.dashboard_categories_comparison.setItem(row_index, 0, label_item)
                self.dashboard_categories_comparison.setItem(row_index, 1, variation_item)
                self.dashboard_categories_comparison.setRowHeight(row_index, 32)
            self.dashboard_comparison_panel.setVisible(True)
        elif comparison_enabled:
            self.dashboard_comparison_periods.setText(
                "No existen datos en el período anterior para realizar una comparación válida."
            )
            self.dashboard_comparison_table.setVisible(False)
            self.dashboard_categories_comparison_box.setVisible(False)
            self.dashboard_comparison_panel.setVisible(True)
        else:
            self.dashboard_comparison_panel.setVisible(False)

        comparison_metric = self._comparison_metric_key()
        evolution_metric = self._evolution_metric_key()
        show_ars_comparison = bool(data.get("show_ars_comparison"))
        comparison_rows = list(data.get("summary_table", [])) if show_ars_comparison else []
        percentage_key = "receipt_percentage" if comparison_metric == "receipts" else "money_percentage"
        comparison_rows.sort(key=lambda row: row.get(percentage_key, 0), reverse=True)
        comparison_entries = [(row["label"], row.get(percentage_key, 0) * 100) for row in comparison_rows]
        trend_entries = [(row["label"], row.get(evolution_metric, 0)) for row in data["trend"]]
        category_entries = [(row["label"], row["total"]) for row in data["categories"]]
        distribution_entries = [
            (row["label"], row["total"]) for row in data.get("category_distribution", data["categories"])
        ]
        coverage_rows = list(data.get("coverage", []))
        coverage_total = sum(row.get("receipts", 0) for row in coverage_rows)
        coverage_entries = [
            (row["label"], row.get("receipts", 0) / coverage_total * 100 if coverage_total else 0)
            for row in coverage_rows
        ]
        evolution_currency = evolution_metric in ("total", "average")
        self.comparison_chart.set_entries(comparison_entries, percent=True)
        self.category_bar_chart.set_entries(category_entries, currency=True)
        self.line_chart.set_entries(trend_entries, currency=evolution_currency)
        self.donut_chart.set_entries(distribution_entries)
        self.coverage_chart.set_entries(coverage_entries, percent=True)
        self.comparison_box.setTitle("Distribución porcentual por ARS")
        granularity_title = {"day": "diaria", "week": "semanal", "month": "mensual"}.get(
            data.get("filters", {}).get("trend_granularity"), "temporal"
        )
        self.line_box.setTitle(f"Evolución {granularity_title}")
        self.coverage_box.setVisible(bool(coverage_rows))
        self.comparison_box.setVisible(show_ars_comparison)
        self.dashboard_table_box.setVisible(show_ars_comparison)
        self.dashboard_results_tabs.setTabVisible(
            self.dashboard_comparison_tab_index, comparison_enabled
        )
        self.dashboard_results_tabs.setTabVisible(
            self.dashboard_detail_tab_index, show_ars_comparison
        )

        data["comparison"] = comparison_rows
        data["view"] = {
            "show_ars_comparison": show_ars_comparison,
            "ars_metric": comparison_metric,
            "ars_metric_label": self.dashboard_comparison_metric.currentText(),
            "evolution_metric": evolution_metric,
            "evolution_label": self.dashboard_evolution_metric.currentText(),
            "coverage_visible": bool(coverage_rows),
        }
        self.btn_print_comparison.setEnabled(
            bool(comparison_enabled and previous.get("receipts", 0))
        )
        self._arrange_dashboard_charts()

        self.dashboard_table.setRowCount(0)
        for row in data.get("summary_table", []):
            table_row = self.dashboard_table.rowCount()
            self.dashboard_table.insertRow(table_row)
            values = [row["label"], f"RD$ {row['total']:,.2f}", f"{row['receipts']:,}",
                      f"{row['money_percentage'] * 100:.1f}%",
                      f"{row['receipt_percentage'] * 100:.1f}%",
                      f"RD$ {row['average']:,.2f}"]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column >= 1:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.dashboard_table.setItem(table_row, column, item)

        best_period = max(data["trend"], key=lambda row: row.get(evolution_metric, 0), default=None)
        best_category = max(data["categories"], key=lambda row: row["total"], default=None)
        best_group = max(comparison_rows, key=lambda row: row.get(percentage_key, 0), default=None)
        sentences = [
            f"Entre {data['start_date']} y {data['end_date']} se emitieron "
            f"{summary['receipts']:,} recibos por RD$ {summary['total']:,.2f}."
        ]
        if best_period:
            sentences.append(
                f"El día con mayor {self.dashboard_evolution_metric.currentText().lower()} "
                f"fue {best_period['label']}."
            )
        if best_category:
            sentences.append(
                f"La categoría con mayor peso económico fue {best_category['label']} "
                f"con RD$ {best_category['total']:,.2f} "
                f"({best_category.get('percentage', 0) * 100:.1f}% del total por categorías)."
            )
        if best_group:
            sentences.append(
                f"La ARS con mayor participación según {self.dashboard_comparison_metric.currentText().lower()} "
                f"fue {best_group['label']} con {best_group[percentage_key] * 100:.1f}%."
            )
        uninsured = next((row for row in coverage_rows if row["label"] == "No asegurados"), None)
        if uninsured and coverage_total:
            sentences.append(
                f"Las atenciones no aseguradas fueron {uninsured['receipts']:,}, "
                f"equivalentes al {uninsured['receipts'] / coverage_total * 100:.1f}% del período."
            )
        self.dashboard_guide.setText(" ".join(sentences))
        self._update_dashboard_filter_preview()

    def _metric_text(self, value, currency):
        return f"RD$ {float(value):,.2f}" if currency else f"{int(value):,} recibos"

    def _arrange_dashboard_charts(self):
        compact = getattr(self, "_dashboard_compact", False)
        show_ars = bool(
            self.dashboard_data and self.dashboard_data.get("view", {}).get("show_ars_comparison")
        )
        show_coverage = bool(
            self.dashboard_data and self.dashboard_data.get("view", {}).get("coverage_visible")
        )
        for widget in self._dashboard_chart_widgets:
            self.dashboard_charts_layout.removeWidget(widget)
        if compact:
            row = 0
            for widget in (self.donut_box, self.category_box):
                self.dashboard_charts_layout.addWidget(widget, row, 0)
                row += 1
            if show_ars:
                self.dashboard_charts_layout.addWidget(self.comparison_box, row, 0)
                row += 1
            if show_coverage:
                self.dashboard_charts_layout.addWidget(self.coverage_box, row, 0)
        else:
            self.dashboard_charts_layout.addWidget(self.donut_box, 0, 0)
            self.dashboard_charts_layout.addWidget(self.category_box, 0, 1)
            if show_ars:
                self.dashboard_charts_layout.addWidget(self.comparison_box, 1, 0, 1, 2)
                next_row = 2
            else:
                next_row = 1
            if show_coverage:
                self.dashboard_charts_layout.addWidget(self.coverage_box, next_row, 0, 1, 2)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "dashboard_charts_layout"):
            return
        compact = self.width() < 1080
        if compact == getattr(self, "_dashboard_compact", None):
            return
        self._dashboard_compact = compact
        self._arrange_dashboard_filters(compact)
        for card in self.dashboard_kpi_cards:
            self.dashboard_kpi_layout.removeWidget(card)
        for index, card in enumerate(self.dashboard_kpi_cards):
            row, column = divmod(index, 2 if compact else 4)
            self.dashboard_kpi_layout.addWidget(card, row, column)
        self._arrange_dashboard_charts()

    def shutdown_for_logout(self):
        self._logout_shutdown = True
        for worker in (self._dashboard_worker, self._dashboard_export_worker):
            if worker and worker.isRunning():
                worker.requestInterruption()
                if not worker.wait(5000):
                    worker.terminate()
                    worker.wait(1000)

    def closeEvent(self, event):
        active = any(
            worker and worker.isRunning()
            for worker in (self._dashboard_worker, self._dashboard_export_worker)
        )
        if active and not getattr(self, "_logout_shutdown", False):
            QMessageBox.information(
                self,
                "Operación en curso",
                "Espera a que termine la consulta o exportación antes de cerrar esta ventana.",
            )
            event.ignore()
            return
        super().closeEvent(event)

    def update_report_preview(self, *_args):
        if not hasattr(self, "report_preview"):
            return
        definition = self.report_period_selector.definition()
        ars_text = self._selection_preview(self.ars_filter, "Todas las ARS", "ARS")
        user_text = self._selection_preview(
            self.user_filter, "Todos los facturadores", "Facturadores"
        )
        analysis = analysis_definition(self.report_analysis.currentData())
        self.report_preview.setText(
            f"Período: {definition['period_label']}\n"
            f"Fechas exactas: {self._display_iso_date(definition['start_date'])} al "
            f"{self._display_iso_date(definition['end_date'])}\n"
            f"ARS: {ars_text}\nFacturadores: {user_text}\n"
            f"Cobertura: {self.report_coverage.currentText()}\n"
            f"Base financiera: {analysis['label']}\n"
            f"Criterio de fecha: {DATE_BASIS_LABELS[analysis['date_basis']]}"
        )

    def generate_selected_report(self):
        if self._report_generation_in_progress:
            return
        definition = self.report_period_selector.definition()
        start_date = definition["start_date"]
        end_date = definition["end_date"]
        ars_filter = self.ars_filter.filter_data()
        user_filter = self.user_filter.filter_data()
        analysis_type = self.report_analysis.currentData()
        coverage = self.report_coverage.currentText()
        if end_date < start_date:
            app.FloatingToast("Fechas inválidas", self, is_error=True).show()
            return
        self._report_generation_in_progress = True
        self.btn_generate.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if definition["period_type"] == "Diario":
                path = app.generate_daily_report_pdf(
                    start_date, self.current_user["username"], None, ars_filter, user_filter,
                    analysis_type, coverage,
                    self.current_user.get("user_id") or self.current_user.get("id"),
                )
            else:
                path = app.generate_period_report_pdf(
                    definition["period_label"], start_date, end_date,
                    self.current_user["username"], None, ars_filter, user_filter,
                    period_metadata=definition,
                    analysis_type=analysis_type,
                    coverage=coverage,
                    generated_by_user_id=(
                        self.current_user.get("user_id") or self.current_user.get("id")
                    ),
                )
            if not path:
                QMessageBox.information(self, "Reportes", "No hay datos para ese período.")
                return
            self.load_rows()
            app.FloatingToast("✅ Reporte generado", self).show()
            if not app.open_file_path(path):
                QMessageBox.warning(
                    self, "Reportes",
                    f"El reporte se generó, pero no se pudo abrir automáticamente:\n{path}",
                )
        except app.EmptyReportDatasetError as exc:
            QMessageBox.information(self, "Reportes", str(exc))
        except Exception as exc:
            technical = app._sanitize_audit_details(traceback.format_exc())
            app.write_runtime_log(
                "generate_selected_report "
                f"analysis={analysis_type} range={start_date}:{end_date} "
                f"error={type(exc).__name__}: {exc}\n{technical}"
            )
            QMessageBox.critical(self, "Reportes", f"No se pudo generar el reporte:\n{exc}")
        finally:
            QApplication.restoreOverrideCursor()
            self.btn_generate.setEnabled(True)
            self._report_generation_in_progress = False

    def load_rows(self):
        try:
            super().load_rows()
        except Exception as exc:
            self.history_count.setText(
                "No se pudo cargar el historial. Pulsa Actualizar."
            )
            app.write_runtime_log(f"Historial de reportes error={type(exc).__name__}")
            return
        for row in range(self.table.rowCount()):
            raw_type = self.table.item(row, 0).text() if self.table.item(row, 0) else "Reporte PDF"
            raw_json = self.table.item(row, 6).text() if self.table.item(row, 6) else "{}"
            try:
                metadata = json.loads(raw_json or "{}")
            except (TypeError, ValueError, json.JSONDecodeError):
                metadata = {}
            period = metadata.get("period") or metadata.get("_period") or {}
            is_comparison = raw_type.startswith("Reporte comparativo")
            display_type = "Comparativo" if is_comparison else (
                "Diario" if raw_type.startswith("Diario") else "Reporte PDF"
            )
            current_period = period.get("period_label") or raw_type.split(" (")[0]
            compared_period = period.get("comparison_label", "") if is_comparison else ""
            type_item = QTableWidgetItem(display_type)
            type_item.setToolTip(raw_type)
            current_item = QTableWidgetItem(current_period)
            current_item.setToolTip(current_period)
            compared_item = QTableWidgetItem(compared_period or "No aplica")
            compared_item.setToolTip(compared_period or "Este reporte no es comparativo")
            self.table.setItem(row, 0, type_item)
            self.table.setItem(row, 9, current_item)
            self.table.setItem(row, 10, compared_item)
            self.table.setRowHeight(row, 34)
        self.filter_history(self.search_edit.text())

    def _selected_report_path(self, action="open"):
        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un reporte", self, is_error=True).show()
            return ""
        stored_path = (
            self.table.item(row, 5).text().strip()
            if self.table.item(row, 5) else ""
        )
        source_table = (
            self.table.item(row, 8).text().strip()
            if self.table.item(row, 8) else ""
        )
        record_item = self.table.item(row, 7)
        source_key_value = (
            str(record_item.data(Qt.UserRole) or record_item.text()).strip()
            if record_item else ""
        )
        try:
            return app.resolve_report_document(
                source_table,
                source_key_value,
                action,
                os.path.basename(stored_path),
            )
        except Exception as exc:
            QMessageBox.warning(self, "Reportes", str(exc))
            return ""

    def save_selected_report_copy(self):
        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un reporte", self, is_error=True).show()
            return
        _source_table, _source_key_value, filename_hint = self._selected_report_reference(row)
        destination, _ = QFileDialog.getSaveFileName(
            self,
            "Guardar una copia del reporte",
            os.path.basename(filename_hint) or "reporte_historico.pdf",
            "PDF (*.pdf)",
        )
        if not destination:
            return
        if not destination.lower().endswith(".pdf"):
            destination += ".pdf"
        self._render_selected_report_async(
            "save_copy",
            lambda path: self._save_prepared_report_copy(path, destination),
        )

    def _save_prepared_report_copy(self, path: str, destination: str):
        try:
            shutil.copy2(path, destination)
            app.FloatingToast("Copia del reporte guardada", self).show()
        except Exception as exc:
            QMessageBox.critical(self, "Guardar copia", f"No se pudo guardar la copia:\n{exc}")

    def print_selected_report(self):
        self._render_selected_report_async(
            "preview_print", self._show_prepared_report_print
        )

    def _show_prepared_report_print(self, path: str):
        self._report_document_open_ready(path)

    def _render_selected_report_async(self, action: str, ready_handler):
        row = self.table.currentRow()
        if row < 0:
            app.FloatingToast("Selecciona un reporte", self, is_error=True).show()
            return
        if self._report_document_worker and self._report_document_worker.isRunning():
            app.FloatingToast("El reporte se está preparando", self).show()
            return
        source_table, source_key_value, filename_hint = self._selected_report_reference(row)
        worker = app.ReportDocumentOpenWorker(
            source_table, source_key_value, filename_hint, self
        )
        self._report_document_worker = worker
        worker.ready.connect(ready_handler)
        worker.failed.connect(self._report_document_open_failed)
        worker.finished.connect(self._report_document_open_finished)
        worker.start()

    def show_context_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        self.table.selectRow(row)
        menu = QMenu(self)
        actions = [
            ("Abrir PDF", self.open_selected),
            ("Guardar una copia", self.save_selected_report_copy),
            ("Exportar Excel", self.export_selected_report_xlsx),
            ("Vista previa e imprimir", self.print_selected_report),
        ]
        for label, callback in actions:
            action = menu.addAction(label)
            action.triggered.connect(callback)
        menu.addSeparator()
        delete_action = menu.addAction("Eliminar reporte")
        delete_action.triggered.connect(self.delete_selected_report)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def filter_history(self, text):
        app.filter_table_widget(self.table, text)
        visible = sum(not self.table.isRowHidden(row) for row in range(self.table.rowCount()))
        self.history_count.setText(
            f"{visible:,} de {self.table.rowCount():,} reportes"
            if visible
            else "No hay reportes que coincidan."
        )
        self.report_inspector.refresh()
        self._update_report_history_actions()

    def export_dashboard_excel(self):
        if not self._ensure_panel_access() or not self.dashboard_data:
            if self.panel_access and not self.dashboard_data:
                app.FloatingToast("Actualiza el panel antes de exportar", self, is_error=True).show()
            return
        default_name = f"panel_estadistico_{self.dashboard_data['start_date']}_{self.dashboard_data['end_date']}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Exportar panel a Excel", default_name, "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        self._start_dashboard_export("xlsx", path)

    def print_dashboard_comparison(self):
        if not self._ensure_panel_access() or not self.dashboard_data:
            app.FloatingToast("Actualiza el panel antes de imprimir", self, is_error=True).show()
            return
        if not self.btn_dashboard_compare.isChecked():
            app.FloatingToast("Activa la comparación y actualiza el panel", self, is_error=True).show()
            return
        if not self.dashboard_data.get("previous", {}).get("receipts"):
            app.FloatingToast(
                "No existen datos en el período anterior para imprimir una comparación válida",
                self,
                is_error=True,
            ).show()
            return
        try:
            snapshot = copy.deepcopy(self.dashboard_data)
            path = app.generate_comparison_report_pdf(
                snapshot,
                self.current_user.get("username", "Usuario"),
                self.current_user.get("user_id") or self.current_user.get("id"),
            )
            self.load_rows()
            app.ComparisonPdfDialog(path, self).exec()
        except Exception as exc:
            app.write_runtime_log(f"Reporte comparativo: {exc}")
            QMessageBox.critical(
                self, "Imprimir comparación", f"No se pudo generar el reporte comparativo:\n{exc}"
            )

    def export_dashboard_pdf(self):
        if not self._ensure_panel_access() or not self.dashboard_data:
            if self.panel_access and not self.dashboard_data:
                app.FloatingToast("Actualiza el panel antes de exportar", self, is_error=True).show()
            return
        default_name = f"panel_estadistico_{self.dashboard_data['start_date']}_{self.dashboard_data['end_date']}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Exportar panel a PDF", default_name, "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        self._start_dashboard_export("pdf", path)

    def _ensure_dashboard_report_snapshot(self) -> int:
        """Create one immutable history entry for the currently loaded panel."""
        if self._dashboard_snapshot_record_id:
            return int(self._dashboard_snapshot_record_id)
        data = copy.deepcopy(self.dashboard_data or {})
        if not data:
            raise ReportDocumentError("No hay datos del panel para conservar.")
        start_date = str(data.get("start_date") or "")
        end_date = str(data.get("end_date") or start_date)
        generated_by = str(self.current_user.get("username") or "Sistema")
        title = service_area.area_title("PANEL DE REPORTES Y GRÁFICOS")
        context = {
            "mode": "panel",
            "title": title,
            "subtitle": f"Período analizado: {start_date} al {end_date}",
            "generated_by": generated_by,
            "generated_at": app.now_str(),
            "data": data,
            "ars_metric": data.get("view", {}).get("ars_metric", "total"),
            "evolution_metric": data.get("view", {}).get("evolution_metric", "total"),
            "landscape": True,
        }
        record_id = app.save_report_history(
            "Panel estadístico",
            start_date,
            end_date,
            f"panel_estadistico_{start_date}_{end_date}.pdf",
            data,
            generated_by,
            context,
            generated_by_user_id=(
                self.current_user.get("user_id") or self.current_user.get("id")
            ),
            created_from_module="panel_estadistico",
        )
        self._dashboard_snapshot_record_id = int(record_id)
        return int(record_id)

    def _start_dashboard_export(self, mode, path):
        if self._dashboard_export_worker and self._dashboard_export_worker.isRunning():
            app.FloatingToast("Ya existe una exportación en proceso", self, is_error=True).show()
            return
        self.render_dashboard()
        try:
            source_key_value = str(self._ensure_dashboard_report_snapshot())
        except Exception as exc:
            QMessageBox.warning(
                self,
                "Exportar panel",
                f"No fue posible conservar el snapshot del reporte:\n{exc}",
            )
            return
        self._set_dashboard_busy(
            True,
            "Creando el archivo Excel..." if mode == "xlsx" else "Creando el PDF institucional...",
        )
        worker = DashboardExportWorker(
            mode,
            copy.deepcopy(self.dashboard_data),
            path,
            self.current_user.get("username", "Sistema"),
            app.LOGO_PATH or "",
            self,
            source_table="report_history",
            source_key_value=source_key_value,
        )
        self._dashboard_export_worker = worker
        worker.exported.connect(
            lambda result: self._dashboard_exported(result, mode)
        )
        worker.failed.connect(
            lambda error: self._dashboard_export_failed(error, mode)
        )
        worker.finished.connect(lambda: self._set_dashboard_busy(False))
        worker.start()

    def _dashboard_exported(self, result, mode):
        label = "Excel" if mode == "xlsx" else "PDF"
        self.dashboard_status.setText(f"Exportación {label} completada: {datetime.now():%H:%M:%S}")
        app.FloatingToast(f"✅ Panel exportado a {label}", self).show()
        app.open_file_path(result)

    def _dashboard_export_failed(self, error, mode):
        code = "PANEL-XLSX-001" if mode == "xlsx" else "PANEL-PDF-001"
        label = "Excel" if mode == "xlsx" else "PDF"
        app.write_runtime_log(f"Exportación {label} [{code}]: {error}")
        QMessageBox.critical(
            self,
            f"Exportar {label}",
            f"No se pudo crear el archivo {label}.\nEl archivo no fue guardado.\nCódigo: {code}",
        )
