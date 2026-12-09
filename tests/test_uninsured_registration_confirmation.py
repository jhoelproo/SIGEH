from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admission
from tests import test_rn_gineco_history as newborn_tests

manager = newborn_tests.manager
REAL_CONFIRMATION = admission.messagebox.askyesno


@pytest.fixture
def form(monkeypatch):
    window = Mock(
        app_settings={},
        _final_revalidation_ready=False,
        _final_revalidation_in_progress=False,
        _sheet_validation_running=False,
    )
    fields = {
        "nombre": "PACIENTE SINTETICO",
        "telefono": "8095550101",
        "cedula": "00100000011",
        "nss": "",
        "direccion": "CALLE DE PRUEBA",
        "nacionalidad": "DOMINICANA",
        "ars": "SIN SEGURO",
        "edad": "30",
        "nacimiento": "",
    }
    for name, value in fields.items():
        getattr(window, f"entry_{name}").get.return_value = value
    window.var_sexo.get.return_value = "Femenino"
    window.var_urgencia.get.return_value = False
    window.unidad_edad.get.return_value = "Años"
    window.determinar_hoja.return_value = "GENERAL"
    window._begin_final_patient_revalidation.return_value = False
    window._begin_sheet_operational_validation.return_value = False
    window._generation_turn_config.return_value = {"id": 1, "representante": "QA"}
    window._buscar_duplicado_turno_actual.return_value = None
    window.db.guardar_atencion.return_value = 41
    window.db.obtener_revision_nss_atencion.return_value = None
    window._validar_campos_o_alertar.side_effect = lambda: (
        admission.App._validar_campos_o_alertar(window)
    )
    monkeypatch.setattr(
        admission.tk, "BooleanVar", lambda **_kw: SimpleNamespace(get=lambda: False)
    )
    monkeypatch.setattr(admission.messagebox, "askyesno", Mock(return_value=True))
    monkeypatch.setattr(
        admission.messagebox,
        "showerror",
        Mock(side_effect=AssertionError("Error inesperado durante el registro")),
    )
    return window


@pytest.mark.parametrize("nss", ["", "SIN SEGURO", "N/S", "NO"])
def test_uninsured_registration_confirms_once_and_preserves_the_listing(form, nss):
    form.entry_nss.get.return_value = nss

    admission.App.generar_pdf(form)

    admission.messagebox.askyesno.assert_called_once()
    text = admission.messagebox.askyesno.call_args.args[1]
    assert "SIN SEGURO" in text
    assert "historial sin seguro" in text
    assert "Excel" in text
    assert "facturación" in text
    form.db.guardar_atencion.assert_called_once()
    form._iniciar_salida_atencion.assert_called_once()
    form._highlight_error.assert_not_called()


@pytest.mark.parametrize(
    "name,nss", [("RN- MADRE DE PRUEBA", ""), ("PACIENTE DEMO", "1234567")]
)
def test_additional_warnings_appear_in_the_same_confirmation(form, name, nss):
    form.entry_nombre.get.return_value = name
    form.entry_nss.get.return_value = nss

    admission.App.generar_pdf(form)

    admission.messagebox.askyesno.assert_called_once()
    text = admission.messagebox.askyesno.call_args.args[1]
    assert "historial sin seguro" in text
    assert ("nombre de la madre" in text) is name.startswith("RN-")
    assert ("NSS parece incompleto" in text) is bool(nss)


@pytest.mark.parametrize(
    "confirmation,warning", [(False, False), (False, True), (True, False), (True, True)]
)
def test_uninsured_registration_respects_both_existing_preferences(
    form, confirmation, warning
):
    form.app_settings.update(
        validation_confirm_before_generate=confirmation,
        validation_warn_ars_sin_seguro=warning,
    )
    admission.App.generar_pdf(form)
    assert admission.messagebox.askyesno.call_count == int(confirmation or warning)
    form.db.guardar_atencion.assert_called_once()


def test_newborn_warning_is_preserved_when_other_confirmations_are_disabled(form):
    form.entry_nombre.get.return_value = "RN- MADRE DE PRUEBA"
    form.app_settings.update(
        validation_confirm_before_generate=False,
        validation_warn_ars_sin_seguro=False,
    )
    admission.App.generar_pdf(form)
    admission.messagebox.askyesno.assert_called_once()
    assert "nombre de la madre" in admission.messagebox.askyesno.call_args.args[1]


def test_cancelling_the_single_notice_does_not_save_or_start_output(form):
    admission.messagebox.askyesno.return_value = False
    admission.App.generar_pdf(form)
    admission.messagebox.askyesno.assert_called_once()
    form.db.guardar_atencion.assert_not_called()
    form._iniciar_salida_atencion.assert_not_called()
    form.limpiar_campos.assert_not_called()
    assert (
        form.boton_generar_pdf.config.call_args.kwargs["state"] == admission.tk.NORMAL
    )


@pytest.mark.parametrize(
    "patient_refresh,shift_refresh",
    [(False, False), (False, True), (True, False), (True, True)],
)
def test_asynchronous_revalidation_does_not_repeat_the_notice(
    form, patient_refresh, shift_refresh
):
    if patient_refresh:
        form._begin_final_patient_revalidation.side_effect = [True, False]
        admission.App.generar_pdf(form)
        admission.messagebox.askyesno.assert_not_called()
        form.db.guardar_atencion.assert_not_called()
        form._final_revalidation_ready = True
    if shift_refresh:
        form._begin_sheet_operational_validation.side_effect = [True, False]
        admission.App.generar_pdf(form)
        admission.messagebox.askyesno.assert_not_called()
        form.db.guardar_atencion.assert_not_called()
    admission.App.generar_pdf(form)
    admission.messagebox.askyesno.assert_called_once()
    form.db.guardar_atencion.assert_called_once()


