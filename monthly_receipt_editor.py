"""«Corregir datos para el envío»: one receipt of a pending ARS list.

Moved out of CALCULOS_QT.py unchanged in behaviour; CALCULOS_QT re-exports
MonthlyReceiptEditorDialog so existing callers and tests keep working.
"""

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from sigeh_visual_theme import owner_is_dark as widget_is_dark
from sigeh_visual_theme import visual_theme_tokens


class MonthlyReceiptEditorDialog(QDialog):
    """Corrige los datos compartidos entre el recibo y el expediente pendiente."""

    def __init__(self, receipt: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Corregir datos para el envío")
        self.setMinimumWidth(540)
        root = QVBoxLayout(self)
        self._original_patient_name = str(
            receipt.get("patient_snapshot") or receipt.get("nombre") or ""
        )
        from monthly_receipt_fields import receipt_service_date_snapshot

        self._original_service_date = receipt_service_date_snapshot(receipt)

        patient = QLabel(
            f"{self._original_patient_name}\nRecibo {receipt.get('numero') or ''}"
        )
        patient.setTextFormat(Qt.TextFormat.PlainText)
        patient.setWordWrap(True)
        patient.setObjectName("DesignValue")
        root.addWidget(patient)

        hint = QLabel(
            "El nombre, la fecha, la identificación, la autorización, la especialidad "
            "y el diagnóstico se actualizan en el recibo y sus listados pendientes. "
            "Si está vinculado, también se corrigen en Admisión. La corrección queda "
            "registrada."
        )
        hint.setWordWrap(True)
        hint_tokens = visual_theme_tokens(widget_is_dark(parent))
        hint.setStyleSheet(
            f"background:{hint_tokens['info_bg']}; color:{hint_tokens['info_text']}; "
            f"border:1px solid {hint_tokens['border_subtle']}; "
            "border-radius:6px; padding:8px;"
        )
        root.addWidget(hint)

        from workspace_design import workspace_styles, title

        self.setStyleSheet(
            workspace_styles(bool(getattr(parent, "_monthly_design_dark", False)))
        )
        root.insertWidget(0, title("Corregir datos para el envío"))
        form = QGridLayout()
        from monthly_receipt_fields import list_document_options, normalize_document_type
        self.document_type = QComboBox()
        self.document_type.addItems(list_document_options(receipt.get("ars_snapshot") or receipt.get("ars")))
        current_type = str(receipt.get("document_type_snapshot") or "NSS").upper()
        self.document_type.setCurrentText(normalize_document_type(current_type))
        self.document_number = QLineEdit(
            str(receipt.get("document_number_snapshot") or "")
        )
        self.document_number.setPlaceholderText("Número que aparecerá en el listado")
        self.authorization = QLineEdit(str(receipt.get("authorization_snapshot") or ""))
        self.authorization.setPlaceholderText("Número de autorización")
        from billing_specialties import (
            SpecialtyComboBox,
            normalized_specialty,
            specialty_values,
        )

        self._normalize_specialty = normalized_specialty
        self.patient_name = QLineEdit(self._original_patient_name)
        self.patient_name.setMaxLength(160)
        form.addWidget(QLabel("Nombre del paciente"), 0, 0, 1, 2)
        form.addWidget(self.patient_name, 1, 0, 1, 2)
        choices = specialty_values(getattr(parent, "current_receipts", ()))
        self.specialty = SpecialtyComboBox(
            receipt.get("specialty_snapshot") or "EMERGENCIOLOGÍA", choices
        )
        self._install_service_date()
        self._original_diagnosis = str(
            receipt.get("receipt_diagnosis") or receipt.get("dx") or ""
        )
        self.diagnosis = QLineEdit(self._original_diagnosis)
        self.diagnosis.setPlaceholderText("Diagnóstico del recibo")
        self.diagnosis.setMaxLength(300)
        controller = getattr(
            parent.window() if parent is not None else None,
            "recommendation_controller",
            None,
        )
        if controller is not None:
            from diagnosis_recommendation_ui import DiagnosisCompletion

            self._diagnosis_completion = DiagnosisCompletion(
                self.diagnosis, controller.catalog, self
            )
        self.document_label = QLabel(self.document_type.currentText())
        self.document_type.currentTextChanged.connect(self.document_label.setText)
        for row, column, caption, control in (
            (2, 0, "Tipo de documento", self.document_type),
            (2, 1, "Autorización", self.authorization),
            (4, 0, self.document_label, self.document_number),
            (4, 1, "Especialidad", self.specialty),
            (6, 0, "Fecha de servicio", self.service_date),
            (6, 1, "Diagnóstico", self.diagnosis),
        ):
            self._add_correction_control(form, row, column, caption, control)
        self.document_number.setMaxLength(24)
        from authorization_validation import install_authorization_validator

        install_authorization_validator(self.authorization)
        root.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Save)
        buttons.button(QDialogButtonBox.Save).setText("Guardar corrección")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _install_service_date(self):
        initial_date = QDate.fromString(self._original_service_date[:10], "yyyy-MM-dd")
        self._service_date_readable = initial_date.isValid()
        self._service_date_touched = False
        self.service_date = QDateEdit(
            initial_date if initial_date.isValid() else QDate.currentDate()
        )
        self.service_date.setCalendarPopup(True)
        self.service_date.setDisplayFormat("dd-MM-yyyy")
        if not self._service_date_readable:
            # The picker needs some date; today must not be saved by accident.
            self.service_date.setToolTip(
                "La fecha guardada no se puede leer"
                f" («{self._original_service_date or 'vacía'}»). Se conserva tal"
                " cual salvo que elijas otra fecha aquí."
            )
        self.service_date.dateChanged.connect(self._mark_service_date_touched)

    def _mark_service_date_touched(self, _date=None):
        self._service_date_touched = True

    def _service_date_values(self):
        if self._service_date_readable:
            return {
                "service_date": self.service_date.date().toString("yyyy-MM-dd"),
                "expected_service_date": self._original_service_date or None,
            }
        if not self._service_date_touched:
            return {}
        # An unreadable stored date cannot be compared; the chosen date wins.
        return {"service_date": self.service_date.date().toString("yyyy-MM-dd")}

    @staticmethod
    def _add_correction_control(form, row, column, caption, control):
        form.addWidget(
            caption if isinstance(caption, QLabel) else QLabel(caption), row, column
        )
        form.addWidget(control, row + 1, column)

    def values(self) -> dict:
        return {
            "document_type": self.document_type.currentText(),
            "document_number": self.document_number.text().strip(),
            "authorization": self.authorization.text().strip(),
            "specialty": self._normalize_specialty(self.specialty.currentText()),
            "patient_name": self.patient_name.text().strip(),
            "expected_patient_name": self._original_patient_name,
            **self._service_date_values(),
            # Unchanged text keeps the stored diagnosis exactly as it is.
            **(
                {
                    "diagnosis": self.diagnosis.text().strip(),
                    "expected_diagnosis": self._original_diagnosis,
                }
                if self.diagnosis.text().strip() != self._original_diagnosis.strip()
                else {}
            ),
        }
