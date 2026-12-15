"""Administración: the catalog, ARS and user administration dialogs and workers.

Moved out of CALCULOS_QT.py unchanged in behaviour. The dialogs still use the
catalog, tariff and user queries, widgets and helpers that live in CALCULOS_QT
and reach them as ``app.<name>``: CALCULOS_QT binds its own module object with
``bind_application`` before it imports these names. The dialogs cannot simply
``import CALCULOS_QT``: the executable runs that file as ``__main__``, so the
import would load a second copy with its own connection pool and state. Going
through the module object also keeps tests that patch ``CALCULOS_QT.<name>``
effective here.
"""

import os
from time import perf_counter
from types import ModuleType

from PySide6.QtCore import (  # type: ignore
    QItemSelectionModel,
    QRect,
    QSize,
    Qt,
    QThread,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QAction  # type: ignore
from PySide6.QtWidgets import (  # type: ignore
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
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
    QStackedWidget,
    QStyle,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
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

try:
    from docx import Document  # type: ignore
except Exception:
    Document = None

app: ModuleType | None = None


def bind_application(module: ModuleType) -> None:
    """Give this module the CALCULOS_QT module whose helpers it calls."""
    global app
    app = module


class AddCatalogItemDialog(QDialog):
    def __init__(
        self,
        category: str,
        ars_name: str = "",
        parent=None,
        allow_category_navigation: bool = True,
    ):
        super().__init__(parent)
        self.category = category if category in app.ALL_CATEGORIES else "Medicamentos"
        self.ars_name = str(ars_name or "").strip()
        self.allow_category_navigation = bool(allow_category_navigation)
        self.setMinimumSize(660, 420 if self.allow_category_navigation else 340)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(14)

        title = QLabel("Agregar ítem al catálogo" if self.allow_category_navigation else "Editar ítem")
        title.setStyleSheet("font-size: 18pt; font-weight: 900; color: #123F83;")
        title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lay.addWidget(title)

        subtitle = QLabel(
            "Selecciona primero el destino correcto. El panel azul indica exactamente dónde se guardará."
            if self.allow_category_navigation
            else "Modifica el nombre o precio del elemento seleccionado."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #607289; font-size: 10.5pt;")
        subtitle.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lay.addWidget(subtitle)

        if self.allow_category_navigation:
            navigation = QHBoxLayout()
            self.btn_previous = QPushButton("Anterior")
            self.btn_previous.setIcon(self.style().standardIcon(QStyle.SP_ArrowLeft))
            self.btn_previous.setToolTip("Ir a la categoría anterior")
            self.category_combo = QComboBox()
            self.category_combo.addItems(app.ALL_CATEGORIES)
            self.category_combo.setCurrentText(self.category)
            self.btn_next = QPushButton("Siguiente")
            self.btn_next.setIcon(self.style().standardIcon(QStyle.SP_ArrowRight))
            self.btn_next.setToolTip("Ir a la categoría siguiente")
            navigation.addWidget(self.btn_previous)
            navigation.addWidget(self.category_combo, 1)
            navigation.addWidget(self.btn_next)
            lay.addLayout(navigation)
            app.set_button_role(self.btn_previous, "neutral")
            app.set_button_role(self.btn_next, "neutral")
            self.btn_previous.clicked.connect(lambda: self.navigate(-1))
            self.btn_next.clicked.connect(lambda: self.navigate(1))
            self.category_combo.currentTextChanged.connect(self.set_category)

        self.destination_panel = QLabel()
        self.destination_panel.setWordWrap(True)
        self.destination_panel.setMinimumHeight(72)
        self.destination_panel.setMaximumHeight(78)
        self.destination_panel.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.destination_panel.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        lay.addWidget(self.destination_panel)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(13)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Descripción exacta del servicio o producto")
        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 1_000_000)
        self.price_spin.setDecimals(2)
        self.price_spin.setPrefix("RD$ ")
        self.price_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.price_spin.setMinimumHeight(38)
        up = QToolButton(); up.setText("+"); up.setToolTip("Aumentar precio")
        dn = QToolButton(); dn.setText("−"); dn.setToolTip("Disminuir precio")
        for button in (up, dn):
            button.setFixedSize(40, 38)
            button.setStyleSheet(
                "QToolButton { border: 1px solid #B7C9E2; border-radius: 7px; "
                "background: #F5F8FC; color: #174A96; font-size: 16pt; font-weight: 900; } "
                "QToolButton:hover { background: #E8F1FD; }"
            )
        hl = QHBoxLayout(); hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.price_spin, 1); hl.addWidget(dn); hl.addWidget(up)
        price_box = QWidget(); price_box.setLayout(hl)
        form.addRow("Nombre:", self.name_edit)
        form.addRow("Precio:", price_box)
        lay.addLayout(form)
        up.clicked.connect(lambda: self.price_spin.setValue(self.price_spin.value() + 1.0))
        dn.clicked.connect(lambda: self.price_spin.setValue(max(0.0, self.price_spin.value() - 1.0)))

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.btn_save = btns.button(QDialogButtonBox.Save)
        self.btn_save.setText("Guardar")
        self.btn_cancel = btns.button(QDialogButtonBox.Cancel)
        self.btn_cancel.setText("Cancelar")
        btns.accepted.connect(self.confirm_and_accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        for btn in btns.buttons():
            app.set_button_role(btn, "success" if btn is self.btn_save else "neutral")

        self.name_edit.returnPressed.connect(self.confirm_and_accept)
        self._update_destination()

    def available_categories(self):
        if self.ars_name:
            return list(app.ALL_CATEGORIES)
        return list(app.UNIVERSAL_CATEGORIES)

    def navigate(self, direction: int):
        categories = self.available_categories()
        if not categories:
            return
        current = categories.index(self.category) if self.category in categories else 0
        self.category_combo.setCurrentText(categories[(current + direction) % len(categories)])

    def set_category(self, category: str):
        if category in app.ARS_CATEGORIES and not self.ars_name:
            app.FloatingToast(
                "Selecciona una ARS en la pantalla principal para usar esta categoría.",
                self,
                is_error=True,
            ).show()
            if hasattr(self, "category_combo"):
                self.category_combo.blockSignals(True)
                self.category_combo.setCurrentText(self.category)
                self.category_combo.blockSignals(False)
            return
        if category in app.ALL_CATEGORIES:
            self.category = category
            self._update_destination()

    def _update_destination(self):
        color = app.CAT_COLORS.get(self.category, "#174A96")
        if self.category in app.UNIVERSAL_CATEGORIES:
            catalog_type = "CATÁLOGO UNIVERSAL"
            destination = f"Disponible para todas las ARS"
        else:
            catalog_type = "CATÁLOGO POR ARS"
            destination = f"ARS de destino: {self.ars_name or 'NO SELECCIONADA'}"
        self.destination_panel.setText(
            f"DESTINO  ·  {self.category}\n{catalog_type}  •  {destination}"
        )
        self.destination_panel.setStyleSheet(
            f"QLabel {{ background: {color}; color: white; border-radius: 10px; "
            "padding: 11px 15px; font-size: 10.5pt; font-weight: 800; }}"
        )
        suffix = f" · {self.ars_name}" if self.category in app.ARS_CATEGORIES else ""
        self.btn_save.setText("Guardar ítem")
        self.setWindowTitle(f"Agregar en {self.category}{suffix}")

    def confirm_and_accept(self):
        name = self.name_edit.text().strip()
        if not name:
            app.FloatingToast("Escribe el nombre del ítem", self, is_error=True).show()
            self.name_edit.setFocus()
            return
        if self.category in app.ARS_CATEGORIES and not self.ars_name:
            app.FloatingToast("Selecciona una ARS antes de guardar", self, is_error=True).show()
            return

        current = (
            app.get_universal(self.category)
            if self.category in app.UNIVERSAL_CATEGORIES
            else app.get_ars_items(self.category, self.ars_name)
        )
        existing = next((item for item in current if item.casefold() == name.casefold()), None)
        action = "actualizará el precio existente" if existing else "creará un nuevo ítem"
        destination = (
            "Catálogo universal"
            if self.category in app.UNIVERSAL_CATEGORIES
            else f"ARS: {self.ars_name}"
        )
        answer = QMessageBox.question(
            self,
            "Confirmar destino",
            f"Se {action}.\n\nCategoría: {self.category}\n{destination}\n"
            f"Nombre: {name}\nPrecio: RD$ {self.price_spin.value():,.2f}\n\n¿Guardar aquí?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if answer == QMessageBox.Yes:
            super().accept()

    def values(self):
        return self.name_edit.text().strip(), float(self.price_spin.value())

class UniversalCatalogWorker(QThread):
    completed = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, operation: str, payload=None, parent=None):
        super().__init__(parent)
        self.operation = str(operation or "")
        self.payload = dict(payload or {})

    def run(self):
        try:
            if self.operation == "load":
                result = app.load_universal_catalog_admin_data()
            elif self.operation == "markup":
                result = app.set_medication_markup_percent(
                    self.payload["percent"], self.payload["current_user"]
                )
            elif self.operation == "DELETE_SELECTION":
                deleted_count = app.delete_universal_catalog_selection(
                    self.payload["category"], self.payload["ids"],
                    current_user=self.payload["current_user"],
                    confirmed_active_ids=self.payload["confirmed_active_ids"],
                )
                result = {"ids": self.payload["ids"], "count": deleted_count}
            else:
                app.mutate_universal_catalog(
                    self.operation,
                    self.payload["category"],
                    self.payload.get("name", ""),
                    current_user=self.payload["current_user"],
                    new_name=self.payload.get("new_name", ""),
                    base_price=self.payload.get("base_price", 0.0),
                )
                result = True
            self.completed.emit(self.operation, result)
        except Exception as exc:
            self.failed.emit(self.operation, str(exc))


class UniversalCatalogAdminDialog(QDialog):
    """Admin-only editor over the existing universal_items table."""

    def __init__(self, current_user: dict, parent=None):
        if not app.user_is_admin(current_user):
            raise PermissionError("Acceso administrativo requerido.")
        super().__init__(parent)
        self.current_user = dict(current_user or {})
        self._worker = None
        self._catalog_data: dict = {"items": [], "markup": app.DEFAULT_MEDICATION_MARKUP_PERCENT}
        self.catalog_changed = False
        self._catalog_reload_status = ""
        self.setWindowTitle("Catálogo de Medicamentos y Materiales")
        from admission_history_layout import fit_history_dialog

        fit_history_dialog(self)
        layout = QVBoxLayout(self)
        title = QLabel("CATÁLOGO DE MEDICAMENTOS Y MATERIALES")
        title.setObjectName("ModernTitle")
        layout.addWidget(title)
        self.status_label = QLabel("Cargando catálogo central...")
        layout.addWidget(self.status_label)
        self.tabs = QTabWidget()
        self.tables = {}
        self.searches = {}
        self.action_buttons = []
        self.single_item_buttons: dict[str, list[QPushButton]] = {}
        self.delete_buttons: dict[str, QPushButton] = {}
        self.selection_labels: dict[str, QLabel] = {}
        self._build_category_tab("Medicamentos", layout_markup=True)
        self._build_category_tab("Materiales", layout_markup=False)
        layout.addWidget(self.tabs, 1)
        close_buttons = QDialogButtonBox(QDialogButtonBox.Close)
        close_buttons.rejected.connect(self.accept)
        layout.addWidget(close_buttons)
        QTimer.singleShot(0, self.reload_async)

    def _build_category_tab(self, category: str, *, layout_markup: bool):
        page = QWidget()
        page_layout = QVBoxLayout(page)
        if layout_markup:
            box = QGroupBox("CONFIGURACIÓN DE PRECIOS")
            row = QHBoxLayout(box)
            row.addWidget(QLabel("Recargo actual:"))
            self.markup_spin = QDoubleSpinBox()
            self.markup_spin.setRange(0.0, 100.0)
            self.markup_spin.setDecimals(2)
            self.markup_spin.setSuffix(" %")
            self.markup_example = QLabel()
            self.btn_save_markup = QPushButton("Guardar porcentaje")
            app.set_button_role(self.btn_save_markup, "success")
            row.addWidget(self.markup_spin)
            row.addWidget(self.markup_example, 1)
            row.addWidget(self.btn_save_markup)
            self.markup_spin.valueChanged.connect(self._update_markup_example)
            self.btn_save_markup.clicked.connect(self._save_markup)
            self.action_buttons.append(self.btn_save_markup)
            page_layout.addWidget(box)
        search = QLineEdit()
        search.setPlaceholderText(f"Buscar en {category}...")
        page_layout.addWidget(search)
        columns = (
            ["Nombre", "Precio base", "Recargo", "Precio facturable", "Estado"]
            if category == "Medicamentos" else ["Nombre", "Precio", "Estado"]
        )
        table = QTableWidget(0, len(columns))
        table.setHorizontalHeaderLabels(columns)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.customContextMenuRequested.connect(
            lambda position, c=category: self._show_catalog_menu(c, position)
        )
        page_layout.addWidget(table, 1)
        selection_label = QLabel()
        selection_label.setWordWrap(True)
        page_layout.addWidget(selection_label)
        self.selection_labels[category] = selection_label
        actions = QHBoxLayout()
        self.single_item_buttons[category] = []
        for text, callback, selection in (
            ("Agregar", lambda _=False, c=category: self._add_item(c), "any"),
            ("Editar", lambda _=False, c=category: self._edit_item(c), "single"),
            ("Activar / desactivar", lambda _=False, c=category: self._toggle_item(c), "single"),
            ("Eliminar selección", lambda _=False, c=category: self._delete_item(c), "multiple"),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            actions.addWidget(button)
            self.action_buttons.append(button)
            if selection == "multiple":
                self.delete_buttons[category] = button
                app.set_button_role(button, "danger")
            elif selection == "single":
                self.single_item_buttons[category].append(button)
        if category == "Medicamentos":
            self.material_links_button = QPushButton("Materiales vinculados")
            self.material_links_button.clicked.connect(self._edit_material_links)
            actions.addWidget(self.material_links_button)
            self.action_buttons.append(self.material_links_button)
            self.single_item_buttons[category].append(self.material_links_button)
        actions.addStretch(1)
        page_layout.addLayout(actions)
        search.textChanged.connect(lambda text, c=category: self._filter_catalog(c, text))
        self.searches[category] = search
        self.tables[category] = table
        table.itemSelectionChanged.connect(lambda c=category: self._update_catalog_selection(c))
        self.tabs.addTab(page, category)
        self._update_catalog_selection(category)

    def _show_catalog_menu(self, category, position):
        if self._worker is not None:
            return
        table = self.tables[category]
        index = table.indexAt(position)
        if index.isValid():
            if not table.selectionModel().isRowSelected(index.row()):
                table.setCurrentCell(
                    index.row(), 0,
                    QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
                )
        else:
            table.clearSelection()
            table.setCurrentCell(-1, -1)
        menu = QMenu(table)
        count = len(self._selected_catalog_rows(category))
        callbacks = (
            ("Agregar", lambda: self._add_item(category), True),
            ("Editar", lambda: self._edit_item(category), count == 1),
            ("Activar / desactivar", lambda: self._toggle_item(category), count == 1),
            ("Eliminar selección", lambda: self._delete_item(category), count > 0),
        )
        for label, callback, enabled in callbacks:
            menu.addAction(label, callback).setEnabled(enabled)
        if category == "Medicamentos":
            action = menu.addAction("Materiales vinculados", self._edit_material_links)
            action.setEnabled(count == 1)
        self._catalog_menu = menu
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(table.viewport().mapToGlobal(position))

    def _filter_catalog(self, category, term):
        table = self.tables[category]
        table.clearSelection()
        app.filter_table_widget(table, term)

    def _selected_catalog_rows(self, category):
        table = self.tables[category]
        return [
            self._catalog_selection_row(table, index.row())
            for index in table.selectionModel().selectedRows()
            if not table.isRowHidden(index.row())
        ]

    @staticmethod
    def _catalog_selection_row(table, row):
        return {
            "name": table.item(row, 0).text(),
            "id": table.item(row, 0).data(Qt.ItemDataRole.UserRole),
            "price": float(table.item(row, 1).data(Qt.UserRole) or 0.0),
            "active": table.item(row, table.columnCount() - 1).text() == "Activo",
        }

    def _update_catalog_selection(self, category):
        selected = self._selected_catalog_rows(category)
        count = len(selected)
        active = sum(item["active"] for item in selected)
        summary = f"Seleccionados: {count}" if count else ""
        if active:
            summary += f" · Activos en la selección: {active}"
        self.selection_labels[category].setText(summary)
        available = self._worker is None
        for button in self.single_item_buttons[category]:
            button.setEnabled(available and count == 1)
        self.delete_buttons[category].setEnabled(available and count > 0)

    def _selected(self, category: str):
        selected = self._selected_catalog_rows(category)
        if len(selected) != 1:
            app.FloatingToast("Selecciona un solo elemento.", self, is_error=True).show()
            return None
        return selected[0]

    def _set_busy(self, busy: bool, message=""):
        for button in self.action_buttons:
            button.setEnabled(not busy)
        if not busy:
            for category in self.tables:
                self._update_catalog_selection(category)
        if message:
            self.status_label.setText(message)

    def reload_async(self):
        if self._worker is not None:
            return
        self._start_worker("load", {}, "Actualizando catálogo central...")

    def _start_worker(self, operation: str, payload: dict, message: str):
        if self._worker is not None:
            return
        self._set_busy(True, message)
        worker = UniversalCatalogWorker(operation, payload, self)
        self._worker = worker
        worker.completed.connect(self._worker_completed)
        worker.failed.connect(self._worker_failed)
        worker.finished.connect(self._catalog_worker_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    @Slot(str, object)
    def _worker_completed(self, operation: str, result):
        if operation == "load":
            self._catalog_data = dict(result or {})
            self.markup_spin.setValue(float(self._catalog_data.get("markup") or 0.0))
            self._populate_tables()
            self._set_busy(False, self._catalog_reload_status or "Catálogo central actualizado.")
            self._catalog_reload_status = ""
            return
        if operation == "DELETE_SELECTION":
            deleted_ids = set(result["ids"])
            self._catalog_data["items"] = [
                item for item in self._catalog_data.get("items", [])
                if item["id"] not in deleted_ids
            ]
            self._populate_tables()
            self._catalog_reload_status = f"Ítems eliminados del catálogo central: {result['count']}."
        self.catalog_changed = True
        app.ARS_RUNTIME_CACHE.invalidate()
        self._set_busy(False, "Cambio guardado correctamente.")
        self._reload_catalog_after_write = True

    @Slot(str, str)
    def _worker_failed(self, operation: str, message: str):
        self._set_busy(False, "No se pudo completar la operación.")
        QMessageBox.warning(self, "Catálogo", message)

    def _catalog_worker_finished(self):
        self._worker = None
        if getattr(self, "_reload_catalog_after_write", False):
            self._reload_catalog_after_write = False
            self.reload_async()
        else:
            self._set_busy(False)

    def done(self, result):
        if self._worker is None:
            super().done(result)

    def _populate_tables(self):
        markup = float(self._catalog_data.get("markup") or 0.0)
        for category, table in self.tables.items():
            table.setRowCount(0)
            for item in self._catalog_data.get("items", []):
                if item.get("categoria") != category:
                    continue
                row = table.rowCount()
                table.insertRow(row)
                base = float(item.get("precio") or 0.0)
                values = (
                    [item.get("nombre", ""), f"RD$ {base:,.2f}", f"{markup:.2f}%",
                     f"RD$ {app.calculate_medication_price(base, markup):,.2f}",
                     "Activo" if int(item.get("is_active") or 0) else "Inactivo"]
                    if category == "Medicamentos" else
                    [item.get("nombre", ""), f"RD$ {base:,.2f}",
                     "Activo" if int(item.get("is_active") or 0) else "Inactivo"]
                )
                for column, value in enumerate(values):
                    cell = self._catalog_cell(value, column, item, base)
                    table.setItem(row, column, cell)
            self._filter_catalog(category, self.searches[category].text())
        self._update_markup_example()

    @staticmethod
    def _catalog_cell(value, column, item, base):
        cell = QTableWidgetItem(str(value))
        if column == 0:
            cell.setData(Qt.ItemDataRole.UserRole, item.get("id"))
        if column == 1:
            cell.setData(Qt.ItemDataRole.UserRole, base)
        return cell

    def _update_markup_example(self, *_args):
        percent = float(self.markup_spin.value())
        self.markup_example.setText(
            f"RD$100.00 + {percent:.2f}% = RD${app.calculate_medication_price(100.0, percent):,.2f}"
        )

    def _save_markup(self):
        self._start_worker(
            "markup",
            {"percent": self.markup_spin.value(), "current_user": self.current_user},
            "Guardando porcentaje central...",
        )

    def _add_item(self, category: str):
        name, ok = QInputDialog.getText(self, "Agregar", "Nombre:")
        if not ok or not name.strip():
            return
        price, ok = QInputDialog.getDouble(
            self, "Agregar", "Precio base:" if category == "Medicamentos" else "Precio:",
            0.0, 0.0, 1_000_000.0, 2,
        )
        if ok:
            self._mutate("UPSERT", category, "", name.strip(), price)

    def _edit_material_links(self):
        selected = self._selected("Medicamentos")
        if not selected:
            return
        from medication_material_dialog import MedicationMaterialDialog

        dialog = MedicationMaterialDialog(
            selected["id"],
            load=app.load_medication_material_editor,
            save=lambda identity, quantities: app.save_medication_material_links(
                identity, quantities, self.current_user
            ),
            worker_factory=app.HonorariumSettingsWorker,
            parent=self,
        )
        dialog.exec()
        if dialog.saved:
            self.catalog_changed = True

    def _edit_item(self, category: str):
        selected = self._selected(category)
        if not selected:
            return
        name, ok = QInputDialog.getText(
            self, "Editar", "Nombre:", text=selected["name"]
        )
        if not ok or not name.strip():
            return
        price, ok = QInputDialog.getDouble(
            self, "Editar", "Precio base:" if category == "Medicamentos" else "Precio:",
            selected["price"], 0.0, 1_000_000.0, 2,
        )
        if ok:
            self._mutate("EDIT", category, selected["name"], name.strip(), price)

    def _toggle_item(self, category: str):
        selected = self._selected(category)
        if selected:
            self._mutate(
                "DEACTIVATE" if selected["active"] else "ACTIVATE",
                category, selected["name"], selected["name"], selected["price"],
            )

    def _delete_item(self, category: str):
        selected = self._selected_catalog_rows(category)
        if not selected or self._worker is not None:
            return
        active = [row for row in selected if row["active"]]
        if active:
            selected = self._confirm_active_catalog_deletion(selected, active)
        elif QMessageBox.question(
            self, "Eliminar ítems inactivos",
            f"¿Eliminar definitivamente los {len(selected)} ítems seleccionados del catálogo central? "
            "Los conceptos de los recibos guardados se conservan.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        if selected:
            self._start_worker(
                "DELETE_SELECTION",
                {
                    "category": category,
                    "ids": [row["id"] for row in selected],
                    "confirmed_active_ids": [row["id"] for row in selected if row["active"]],
                    "current_user": self.current_user,
                },
                "Eliminando selección del catálogo central...",
            )

    def _confirm_active_catalog_deletion(self, selected, active):
        box = QMessageBox(self)
        box.setWindowTitle("La selección contiene activos")
        box.setIcon(QMessageBox.Warning)
        inactive_count = len(selected) - len(active)
        box.setText(f"Activos: {len(active)} · Inactivos: {inactive_count}")
        names = ", ".join(row["name"] for row in active[:5])
        if len(active) > 5:
            names += f" y {len(active) - 5} más"
        box.setInformativeText(
            f"Activos seleccionados: {names}. Se retirarán de Facturación si confirmas su borrado."
        )
        box.setTextFormat(Qt.TextFormat.PlainText)
        delete_all = box.addButton("Eliminar incluidos los activos", QMessageBox.DestructiveRole)
        delete_inactive = (
            box.addButton("Eliminar solo inactivos", QMessageBox.ActionRole)
            if inactive_count else None
        )
        cancel = box.addButton(QMessageBox.Cancel)
        cancel.setText("Cancelar")
        box.setDefaultButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is delete_all:
            return selected
        if delete_inactive is not None and clicked is delete_inactive:
            return [row for row in selected if not row["active"]]
        return []

    def _mutate(self, operation, category, name, new_name, price):
        self._start_worker(
            operation,
            {"category": category, "name": name, "new_name": new_name,
             "base_price": price, "current_user": self.current_user},
            "Guardando cambio de catálogo...",
        )

    def active_catalogs(self) -> dict:
        result = {category: {} for category in app.UNIVERSAL_CATEGORIES}
        for item in self._catalog_data.get("items", []):
            category = item.get("categoria")
            if category in result and int(item.get("is_active") or 0):
                result[category][str(item.get("nombre") or "")] = float(item.get("precio") or 0.0)
        return result


class CatalogEditorDialog(QDialog):
    def __init__(self, category: str, ars_name: str = "", parent=None):
        super().__init__(parent)
        self.category = category if category in app.ALL_CATEGORIES else "Medicamentos"
        self.ars_name = (ars_name or "").strip()
        self.has_changes = False
        self._dirty = False
        self._loading = False
        self._changing_category = False

        self.setObjectName("CatalogEditorDialog")
        self.setMinimumSize(900, 620)
        self.resize(1120, 760)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        header_card = QWidget()
        header_card.setObjectName("ModernHeaderCard")
        header_layout = QHBoxLayout(header_card)
        header_layout.setContentsMargins(18, 12, 18, 12)
        header_layout.setSpacing(14)
        header_icon = QLabel()
        header_icon.setObjectName("ModernHeaderIcon")
        header_icon.setAlignment(Qt.AlignCenter)
        header_icon.setPixmap(
            self.style().standardIcon(QStyle.SP_FileDialogDetailedView).pixmap(27, 27)
        )
        header_text = QVBoxLayout()
        header_text.setSpacing(2)
        title = QLabel("Gestión de catálogos")
        title.setObjectName("ModernTitle")
        self.catalog_subtitle = QLabel()
        self.catalog_subtitle.setObjectName("ModernSubtitle")
        header_text.addWidget(title)
        header_text.addWidget(self.catalog_subtitle)
        header_layout.addWidget(header_icon)
        header_layout.addLayout(header_text, 1)
        lay.addWidget(header_card)

        nav_card = QWidget()
        nav_card.setObjectName("ModernToolbarCard")
        nav_row = QHBoxLayout()
        nav_row.setContentsMargins(14, 10, 14, 10)
        nav_row.setSpacing(10)
        self.category_combo = QComboBox()
        self.category_combo.addItems(app.ALL_CATEGORIES)
        self.category_combo.setCurrentText(self.category)

        self.btn_prev_category = QPushButton("Anterior")
        self.btn_prev_category.setIcon(self.style().standardIcon(QStyle.SP_ArrowLeft))
        self.btn_next_category = QPushButton("Siguiente")
        self.btn_next_category.setIcon(self.style().standardIcon(QStyle.SP_ArrowRight))
        self.btn_prev_category.setToolTip("Ir a la categoría anterior")
        self.btn_next_category.setToolTip("Ir a la categoría siguiente")

        self.lbl_ars_context = QLabel("")
        self.lbl_ars_context.setObjectName("CatalogARSContext")

        nav_row.addWidget(QLabel("Catálogo:"))
        nav_row.addWidget(self.category_combo, 1)
        nav_row.addWidget(self.btn_prev_category)
        nav_row.addWidget(self.btn_next_category)
        nav_row.addSpacing(12)
        nav_row.addWidget(self.lbl_ars_context)
        nav_card.setLayout(nav_row)
        lay.addWidget(nav_card)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("ModernSearch")
        self.search_edit.textChanged.connect(lambda t: app.filter_table_widget(self.table, t))
        lay.addWidget(self.search_edit)

        self.table = QTableWidget(0, 2)
        self.table.setObjectName("ModernDataTable")
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        self.table.setColumnWidth(1, 140)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.itemChanged.connect(self._mark_dirty)
        self.catalog_stack = QStackedWidget()
        self.catalog_stack.setObjectName("CatalogContentStack")
        self.catalog_stack.addWidget(self.table)
        empty_page = QWidget()
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(90, 90, 90, 90)
        empty_layout.addStretch(1)
        self.catalog_empty_state = QLabel()
        self.catalog_empty_state.setObjectName("ModernEmptyState")
        self.catalog_empty_state.setAlignment(Qt.AlignCenter)
        self.catalog_empty_state.setWordWrap(True)
        empty_layout.addWidget(self.catalog_empty_state)
        empty_layout.addStretch(1)
        self.catalog_stack.addWidget(empty_page)
        lay.addWidget(self.catalog_stack, 1)

        selection_bar = QWidget()
        selection_bar.setObjectName("ModernToolbarCard")
        actions = QHBoxLayout(selection_bar)
        actions.setContentsMargins(10, 7, 10, 7)
        self.btn_clear_prices = QPushButton("Poner precio en RD$ 0.00")
        self.btn_delete_rows = QPushButton("Eliminar selección")
        self.btn_clear_prices.setToolTip("Asigna RD$ 0.00 a los precios seleccionados; se aplica al guardar")
        self.btn_delete_rows.setToolTip("Elimina los elementos seleccionados del catálogo")
        actions.addWidget(self.btn_clear_prices)
        actions.addWidget(self.btn_delete_rows)
        actions.addStretch(1)
        lay.addWidget(selection_bar)

        bottom_bar = QWidget()
        bottom_bar.setObjectName("ModernActionBar")
        bottom = QHBoxLayout(bottom_bar)
        bottom.setContentsMargins(12, 8, 12, 8)
        self.btn_save_changes = QPushButton("Guardar cambios")
        self.btn_close = QPushButton("Cerrar")
        self.lbl_pending_changes = QLabel("Sin cambios pendientes")
        self.lbl_pending_changes.setObjectName("CatalogPendingChanges")
        bottom.addWidget(self.lbl_pending_changes)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_save_changes)
        bottom.addWidget(self.btn_close)
        lay.addWidget(bottom_bar)

        self.btn_prev_category.clicked.connect(lambda: self.navigate_category(-1))
        self.btn_next_category.clicked.connect(lambda: self.navigate_category(1))
        self.category_combo.currentTextChanged.connect(self.on_category_changed)
        self.btn_clear_prices.clicked.connect(self.clear_selected_prices)
        self.btn_delete_rows.clicked.connect(self.delete_selected_rows)
        self.btn_save_changes.clicked.connect(lambda: self.save_changes(close_after=False))
        self.btn_close.clicked.connect(self.close)
        self.table.itemSelectionChanged.connect(self._update_selection_actions)

        app.set_button_role(self.btn_prev_category, 'neutral')
        app.set_button_role(self.btn_next_category, 'neutral')
        app.set_button_role(self.btn_clear_prices, 'warning')
        app.set_button_role(self.btn_delete_rows, 'danger')
        app.set_button_role(self.btn_save_changes, 'success')
        app.set_button_role(self.btn_close, 'neutral')

        self._update_dialog_context()
        self.load_rows()
        self._update_selection_actions()
        self._update_dirty_state()
        parent_window = parent
        while parent_window and not hasattr(parent_window, "is_dark_mode"):
            parent_window = parent_window.parentWidget()
        if parent_window and hasattr(parent_window, "theme_toggled"):
            parent_window.theme_toggled.connect(self.apply_catalog_theme)
        self.apply_catalog_theme(
            bool(getattr(parent_window, "is_dark_mode", False))
        )

    def apply_catalog_theme(self, is_dark):
        self._catalog_is_dark = bool(is_dark)
        tokens = app.visual_theme_tokens(bool(is_dark))
        self.setStyleSheet(
            app.get_stylesheet(bool(is_dark))
            + app.modern_module_stylesheet(bool(is_dark))
            + f"""
            QDialog#CatalogEditorDialog {{ background: {tokens['bg']}; }}
            QLabel#CatalogARSContext {{
                color: {tokens['title_color']}; font-weight: 800;
                padding: 7px 10px; background: {tokens['audit_bg']};
                border: 1px solid {tokens['border']}; border-radius: 7px;
            }}
            QStackedWidget#CatalogContentStack {{
                background: {tokens['input_bg']}; border: 1px solid {tokens['border']};
                border-radius: 10px;
            }}
            QLabel#CatalogPendingChanges {{
                color: {tokens['muted_text']}; font-weight: 700;
                padding: 6px 2px; background: transparent; border: none;
            }}
            """
        )

    def _singular_label(self, category: str) -> str:
        labels = {
            "Medicamentos": "Medicamento",
            "Materiales": "Material",
            "Laboratorios": "Laboratorio",
            "Imágenes": "Imagen",
            "Procedimientos": "Procedimiento",
            "Honorarios": "Honorario",
        }
        return labels.get(category, category)

    def _mark_dirty(self, *_args):
        if not self._loading:
            self._dirty = True
            self._update_dirty_state()

    def _update_dirty_state(self):
        dirty = bool(getattr(self, "_dirty", False))
        self.btn_save_changes.setEnabled(dirty)
        if dirty:
            status_text = "● Hay cambios sin guardar"
        elif self.table.rowCount() == 0:
            status_text = "No hay datos en este catálogo."
        else:
            status_text = "Sin cambios pendientes"
        self.lbl_pending_changes.setText(status_text)
        tokens = app.visual_theme_tokens(bool(getattr(self, "_catalog_is_dark", False)))
        self.lbl_pending_changes.setStyleSheet(
            f"color: {tokens['warning_text']}; font-weight: 800;" if dirty
            else f"color: {tokens['muted_text']}; font-weight: 700;"
        )

    def _update_selection_actions(self):
        count = len({index.row() for index in self.table.selectedIndexes()})
        self.btn_clear_prices.setEnabled(count > 0)
        self.btn_delete_rows.setEnabled(count > 0)
        self.btn_clear_prices.setText(f"Poner precio en RD$ 0.00 ({count})")
        self.btn_delete_rows.setText(f"Eliminar selección ({count})")

    def _update_dialog_context(self):
        suffix = f" - {self.ars_name}" if self.category in app.ARS_CATEGORIES and self.ars_name else ""
        self.setWindowTitle(f"Gestión de {self.category}{suffix}")
        self.search_edit.setPlaceholderText(f"Buscar en {self.category}...")
        self.table.setHorizontalHeaderLabels([self._singular_label(self.category), "Precio"])
        self.catalog_empty_state.setText(
            f"No hay {self.category.lower()} para mostrar.\n"
            "Utiliza las opciones disponibles para importar o agregar datos."
        )
        if self.category in app.ARS_CATEGORIES:
            self.lbl_ars_context.setText(f"ARS seleccionada: {self.ars_name or 'Ninguna'}")
            self.catalog_subtitle.setText(
                f"Precios y servicios de {self.category} para {self.ars_name or 'la ARS seleccionada'}."
            )
        else:
            self.lbl_ars_context.setText("Catálogo universal")
            self.catalog_subtitle.setText(
                f"Administra el catálogo universal de {self.category}."
            )

    def navigate_category(self, direction: int):
        idx = self.category_combo.currentIndex()
        if idx < 0:
            return
        new_idx = (idx + direction) % self.category_combo.count()
        self.category_combo.setCurrentIndex(new_idx)

    def _confirm_discard_or_save(self) -> bool:
        if not getattr(self, '_dirty', False):
            return True

        res = QMessageBox.question(
            self,
            "Cambios sin guardar",
            "Hay cambios sin guardar en este catálogo.\n\n¿Deseas guardarlos antes de cambiar?",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
            QMessageBox.Yes
        )
        if res == QMessageBox.Cancel:
            return False
        if res == QMessageBox.Yes:
            return self.save_changes(close_after=False, silent=True)

        self._dirty = False
        return True

    def on_category_changed(self, new_category: str):
        if self._changing_category:
            return
        if new_category == self.category:
            return

        if new_category in app.ARS_CATEGORIES and not self.ars_name:
            app.FloatingToast("Selecciona una ARS en la pantalla principal antes de abrir categorías por ARS", self, is_error=True).show()
            self._changing_category = True
            self.category_combo.setCurrentText(self.category)
            self._changing_category = False
            return

        if not self._confirm_discard_or_save():
            self._changing_category = True
            self.category_combo.setCurrentText(self.category)
            self._changing_category = False
            return

        self.category = new_category
        self.search_edit.clear()
        self._update_dialog_context()
        self.load_rows()

    def _get_data(self):
        return app.get_universal(self.category) if self.category in app.UNIVERSAL_CATEGORIES else app.get_ars_items(self.category, self.ars_name)

    def load_rows(self):
        self._loading = True
        self.table.setRowCount(0)
        for name, price in sorted(self._get_data().items(), key=lambda x: x[0]):
            r = self.table.rowCount()
            self.table.insertRow(r)
            name_item = QTableWidgetItem(name)
            name_item.setFlags(name_item.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, 0, name_item)
            shown_price = app.get_effective_price(self.category, price)
            price_item = QTableWidgetItem(f"{shown_price:,.2f}")
            price_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, 1, price_item)
        self._loading = False
        self._dirty = False
        self.catalog_stack.setCurrentIndex(0 if self.table.rowCount() else 1)
        self._update_dirty_state()
        self._update_selection_actions()

    def clear_selected_prices(self):
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        if not rows:
            app.FloatingToast("Selecciona al menos una fila", self, is_error=True).show()
            return
        for r in rows:
            item = self.table.item(r, 1)
            if item is None:
                item = QTableWidgetItem("0.00")
                self.table.setItem(r, 1, item)
            else:
                item.setText("0.00")
        self._dirty = True
        self._update_dirty_state()

    def delete_selected_rows(self):
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            app.FloatingToast("Selecciona al menos una fila", self, is_error=True).show()
            return
        names = [self.table.item(r, 0).text().strip() for r in rows]
        preview = "\n".join(f"• {name}" for name in names[:5])
        if len(names) > 5:
            preview += f"\n• … y {len(names) - 5} más"
        answer = QMessageBox.question(
            self,
            "Confirmar eliminación",
            f"Se eliminarán {len(names)} elemento(s) de {self.category}:\n\n{preview}\n\n¿Deseas continuar?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        with app.db_connect() as con:
            for r in rows:
                name = self.table.item(r, 0).text().strip()
                if self.category in app.UNIVERSAL_CATEGORIES:
                    con.execute("UPDATE universal_items SET is_active=0 WHERE categoria=%s AND nombre=%s", (self.category, name))
                else:
                    con.execute("UPDATE ars_items SET is_active=0 WHERE categoria=%s AND nombre=%s AND ars_id=(SELECT id FROM ars WHERE nombre=%s)", (self.category, name, self.ars_name))
                self.table.removeRow(r)
        for name in names:
            if self.category in app.ARS_CATEGORIES:
                app.log_ars_item_action(
                    getattr(self.parent(), "current_user", {}),
                    "ITEM_ARS_ELIMINADO", item=name,
                    category=self.category, ars=self.ars_name,
                    before={"active": True}, after={"active": False},
                )
        self.has_changes = True
        self._dirty = False
        self._update_dirty_state()
        self._update_selection_actions()
        app.FloatingToast("✅ Ítem(s) eliminado(s)", self).show()

    def save_changes(self, close_after: bool = False, silent: bool = False) -> bool:
        try:
            with app.db_connect() as con:
                for r in range(self.table.rowCount()):
                    name_item = self.table.item(r, 0)
                    price_item = self.table.item(r, 1)
                    if name_item is None:
                        continue
                    name = name_item.text().strip()
                    price_text = price_item.text() if price_item else ""
                    price = app._parse_price(price_text)
                    if price is None:
                        app.FloatingToast(f"Precio inválido en '{name}'", self, is_error=True).show()
                        return False

                    if self.category == 'Medicamentos':
                        price = app.medication_base_price_from_effective(price)

                    if self.category in app.UNIVERSAL_CATEGORIES:
                        con.execute(
                            "INSERT INTO universal_items(categoria, nombre, precio, is_active) VALUES(%s,%s,%s, 1) "
                            "ON CONFLICT(categoria, nombre) DO UPDATE SET precio=EXCLUDED.precio, is_active=1",
                            (self.category, name, float(price))
                        )
                    else:
                        con.execute(
                            """
                            INSERT INTO ars_items(ars_id, categoria, nombre, precio, is_active)
                            SELECT a.id, %s, %s, %s, 1 FROM ars a WHERE a.nombre=%s
                            ON CONFLICT(ars_id, categoria, nombre) DO UPDATE SET precio=EXCLUDED.precio, is_active=1
                            """,
                            (self.category, name, float(price), self.ars_name)
                        )
            self.has_changes = True
            owner = getattr(self.parent(), "current_user", {})
            for r in range(self.table.rowCount()):
                item_name = self.table.item(r, 0).text().strip()
                if self.category in app.ARS_CATEGORIES:
                    app.log_ars_item_action(
                        owner, "ITEM_ARS_ACTUALIZADO", item=item_name,
                        category=self.category, ars=self.ars_name,
                    )
                else:
                    app.log_action(
                        str(owner.get("username") or "Sistema"),
                        "CATALOG_ITEM_UPDATED", item_name,
                        module="Facturación", entity_type="catálogo_universal",
                        entity_id=f"{self.category}|{item_name}",
                        role=owner.get("role", ""),
                        ars_name="CATÁLOGO UNIVERSAL",
                    )
            self._dirty = False
            self._update_dirty_state()
            if not silent:
                app.FloatingToast("✅ Cambios guardados correctamente", self).show()
            if close_after:
                self.accept()
            return True
        except Exception as e:
            QMessageBox.critical(self, "Catálogo", f"No se pudieron guardar los cambios:\n{e}")
            return False

    def closeEvent(self, event):
        if getattr(self, '_dirty', False):
            res = QMessageBox.question(
                self,
                "Cambios sin guardar",
                "Hay cambios sin guardar.\n\n¿Deseas guardarlos antes de cerrar?",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes
            )
            if res == QMessageBox.Cancel:
                event.ignore()
                return
            if res == QMessageBox.Yes and not self.save_changes(close_after=False, silent=True):
                event.ignore()
                return
        super().closeEvent(event)

class ARSManagerDataWorker(QThread):
    completed = Signal(str, object, object, float)
    failed = Signal(str, str, float)

    def __init__(self, ars_name: str, parent=None):
        super().__init__(parent)
        self.ars_name = str(ars_name or "")

    def run(self):
        started = perf_counter()
        try:
            runtime = app.load_ars_runtime_data(self.ars_name)
            profile = app.get_ars_billing_profile(self.ars_name)
            self.completed.emit(
                self.ars_name, runtime, profile,
                (perf_counter() - started) * 1000.0,
            )
        except Exception as exc:
            self.failed.emit(
                self.ars_name, type(exc).__name__,
                (perf_counter() - started) * 1000.0,
            )


class ARSManagerDialog(QDialog):
    def __init__(self, current_user: dict, parent=None):
        super().__init__(parent)
        self.current_user = current_user
        self._report_document_worker = None
        self._manager_load_worker = None
        self._manager_action_worker = None
        self._pending_manager_ars = ""
        parent_ars_combo = getattr(parent, "ars_combo", None)
        self._ars_names = (
            [parent_ars_combo.itemText(i) for i in range(parent_ars_combo.count())]
            if parent_ars_combo is not None else None
        )
        self.setWindowTitle("Gestión de ARS")
        self.setObjectName("ARSManagerDialog")
        screen = parent.screen() if parent and parent.screen() else QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else QRect(0, 0, 1366, 768)
        self._available_geometry = QRect(available)
        usable_width = max(560, available.width() - 40)
        usable_height = max(430, available.height() - 40)
        self.setMinimumSize(
            min(720, usable_width),
            min(500, usable_height),
        )
        self._initially_centered = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        header = QWidget()
        header.setObjectName("ModernHeaderCard")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(18, 12, 18, 12)
        header_layout.setSpacing(14)
        header_icon = QLabel()
        header_icon.setObjectName("ModernHeaderIcon")
        header_icon.setAlignment(Qt.AlignCenter)
        header_icon.setPixmap(
            self.style().standardIcon(QStyle.SP_MessageBoxInformation).pixmap(28, 28)
        )
        header_text = QVBoxLayout()
        header_text.setSpacing(2)
        title = QLabel("Gestión de ARS")
        title.setObjectName("ModernTitle")
        subtitle = QLabel("Configura tarifas, catálogos e importaciones de cada aseguradora.")
        subtitle.setObjectName("ModernSubtitle")
        self.ars_title = title
        self.ars_subtitle = subtitle
        header_text.addWidget(title)
        header_text.addWidget(subtitle)
        header_layout.addWidget(header_icon)
        header_layout.addLayout(header_text, 1)
        layout.addWidget(header)

        self.ars_scroll = QScrollArea()
        self.ars_scroll.setObjectName("ARSManagerScroll")
        self.ars_scroll.setWidgetResizable(True)
        self.ars_scroll.setFrameShape(QScrollArea.NoFrame)
        self.ars_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.ars_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll_content = QWidget()
        scroll_content.setObjectName("ARSManagerContent")
        self.ars_scroll_content = scroll_content
        content_layout = QVBoxLayout(scroll_content)
        content_layout.setContentsMargins(2, 2, 8, 2)
        content_layout.setSpacing(11)
        self.ars_scroll.setWidget(scroll_content)

        configuration_box = QGroupBox("Configuración de ARS")
        configuration_box.setObjectName("ModernCard")
        configuration_layout = QVBoxLayout(configuration_box)
        configuration_layout.setContentsMargins(14, 16, 14, 12)
        configuration_layout.setSpacing(10)
        row = QHBoxLayout()
        self.ars_combo = QComboBox(); self.refresh_ars()
        row.addWidget(QLabel("ARS:")); row.addWidget(self.ars_combo, 1)
        configuration_layout.addLayout(row)
        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(6)
        self.sala_spin = app.configure_decimal_spinbox(QDoubleSpinBox()); self.sala_spin.setRange(0, 1_000_000); self.sala_spin.setDecimals(2); self.sala_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        up = QToolButton()
        up.setText("▲")
        up.setAccessibleName("Aumentar sala de emergencia")
        dn = QToolButton(); dn.setText("▼"); dn.setAccessibleName("Disminuir sala de emergencia")
        hl = QHBoxLayout(); hl.setContentsMargins(0, 0, 0, 0); hl.setSpacing(4)
        hl.addWidget(self.sala_spin, 1); hl.addWidget(up); hl.addWidget(dn)
        box = QWidget(); box.setLayout(hl)
        self.consulta_spin = app.configure_decimal_spinbox(QDoubleSpinBox())
        self.consulta_spin.setRange(0, 1_000_000); self.consulta_spin.setDecimals(2)
        self.consulta_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        form.addWidget(QLabel("Sala de Emergencia"), 0, 0)
        form.addWidget(QLabel("Consulta fija"), 0, 1)
        form.addWidget(box, 1, 0)
        form.addWidget(self.consulta_spin, 1, 1)
        form.setColumnStretch(0, 1)
        form.setColumnStretch(1, 1)
        configuration_layout.addLayout(form)
        profile_box = QGroupBox("Perfil fiscal y administrativo de la ARS")
        profile_box.setObjectName("ModernCard")
        profile_grid = QGridLayout(profile_box)
        profile_grid.setHorizontalSpacing(12)
        profile_grid.setVerticalSpacing(8)
        self.profile_display_name = QLineEdit()
        self.profile_rnc = QLineEdit()
        self.profile_phone = QLineEdit()
        self.profile_email = QLineEdit()
        self.profile_address = QTextEdit()
        self.profile_address.setMaximumHeight(64)
        self.profile_notes = QTextEdit()
        self.profile_notes.setMaximumHeight(64)
        self.profile_display_name.setPlaceholderText("Nombre que se imprimirá")
        self.profile_rnc.setPlaceholderText("RNC de la aseguradora")
        self.profile_phone.setPlaceholderText("Teléfono (opcional)")
        self.profile_email.setPlaceholderText("Correo (opcional)")
        self.profile_address.setPlaceholderText("Dirección fiscal")
        self.profile_notes.setPlaceholderText("Datos administrativos o de envío (opcional)")
        profile_grid.addWidget(QLabel("Nombre para imprimir:"), 0, 0)
        profile_grid.addWidget(self.profile_display_name, 0, 1)
        profile_grid.addWidget(QLabel("RNC:"), 0, 2)
        profile_grid.addWidget(self.profile_rnc, 0, 3)
        profile_grid.addWidget(QLabel("Teléfono:"), 1, 0)
        profile_grid.addWidget(self.profile_phone, 1, 1)
        profile_grid.addWidget(QLabel("Correo:"), 1, 2)
        profile_grid.addWidget(self.profile_email, 1, 3)
        profile_grid.addWidget(QLabel("Dirección:"), 2, 0)
        profile_grid.addWidget(self.profile_address, 2, 1, 1, 3)
        profile_grid.addWidget(QLabel("Notas administrativas:"), 3, 0)
        profile_grid.addWidget(self.profile_notes, 3, 1, 1, 3)
        self.btn_save_profile = QPushButton("Guardar perfil de la ARS")
        profile_grid.addWidget(self.btn_save_profile, 4, 3)
        row1 = QHBoxLayout()
        self.btn_add = QPushButton("+ Agregar ARS")
        self.btn_del = QPushButton("Eliminar ARS")
        self.btn_save = QPushButton("Guardar cambios")
        row1.addWidget(self.btn_add); row1.addWidget(self.btn_del); row1.addStretch(1); row1.addWidget(self.btn_save)
        configuration_layout.addLayout(row1)
        content_layout.addWidget(configuration_box)
        content_layout.addWidget(profile_box)
        catalogs = QGroupBox("Catálogos y servicios")
        catalogs.setObjectName("ModernCard")
        row2 = QGridLayout(catalogs)
        self.btn_import_ars_word = QPushButton("Importar catálogo desde Word")
        self.btn_import_ars_word.setMaximumHeight(42)
        self.btn_edit_labs = QPushButton("Laboratorios")
        self.btn_edit_imgs = QPushButton("Imágenes")
        self.btn_edit_procs = QPushButton("Procedimientos")
        self.btn_edit_hono = QPushButton("Honorarios")
        for catalog_button in (
            self.btn_edit_labs, self.btn_edit_imgs,
            self.btn_edit_procs, self.btn_edit_hono,
        ):
            catalog_button.setObjectName("ARSCategoryCard")
            catalog_button.setMinimumHeight(64)
        self.btn_edit_labs.setIcon(self.style().standardIcon(QStyle.SP_FileDialogDetailedView))
        self.btn_edit_imgs.setIcon(self.style().standardIcon(QStyle.SP_FileDialogContentsView))
        self.btn_edit_procs.setIcon(self.style().standardIcon(QStyle.SP_FileDialogListView))
        self.btn_edit_hono.setIcon(self.style().standardIcon(QStyle.SP_DirHomeIcon))
        for catalog_button in (
            self.btn_edit_labs, self.btn_edit_imgs,
            self.btn_edit_procs, self.btn_edit_hono,
        ):
            catalog_button.setIconSize(QSize(24, 24))
        row2.addWidget(self.btn_edit_labs, 0, 0)
        row2.addWidget(self.btn_edit_imgs, 0, 1)
        row2.addWidget(self.btn_edit_procs, 0, 2)
        row2.addWidget(self.btn_edit_hono, 0, 3)
        row2.addWidget(self.btn_import_ars_word, 1, 0, 1, 4)
        for column in range(4):
            row2.setColumnStretch(column, 1)
        content_layout.addWidget(catalogs)
        if app.user_is_admin(self.current_user):
            self.btn_toggle_migrate = QPushButton("Mostrar migración entre ARS")
            self.btn_toggle_migrate.setMaximumHeight(42)
            app.set_button_role(self.btn_toggle_migrate, 'warning')
            content_layout.addWidget(self.btn_toggle_migrate)
            mig = QGroupBox("Migrar datos entre ARS")
            mig.setStyleSheet("QGroupBox { font-weight: bold; }")
            mlay = QHBoxLayout(mig)
            self.mig_src = QComboBox(); self.refresh_ars()
            self.mig_dst = QComboBox(); self.refresh_ars()
            self.mig_src.setPlaceholderText("ARS origen")
            self.mig_dst.setPlaceholderText("ARS destino")
            mlay.addWidget(QLabel("Origen:"))
            mlay.addWidget(self.mig_src, 1)
            mlay.addSpacing(12)
            mlay.addWidget(QLabel("Destino:"))
            mlay.addWidget(self.mig_dst, 1)
            self.btn_exec_migrate = QPushButton("Ejecutar migración")
            app.set_button_role(self.btn_exec_migrate, 'warning')
            mlay.addWidget(self.btn_exec_migrate)
            mig.hide()
            self.migration_group = mig
            content_layout.addWidget(mig)
            self.btn_toggle_migrate.clicked.connect(lambda: mig.setVisible(not mig.isVisible()))
            self.btn_exec_migrate.clicked.connect(self.migrate_ars)
        self._build_insurer_workspace(content_layout, configuration_box, profile_box, catalogs)
        layout.addWidget(self.ars_scroll, 1)
        self.ars_combo.currentTextChanged.connect(self.on_ars_change)
        self.btn_add.clicked.connect(self.add_ars)
        self.btn_del.clicked.connect(self.delete_ars_clicked)
        self.btn_save.clicked.connect(self.save_price)
        self.btn_save_profile.clicked.connect(self.save_profile)
        self.btn_import_ars_word.clicked.connect(self.import_ars_word)
        self.btn_edit_labs.clicked.connect(lambda: self.open_category_editor('Laboratorios'))
        self.btn_edit_imgs.clicked.connect(lambda: self.open_category_editor('Imágenes'))
        self.btn_edit_procs.clicked.connect(lambda: self.open_category_editor('Procedimientos'))
        self.btn_edit_hono.clicked.connect(lambda: self.open_category_editor('Honorarios'))
        up.clicked.connect(lambda: self.sala_spin.setValue(self.sala_spin.value()+app.SALA_STEP))
        dn.clicked.connect(lambda: self.sala_spin.setValue(max(0.0, self.sala_spin.value()-app.SALA_STEP)))
        for control in (self.sala_spin, up, dn, self.btn_save):
            control.setEnabled(app.is_administrator(self.current_user))
        if self.ars_combo.count() > 0:
            self.on_ars_change(self.ars_combo.currentText())
        dbtns = QDialogButtonBox(QDialogButtonBox.Close)
        close_button = dbtns.button(QDialogButtonBox.Close)
        if close_button:
            close_button.setText("Cerrar")
        dbtns.rejected.connect(self.reject)
        close_bar = QWidget()
        close_bar.setObjectName("ModernActionBar")
        close_bar_layout = QHBoxLayout(close_bar)
        close_bar_layout.setContentsMargins(10, 7, 10, 7)
        close_bar_layout.addStretch(1)
        close_bar_layout.addWidget(dbtns)
        layout.addWidget(close_bar)
        app.set_button_role(self.btn_add, 'success')
        app.set_button_role(self.btn_del, 'danger')
        app.set_button_role(self.btn_save, 'success')
        app.set_button_role(self.btn_save_profile, 'success')
        app.set_button_role(self.btn_import_ars_word, 'warning')
        for btn in dbtns.buttons(): app.set_button_role(btn, 'neutral')
        if parent and hasattr(parent, "theme_toggled"):
            parent.theme_toggled.connect(self.apply_ars_theme)
        self.apply_ars_theme(bool(getattr(parent, "is_dark_mode", False)))
        self._fit_initial_geometry()

    def _build_insurer_workspace(
        self, content_layout, configuration_box, profile_box, catalogs
    ):
        from ars_manager_workspace import InsurerWorkspace

        groups = [
            ("Tarifas", [configuration_box]),
            ("Perfil fiscal", [profile_box]),
            ("Catálogos", [catalogs]),
        ]
        moved = [configuration_box, profile_box, catalogs]
        if app.user_is_admin(self.current_user):
            self.btn_fuse = QPushButton("Fusionar con el nombre principal de Admisión")
            self.btn_fuse.clicked.connect(self.open_merge_dialog)
            self.btn_toggle_migrate.setText("Copiar catálogo entre ARS")
            groups.append(
                (
                    "Equivalencias",
                    [self.btn_fuse, self.btn_toggle_migrate, self.migration_group],
                )
            )
            moved.extend([self.btn_toggle_migrate, self.migration_group])
        for widget in moved:
            content_layout.removeWidget(widget)
        self.workspace = InsurerWorkspace(self, groups, self.ars_scroll_content)
        content_layout.addWidget(self.workspace, 1)

    def _fit_initial_geometry(self):
        available = self._available_geometry
        hint = self.sizeHint()
        target_width = min(
            max(560, available.width() - 32),
            max(self.minimumWidth(), min(1180, hint.width()), min(1180, int(available.width() * 0.90))),
        )
        target_height = min(
            max(430, available.height() - 32),
            max(self.minimumHeight(), min(760, hint.height()), min(760, int(available.height() * 0.90))),
        )
        self.resize(target_width, target_height)

    def apply_ars_theme(self, is_dark):
        tokens = app.visual_theme_tokens(bool(is_dark))
        background, panel, input_bg = tokens["bg"], tokens["input_bg"], tokens["input_bg"]
        text, muted, border, title = (
            tokens["text"], tokens["muted_text"], tokens["border"], tokens["title_color"]
        )
        self.setStyleSheet(
            app.get_stylesheet(bool(is_dark))
            + app.modern_module_stylesheet(bool(is_dark))
            + f"""
            QDialog#ARSManagerDialog {{
                background: {background}; color: {text};
            }}
            QDialog#ARSManagerDialog QLabel, QDialog#ARSManagerDialog QLineEdit, QDialog#ARSManagerDialog QTextEdit {{
                color: {text}; placeholder-text-color: {muted};
            }}
            QScrollArea#ARSManagerScroll,
            QScrollArea#ARSManagerScroll > QWidget > QWidget,
            QWidget#ARSManagerContent {{
                background: {background}; color: {text};
                border: none;
            }}
            QDialog#ARSManagerDialog QGroupBox {{
                background: {panel}; color: {title};
                border: 1px solid {border}; border-radius: 10px;
                margin-top: 14px; padding: 15px 11px 11px 11px;
            }}
            QDialog#ARSManagerDialog QGroupBox::title {{
                subcontrol-origin: margin; left: 12px; padding: 0 6px;
                background: {panel}; color: {title};
            }}
            QDialog#ARSManagerDialog QLineEdit,
            QDialog#ARSManagerDialog QComboBox,
            QDialog#ARSManagerDialog QSpinBox,
            QDialog#ARSManagerDialog QDoubleSpinBox {{
                background: {input_bg}; color: {text};
                border: 1px solid {border}; border-radius: 6px;
                padding: 6px;
            }}
            QGroupBox#ModernCard {{
                background: {panel}; border: 1px solid {border}; border-radius: 11px;
            }}
            QPushButton#ARSCategoryCard {{
                text-align: left; padding: 14px 18px; min-height: 36px;
                border-radius: 10px; font-size: 11pt; font-weight: 800;
                background: {tokens["audit_bg"]}; color: {title};
                border: 1px solid {border};
            }}
            QPushButton#ARSCategoryCard:hover {{
                background: {tokens["sel_bg"]}; color: {title};
            }}
            """
        )

    def showEvent(self, event):
        if not self._initially_centered:
            self._initially_centered = True
            self._center_on_parent()
        super().showEvent(event)

    def _center_on_parent(self):
        parent = self.parentWidget()
        screen = parent.screen() if parent and parent.screen() else self.screen()
        available = (
            screen.availableGeometry()
            if screen
            else QRect(0, 0, 1366, 768)
        )
        if self.width() > available.width():
            self.resize(available.width(), self.height())
        if self.height() > available.height():
            self.resize(self.width(), available.height())
        target = (
            parent.frameGeometry().center()
            if parent and parent.isVisible()
            else available.center()
        )
        frame = self.frameGeometry()
        frame.moveCenter(target)
        x = max(available.left(), min(frame.left(), available.right() - frame.width() + 1))
        y = max(available.top(), min(frame.top(), available.bottom() - frame.height() + 1))
        self.move(x, y)

    def refresh_ars(self, *, force=False):
        if force or self._ars_names is None:
            self._ars_names = app.ars_list()
        items = list(self._ars_names)
        self.ars_combo.clear(); self.ars_combo.addItems(items)
        if hasattr(self, 'mig_src'):
            self.mig_src.clear(); self.mig_src.addItems(items)
        if hasattr(self, 'mig_dst'):
            self.mig_dst.clear(); self.mig_dst.addItems(items)
        if hasattr(self, "workspace"):
            self.workspace.refresh_names(items)

    def _run_manager_action(self, operation):
        if self._manager_action_worker is not None:
            return

        def run():
            operation()
            return app.ars_list()

        self._manager_action_worker = app.HonorariumSettingsWorker(run, self)
        self._manager_action_worker.completed.connect(self._manager_action_done)
        self._manager_action_worker.failed.connect(
            lambda message: QMessageBox.warning(self, "Gestión de ARS", str(message))
        )
        self._manager_action_worker.finished.connect(self._manager_action_finished)
        self._manager_action_worker.finished.connect(
            self._manager_action_worker.deleteLater
        )
        self.workspace.setEnabled(False)
        self._manager_action_worker.start()

    def _manager_action_done(self, names):
        self._ars_names = list(names)
        self.refresh_ars()
        app.ARS_RUNTIME_CACHE.invalidate()

    def _manager_action_finished(self):
        self._manager_action_worker = None
        self.workspace.setEnabled(True)

    def open_merge_dialog(self):
        if not app.user_is_admin(self.current_user):
            return
        from ars_manager_workspace import InsurerMergeDialog

        dialog = InsurerMergeDialog(
            self._ars_names or [],
            lambda source, target: app.preview_ars_merge(source, target, self.current_user),
            lambda source, target, token: app.merge_billing_insurers(
                source, target, self.current_user, token
            ),
            app.HonorariumSettingsWorker,
            self,
        )
        if dialog.exec() == QDialog.Accepted:
            self._run_manager_action(lambda: None)

    def reject(self):
        if self._manager_action_worker is None and self._manager_load_worker is None:
            super().reject()

    def on_ars_change(self, name):
        if name and not app.medication_ars_is_selectable(name):
            self.sala_spin.setValue(0.0)
            self.consulta_spin.setValue(0.0)
            self._clear_profile_fields()
            return
        if not name:
            self._clear_profile_fields()
            return
        if self._manager_load_worker is not None:
            self._pending_manager_ars = name
            return
        worker = ARSManagerDataWorker(name, self)
        self._manager_load_worker = worker
        worker.completed.connect(self._on_manager_data_loaded)
        worker.failed.connect(self._on_manager_data_failed)
        worker.finished.connect(self._manager_data_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    @Slot(str, object, object, float)
    def _on_manager_data_loaded(self, name, runtime, profile, elapsed_ms):
        app.ARS_RUNTIME_CACHE.put(name, dict(runtime or {}))
        if name == self.ars_combo.currentText().strip():
            self.sala_spin.setValue(float(dict(runtime or {}).get("sala_emergencia") or 0.0))
            self.consulta_spin.setValue(float(dict(runtime or {}).get("consulta_price") or 0.0))
            self._apply_manager_profile(name, dict(profile or {}))
        app.write_runtime_log(
            f"Gestión ARS carga background_ms={float(elapsed_ms):.1f} ars={name}"
        )

    @Slot(str, str, float)
    def _on_manager_data_failed(self, name, error_type, elapsed_ms):
        self._clear_profile_fields()
        app.write_runtime_log(
            f"Gestión ARS error={error_type} background_ms={float(elapsed_ms):.1f} ars={name}"
        )

    def _manager_data_finished(self):
        self._manager_load_worker = None
        pending = self._pending_manager_ars
        self._pending_manager_ars = ""
        if pending:
            QTimer.singleShot(0, lambda: self.on_ars_change(pending))

    def _apply_manager_profile(self, name: str, profile: dict):
        self.profile_display_name.setText(str(profile.get("display_name") or name))
        self.profile_rnc.setText(str(profile.get("ars_rnc") or ""))
        self.profile_phone.setText(str(profile.get("ars_phone") or ""))
        self.profile_email.setText(str(profile.get("ars_email") or ""))
        self.profile_address.setPlainText(str(profile.get("ars_address") or ""))
        self.profile_notes.setPlainText(
            str(profile.get("administrative_notes") or "")
        )

    def _clear_profile_fields(self):
        for field in (
            self.profile_display_name,
            self.profile_rnc,
            self.profile_phone,
            self.profile_email,
        ):
            field.clear()
        self.profile_address.clear()
        self.profile_notes.clear()

    def save_profile(self):
        name = self.ars_combo.currentText().strip()
        if not name:
            return
        if not app.medication_ars_is_selectable(name):
            app.FloatingToast(
                "SENASA SUBSIDIADO no se factura en este módulo.",
                self, is_error=True,
            ).show()
            return
        display_name = self.profile_display_name.text().strip()
        if not display_name:
            app.FloatingToast(
                "Indica el nombre que se imprimirá para esta ARS.",
                self, is_error=True,
            ).show()
            self.profile_display_name.setFocus()
            return
        try:
            app.save_ars_billing_profile(
                name,
                {
                    "display_name": display_name,
                    "ars_rnc": self.profile_rnc.text().strip(),
                    "ars_address": self.profile_address.toPlainText().strip(),
                    "ars_phone": self.profile_phone.text().strip(),
                    "ars_email": self.profile_email.text().strip(),
                    "administrative_notes": self.profile_notes.toPlainText().strip(),
                },
                self.current_user,
            )
            app.log_action(
                self.current_user["username"],
                "Actualizar perfil ARS",
                name,
                module="Gestión ARS", entity_type="ars",
                entity_id=name, ars_name=name,
            )
            app.FloatingToast("Perfil de la ARS guardado", self).show()
        except Exception as exc:
            QMessageBox.warning(self, "Guardar perfil de ARS", str(exc))

    def migrate_ars(self):
        src = self.mig_src.currentText().strip()
        dst = self.mig_dst.currentText().strip()
        if not src or not dst or src == dst:
            app.FloatingToast("Selecciona ARS origen y destino distintas", self, is_error=True).show()
            return
        if not app.medication_ars_is_selectable(src) or not app.medication_ars_is_selectable(dst):
            app.FloatingToast("SENASA SUBSIDIADO no se factura en este módulo.", self, is_error=True).show()
            return
        confirm = QMessageBox.question(self, "Confirmar migración", f"¿Migrar todos los ítems de '{src}' a '{dst}'?\n\nSolo se agregarán los ítems que NO existan en '{dst}'. Los ítems ya existentes no se modificarán.")
        if confirm != QMessageBox.Yes:
            return
        try:
            with app.db_connect() as con:
                for cat in app.ARS_CATEGORIES:
                    con.execute("""
                        INSERT INTO ars_items(ars_id, categoria, nombre, precio, is_active)
                        SELECT a2.id, ai.categoria, ai.nombre, ai.precio, ai.is_active
                        FROM ars_items ai
                        JOIN ars a1 ON a1.id = ai.ars_id
                        JOIN ars a2 ON a2.nombre = %s
                        WHERE a1.nombre = %s AND ai.categoria = %s
                        ON CONFLICT(ars_id, categoria, nombre) DO NOTHING
                    """, (dst, src, cat))
            app.log_action(
                self.current_user["username"], "Migrar ARS",
                f"Origen: {src} · Destino: {dst}", module="Gestión ARS",
                entity_type="ars_migration", entity_id=f"{src}|{dst}",
                ars_name=f"{src} → {dst}",
            )
            app.ARS_RUNTIME_CACHE.invalidate(dst)
            app.FloatingToast(f"✅ Datos migrados: {src} → {dst}", self).show()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"No se pudo migrar: {e}")

    def add_ars(self):
        name, ok = app.QInputDialogWithText.get(self, "Nueva ARS", "Nombre de la ARS:")
        if not ok or not name.strip(): return
        if not app.medication_ars_is_selectable(name):
            app.FloatingToast("SENASA SUBSIDIADO no se factura en este módulo.", self, is_error=True).show()
            return
        if name.strip() in app.ars_list():
            app.FloatingToast("Ya existe una ARS con ese nombre", self, is_error=True).show()
            return
        app.upsert_ars(name.strip(), 0.0)
        app.log_action(self.current_user["username"], "Agregar ARS", name.strip(), ars_name=name.strip())
        self.refresh_ars(force=True); self.ars_combo.setCurrentText(name.strip())
        app.FloatingToast("✅ ARS agregada", self).show()

    def delete_ars_clicked(self):
        if not app.user_is_admin(self.current_user):
            return
        name = self.ars_combo.currentText()
        if not name: return
        if QMessageBox.question(self, "Eliminar", f"¿Eliminar '{name}'?") != QMessageBox.Yes: return
        self._run_manager_action(lambda: app.delete_ars(name, self.current_user))

    def save_price(self):
        if not app.is_administrator(self.current_user):
            QMessageBox.warning(self, "Tarifa de sala", "Sólo ADMIN puede modificar la tarifa de sala.")
            return
        name = self.ars_combo.currentText()
        if not name: return
        if not app.medication_ars_is_selectable(name):
            app.FloatingToast("SENASA SUBSIDIADO no se factura en este módulo.", self, is_error=True).show()
            return
        app.upsert_ars(name, self.sala_spin.value(), self.consulta_spin.value())
        app.ARS_RUNTIME_CACHE.invalidate(name)
        app.log_action(
            self.current_user["username"], "Actualizar tarifas ARS",
            f"{name} -> sala {self.sala_spin.value():.2f}; consulta {self.consulta_spin.value():.2f}",
            module="Gestión ARS", entity_type="ars", entity_id=name,
            ars_name=name,
        )
        app.FloatingToast("✅ Precio de sala guardado", self).show()

    def import_ars_word(self):
        if Document is None:
            QMessageBox.warning(self, "Importar Word", "Falta dependencia: python-docx.\nInstala con:\n\npip install python-docx")
            return
        ars_name = self.ars_combo.currentText().strip()
        if not ars_name:
            app.FloatingToast("Selecciona una ARS primero", self, is_error=True).show()
            return
        if not app.medication_ars_is_selectable(ars_name):
            app.FloatingToast("SENASA SUBSIDIADO no se factura en este módulo.", self, is_error=True).show()
            return
        path, _ = QFileDialog.getOpenFileName(self, "Seleccionar archivo Word", "", "Word (*.docx)")
        if not path: return
        try:
            target, summary = app.import_word_catalog(path, "Laboratorios", ars_name)
            is_universal = target == "universal"
            if is_universal:
                self.universal_catalog_changed = True
            app.log_action(
                self.current_user["username"],
                "Importar Word Universal" if is_universal else "Importar Word ARS",
                f"ARS: {ars_name} | Archivo: {os.path.basename(path)}",
                module="Gestión ARS",
                entity_type="catálogo_universal" if is_universal else "importación_ars",
                entity_id=os.path.basename(path),
                ars_name="CATÁLOGO UNIVERSAL" if is_universal else ars_name,
            )
            app.ARS_RUNTIME_CACHE.invalidate(ars_name)
            QMessageBox.information(
                self, "Importación completada",
                app.word_catalog_import_message(target, summary, ars_name),
            )
        except Exception as e:
            QMessageBox.critical(self, "Importar Word", f"Error al procesar el archivo:\n{e}")

    def open_category_editor(self, category: str):
        ars_name = self.ars_combo.currentText().strip()
        if not ars_name:
            app.FloatingToast("Selecciona una ARS primero", self, is_error=True).show()
            return
        if not app.medication_ars_is_selectable(ars_name):
            app.FloatingToast("SENASA SUBSIDIADO no se factura en este módulo.", self, is_error=True).show()
            return
        CatalogEditorDialog(category, ars_name, self).exec()

def add_secondary_logout_button(layout, main_window, source_module):
    if main_window is None or not hasattr(main_window, "request_logout"):
        return None
    # "mi" removes the doubt, in user and admin dialogs, about whose
    # session this button closes.
    button = QPushButton("Cerrar mi sesión")
    button.setProperty("semanticIcon", "logout")
    button.setToolTip("Cierra su propia sesión en este equipo.")
    app.set_button_role(button, "danger")
    button.clicked.connect(
        lambda _checked=False: main_window.request_logout(source_module)
    )
    layout.addWidget(button)
    return button


class UsersAdminDialog(QDialog):
    def __init__(self, current_user: dict, parent=None):
        super().__init__(parent)
        self.current_user = current_user
        self.setWindowTitle("Administración de usuarios")
        fit_admin_dialog(self, (1210, 690))
        is_dark = bool(getattr(parent, "is_dark_mode", False))
        lay = QVBoxLayout(self)
        self.btn_add = QPushButton("Crear usuario")
        self.btn_add.setEnabled(app.user_is_admin(self.current_user))
        self.btn_add.clicked.connect(self.create_user)
        app.set_button_role(self.btn_add, "success", is_dark=is_dark)
        lay.addWidget(
            admin_heading(
                "Administración de usuarios",
                "Consulta cuentas, permisos y sesiones desde el usuario seleccionado.",
                self.btn_add,
            )
        )

        search_bar = QHBoxLayout()
        search_label = QLabel("Buscar")
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("AdminSearch")
        self.search_edit.setPlaceholderText("Usuario, nombre o rol…")
        self.search_edit.setAccessibleName("Buscar cuenta por usuario, nombre o rol")
        self.search_edit.setClearButtonEnabled(True)
        search_label.setBuddy(self.search_edit)
        self.btn_refresh = QPushButton("Actualizar")
        app.set_button_role(self.btn_refresh, "secondary", is_dark=is_dark)
        self.btn_refresh.clicked.connect(self.load_users)
        search_bar.addWidget(search_label)
        search_bar.addWidget(self.search_edit, 1)
        search_bar.addWidget(self.btn_refresh)
        if app.user_is_admin(self.current_user):
            self.station_button = QPushButton("Estaciones")
            self.station_button.clicked.connect(self.open_stations)
            search_bar.addWidget(self.station_button)
        lay.addLayout(search_bar)
        self.user_count = admin_label(role="Status")
        lay.addWidget(self.user_count)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                "Usuario",
                "Nombre",
                "Rol",
                "Cuenta",
                "Sesión",
                "Creado",
                "Último acceso",
                "Recibos",
            ]
        )
        admin_table(
            self.table,
            {0: 165, 1: 220, 2: 130, 3: 95, 4: 105},
            stretch=1,
            hidden=(5, 6, 7),
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        self.user_inspector = RecordInspector(
            self.table,
            "Usuario seleccionado",
            "Selecciona un usuario para ver su ficha.",
        )
        lay.addWidget(AdminSplit(self.table, self.user_inspector), 1)

        row = QHBoxLayout()
        self.btn_manage = QPushButton("Acciones del usuario")
        app.set_button_role(self.btn_manage, "info", is_dark=is_dark)
        self.btn_manage.clicked.connect(self._open_user_actions)
        row.addWidget(self.btn_manage)
        row.addStretch(1)
        self.btn_logout = add_secondary_logout_button(
            row, parent, "Gestión de Usuarios"
        )
        close_button = QPushButton("Cerrar")
        app.set_button_role(close_button, "neutral", is_dark=is_dark)
        close_button.clicked.connect(self.reject)
        row.addWidget(close_button)
        lay.addLayout(row)
        self.search_edit.textChanged.connect(self._filter_users)
        self.table.itemSelectionChanged.connect(self._update_user_actions)
        self._update_user_actions()
        self.setStyleSheet(app.get_stylesheet(is_dark) + admin_styles(is_dark))
        self.load_users()
        self.search_edit.setFocus()

    def open_stations(self):
        from station_dialog import StationDialog
        if app.user_is_admin(self.current_user):
            StationDialog(self, app.db_connect).exec()

    def load_users(self):
        row = selected_table_row(self.table)
        current = self.table.item(row, 0).text() if row is not None else None
        try:
            counts = app.get_user_receipt_counts()
            active_sessions = app.get_active_sessions_map()
            users = app.list_users()
        except Exception as exc:
            self.user_count.setText(
                "No se pudieron cargar los usuarios. Pulsa Actualizar."
            )
            app.write_runtime_log(f"Administración de usuarios error={type(exc).__name__}")
            return
        self.table.setRowCount(0)
        for user in users:
            r = self.table.rowCount()
            self.table.insertRow(r)
            username = user["username"]
            session_status = "Activa" if username in active_sessions else "No activa"
            values = [
                username,
                user["full_name"],
                user["role"],
                "Activa" if int(user["is_active"]) else "Inactiva",
                session_status,
                user["created_at"] or "",
                user.get("last_login") or "",
                counts.get(username, 0)
            ]
            for c, val in enumerate(values):
                self.table.setItem(r, c, QTableWidgetItem(str(val)))
            if username == current:
                self.table.selectRow(r)
        self._filter_users(self.search_edit.text())

    def _filter_users(self, text):
        app.filter_table_widget(self.table, text)
        visible = sum(
            not self.table.isRowHidden(row) for row in range(self.table.rowCount())
        )
        self.user_count.setText(
            f"{visible} de {self.table.rowCount()} usuarios"
            if visible
            else "No hay usuarios que coincidan con la búsqueda."
        )
        self.user_inspector.refresh()
        self._update_user_actions()

    def _update_user_actions(self):
        allowed = (
            app.user_is_admin(self.current_user)
            or app.user_can_manage_sessions(self.current_user)
            or app.user_has_permission(
                self.current_user, app.PERMISSION_MANAGE_USER_PERMISSIONS
            )
        )
        self.btn_manage.setEnabled(
            allowed and selected_table_row(self.table) is not None
        )

    def _open_user_actions(self):
        if selected_table_row(self.table) is not None:
            menu = self._user_action_menu()
            menu.exec(self.btn_manage.mapToGlobal(self.btn_manage.rect().bottomLeft()))

    def edit_permissions(self):
        if not app.user_has_permission(
            self.current_user, app.PERMISSION_MANAGE_USER_PERMISSIONS
        ):
            app.FloatingToast(
                "No tienes permiso para administrar permisos individuales",
                self,
                is_error=True,
            ).show()
            return
        username = self._selected_username()
        if not username:
            return
        user = app.get_user(username)
        if not user:
            return
        from user_permissions_dialog import UserPermissionsDialog

        dialog = UserPermissionsDialog(
            user,
            app.PERMISSION_LABELS,
            app.ROLE_PERMISSIONS.get(app.normalize_role(user["role"]), set()),
            lambda values, previous: app.save_user_permission_overrides(
                username, values, self.current_user, expected=previous
            ),
            self,
        )
        if dialog.exec() == QDialog.Accepted:
            self.current_user.update(app.get_user(self.current_user["username"]) or {})

    def _selected_username(self):
        row = selected_table_row(self.table)
        if row is None:
            app.FloatingToast("Selecciona un usuario", self, is_error=True).show()
            return None
        return self.table.item(row, 0).text().strip()

    def create_user(self):
        if not app.user_is_admin(self.current_user):
            app.FloatingToast("Solo el administrador puede crear usuarios", self, is_error=True).show()
            return
        dlg = app.RegisterUserDialog(self, allow_role_choice=True)
        if dlg.exec() == QDialog.Accepted:
            created_username = dlg.username.text().strip()
            app.log_action(
                self.current_user["username"], "Crear usuario", created_username,
                module="Seguridad", entity_type="usuario",
                entity_id=created_username, role=self.current_user.get("role", ""),
            )
            app.FloatingToast("✅ Usuario creado", self).show()
            self.load_users()

    def toggle_active(self):
        if not app.user_is_admin(self.current_user):
            app.FloatingToast("Solo el administrador puede activar o desactivar usuarios", self, is_error=True).show()
            return
        username = self._selected_username()
        if not username: return
        user = app.get_user(username)
        if not user: return
        new_status = not bool(int(user["is_active"]))
        try:
            app.set_user_active(username, new_status, actor=self.current_user)
        except PermissionError as exc:
            app.FloatingToast(str(exc), self, is_error=True).show()
            return
        app.log_action(
            self.current_user["username"], "Cambiar estado usuario",
            f"{username} -> {'activo' if new_status else 'inactivo'}",
            module="Seguridad", entity_type="usuario", entity_id=username,
            role=self.current_user.get("role", ""),
        )
        app.FloatingToast("✅ Estado actualizado", self).show()
        self.load_users()

    def change_role(self):
        if not app.user_is_admin(self.current_user):
            app.FloatingToast("Solo el administrador puede cambiar roles", self, is_error=True).show()
            return
        username = self._selected_username()
        if not username: return
        user = app.get_user(username)
        if not user: return
        
        roles = list(app.ALL_ROLES)
        current_idx = roles.index(user["role"]) if user["role"] in roles else 0
        new_role, ok = QInputDialog.getItem(self, "Cambiar rol", "Selecciona el nuevo rol:", roles, current_idx, False)
        
        if ok and new_role and new_role != user["role"]:
            try:
                app.update_user_role(username, new_role, actor=self.current_user)
            except PermissionError as exc:
                app.FloatingToast(str(exc), self, is_error=True).show()
                return
            app.log_action(
                self.current_user["username"], "Cambiar rol",
                f"{username} -> {new_role}", module="Seguridad",
                entity_type="usuario", entity_id=username,
                role=self.current_user.get("role", ""),
            )
            app.FloatingToast("✅ Rol actualizado", self).show()
            self.load_users()

    def reset_password(self):
        if not app.user_is_admin(self.current_user):
            app.FloatingToast("Solo el administrador puede restablecer contraseñas", self, is_error=True).show()
            return
        username = self._selected_username()
        if not username: return
        new_pass, ok = app.QInputDialogWithText.get(self, "Restablecer contraseña", f"Nueva contraseña para {username}:")
        if not ok or not new_pass.strip(): return
        try:
            app.admin_reset_password(username, new_pass.strip(), actor=self.current_user)
        except (PermissionError, ValueError) as exc:
            app.FloatingToast(str(exc), self, is_error=True).show()
            return
        app.log_action(
            self.current_user["username"], "Reset de contraseña",
            f"Credencial restablecida para {username}", module="Seguridad",
            entity_type="usuario", entity_id=username,
            role=self.current_user.get("role", ""),
        )
        app.FloatingToast("✅ Contraseña restablecida", self).show()

    def show_context_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0: return
        self.table.setCurrentCell(row, 0)
        self.table.selectRow(row)
        menu = self._user_action_menu()
        if menu.actions():
            menu.exec(self.table.viewport().mapToGlobal(pos))

    def _user_action_menu(self):
        menu = QMenu(self)

        if app.user_has_permission(
            self.current_user, app.PERMISSION_MANAGE_USER_PERMISSIONS
        ):
            permissions_action = menu.addAction("Permisos individuales")
            permissions_action.triggered.connect(self.edit_permissions)
            menu.addSeparator()
        
        if app.user_is_admin(self.current_user):
            a_toggle = QAction("Activar o desactivar cuenta", self)
            a_role = QAction("Cambiar rol", self)
            a_reset = QAction("Restablecer contraseña", self)
            
            a_toggle.triggered.connect(self.toggle_active)
            a_role.triggered.connect(self.change_role)
            a_reset.triggered.connect(self.reset_password)
            
            menu.addAction(a_toggle)
            menu.addAction(a_role)
            menu.addAction(a_reset)
            menu.addSeparator()

        if app.user_can_manage_sessions(self.current_user):
            a_remote = menu.addAction("Cerrar sesión remota")
            a_remote.triggered.connect(self.close_remote_session)
        
        if app.user_is_admin(self.current_user):
            menu.addSeparator()
            a_delete = QAction("Eliminar usuario", self)
            a_delete.triggered.connect(self.delete_user)
            
            font = a_delete.font()
            font.setBold(True)
            a_delete.setFont(font)
            
            menu.addAction(a_delete)
            
        return menu

    def close_remote_session(self):
        if not app.user_can_manage_sessions(self.current_user):
            app.FloatingToast("No tienes permiso para cerrar sesiones remotas", self, is_error=True).show()
            return

        username = self._selected_username()
        if not username:
            return

        if username == self.current_user.get("username"):
            app.FloatingToast("No puedes cerrar remotamente tu propia sesión activa", self, is_error=True).show()
            return

        active_sessions = app.get_active_sessions_for_user(username)
        if not active_sessions:
            app.FloatingToast("Ese usuario no tiene una sesión activa en este momento", self, is_error=True).show()
            self.load_users()
            return

        selected_session = active_sessions[0]
        close_all = False
        if len(active_sessions) > 1:
            choices = [
                (
                    f"{session.get('device_name') or 'Equipo no identificado'} · "
                    f"Inicio: {session.get('login_at') or 'No disponible'} · "
                    f"Última actividad: {session.get('last_seen') or 'No disponible'}"
                )
                for session in active_sessions
            ]
            choices.append("Cerrar todas las sesiones activas")
            selected_label, accepted = QInputDialog.getItem(
                self,
                "Seleccionar sesión",
                "Selecciona la sesión que deseas cerrar:",
                choices,
                0,
                False,
            )
            if not accepted:
                return
            if selected_label == choices[-1]:
                close_all = True
            else:
                selected_session = active_sessions[choices.index(selected_label)]

        confirm = QMessageBox.question(
            self,
            "Cerrar sesión remota",
            (
                f"¿Deseas cerrar "
                f"{'todas las sesiones activas' if close_all else 'la sesión seleccionada'} "
                f"del usuario '{username}'?\n\n"
                "La estación afectada volverá al login automáticamente."
            ),
            QMessageBox.Yes | QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return

        try:
            app.request_remote_logout(
                username,
                self.current_user.get("username", "Sistema"),
                "CIERRE_REMOTO_ADMINISTRATIVO",
                session_id=(
                    "" if close_all
                    else str(selected_session.get("session_id") or "")
                ),
                close_all=close_all,
            )
            app.log_action(
                self.current_user["username"], "Cerrar sesión remota",
                f"Usuario: {username}", module="Seguridad",
                entity_type="sesion", entity_id=username,
                role=self.current_user.get("role", ""),
            )
            app.FloatingToast("✅ Orden de cierre enviada", self).show()
            self.load_users()
        except Exception as e:
            QMessageBox.critical(self, "Sesiones", f"No se pudo cerrar la sesión remota:\n{e}")

    def delete_user(self):
        if not app.user_is_admin(self.current_user):
            app.FloatingToast("Solo el administrador puede eliminar usuarios", self, is_error=True).show()
            return
        username = self._selected_username()
        if not username: return
        
        if username == self.current_user.get("username"):
            app.FloatingToast("No puedes eliminar tu propio usuario activo", self, is_error=True).show()
            return
            
        res = QMessageBox.question(
            self, 
            "Eliminar Usuario", 
            f"¿Estás seguro de que deseas ELIMINAR permanentemente al usuario '{username}'?\n\nEsta acción no se puede deshacer.", 
            QMessageBox.Yes | QMessageBox.No
        )
        
        if res == QMessageBox.Yes:
            try:
                app.delete_user_db(username, actor=self.current_user)
                app.log_action(
                    self.current_user["username"], "Eliminar usuario",
                    f"Usuario eliminado del sistema: {username}",
                    module="Seguridad", entity_type="usuario",
                    entity_id=username, role=self.current_user.get("role", ""),
                )
                app.FloatingToast("✅ Usuario eliminado", self).show()
                self.load_users()
            except Exception as e:
                QMessageBox.critical(self, "Error", f"No se pudo eliminar el usuario:\n{e}")