def test_uninsured_reentry_keeps_both_the_origin_and_listing_notice(form):
    form._buscar_duplicado_turno_actual.return_value = {"id": 17}
    form._atender_duplicado_turno.return_value = {
        "EsReingreso": True,
        "AtencionOrigenId": 17,
    }
    admission.App.generar_pdf(form)
    admission.messagebox.askyesno.assert_called_once()
    text = admission.messagebox.askyesno.call_args.args[1]
    assert "reingreso autorizado" in text and "#17" in text
    assert "historial sin seguro" in text and "listado de Excel" in text
    assert form.db.guardar_atencion.call_args.args[0]["AtencionOrigenId"] == 17


@pytest.mark.parametrize(
    "field,value",
    [
        ("nombre", ""),
        ("telefono", "123"),
        ("edad", "-1"),
        ("edad", "131"),
        ("cedula", "123"),
        ("nss", "INVALIDO"),
        ("nss", "00000000"),
    ],
)
def test_invalid_fields_still_block_registration_before_confirmation(
    form, field, value
):
    getattr(form, f"entry_{field}").get.return_value = value
    admission.App.generar_pdf(form)
    form._highlight_error.assert_called_once()
    admission.messagebox.askyesno.assert_not_called()
    form.db.guardar_atencion.assert_not_called()


def test_insured_registration_keeps_the_existing_final_confirmation(form):
    form.entry_ars.get.return_value = "FUTURO"
    form.entry_nss.get.return_value = "12345678"
    admission.App.generar_pdf(form)
    admission.messagebox.askyesno.assert_called_once_with(
        "Confirmación", "¿Guardar esta atención y actualizar el listado?"
    )
    assert form.db.guardar_atencion.call_args.args[0]["Aseguradora (ARS)"] == "FUTURO"


@pytest.mark.parametrize("accepted", [False, True])
def test_insured_newborn_warning_is_still_validated(form, accepted):
    form.entry_nombre.get.return_value = "RN- MADRE DE PRUEBA"
    form.entry_ars.get.return_value = "FUTURO"
    form.entry_nss.get.return_value = "12345678"
    admission.messagebox.askyesno.return_value = accepted
    result = admission.App._validar_campos_o_alertar(form)
    admission.messagebox.askyesno.assert_called_once()
    assert admission.messagebox.askyesno.call_args.args[0] == "Revisión de datos"
    assert "nombre de la madre" in admission.messagebox.askyesno.call_args.args[1]
    assert bool(result) is accepted


def test_a_new_registration_always_has_its_own_single_notice(form):
    for _ in range(2):
        admission.App.generar_pdf(form)
    assert admission.messagebox.askyesno.call_count == 2
    assert form.db.guardar_atencion.call_count == 2


def test_the_single_confirmation_keeps_real_uninsured_persistence(form, manager):
    form.db = manager
    form._generation_turn_config.return_value = manager.test_shift
    admission.App.generar_pdf(form)
    admission.messagebox.askyesno.assert_called_once()
    record = manager.obtener_atencion_por_id(1)
    assert record["ars"] == "SIN SEGURO"
    assert record["nombre"] == "PACIENTE SINTETICO"
    assert len(manager.listar_atenciones_sin_seguro()) == 1
    form._iniciar_salida_atencion.assert_called_once()


def test_real_dialog_shows_all_warnings_and_the_existing_output_notice(
    form, monkeypatch
):
    from pathlib import Path

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication, QMessageBox

    application = QApplication.instance() or QApplication([])
    original_font = application.font()
    assert QFontDatabase.addApplicationFont("C:/Windows/Fonts/segoeui.ttf") >= 0
    application.setFont(QFont("Segoe UI", 10))
    form.entry_nombre.get.return_value = "RN- MADRE DE PRUEBA"
    form.entry_nss.get.return_value = "1234567"
    form.determinar_hoja.return_value = "GINECOLOGIA"
    form.app_settings.update(gineco_envio_activo=True, gineco_modo_salida="Solo enviar")
    monkeypatch.setattr(admission.derivaciones_gineco, "habilitada", lambda: False)
    monkeypatch.setattr(admission.messagebox, "askyesno", REAL_CONFIRMATION)
    dialogs = []

    def accept_dialog():
        for widget in application.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                dialogs.append(widget.text())
                target = Path("output/uninsured-confirmation-dialog.png")
                target.parent.mkdir(exist_ok=True)
                assert widget.grab().save(str(target))
                widget.button(QMessageBox.Yes).click()

    timer = QTimer()
    timer.timeout.connect(accept_dialog)
    timer.start(20)
    try:
        admission.App.generar_pdf(form)
    finally:
        timer.stop()
        application.setFont(original_font)
    assert len(dialogs) == 1
    for content in (
        "historial sin seguro",
        "listado de Excel",
        "NSS parece incompleto",
        "nombre de la madre",
        "enviará a Ginecología",
        "quedará pendiente",
    ):
        assert content in dialogs[0]
    form.db.guardar_atencion.assert_called_once()
