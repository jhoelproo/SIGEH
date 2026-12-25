"""Admission form: the birth date fills the age, which then cannot drift."""

from __future__ import annotations

from datetime import date

import pytest
from PySide6.QtWidgets import QApplication

from patient_birth_date import age_at
from tests.test_admission_initial_layout_20260822 import _build_admission_widget


@pytest.fixture
def qapp(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.fixture
def form(qapp, tmp_path, monkeypatch):
    _app, shell, _stack, _billing, widget = _build_admission_widget(tmp_path, monkeypatch)
    try:
        yield widget.admission
    finally:
        # Without this its pending timers run inside the next test.
        widget.shutdown()
        shell.close()
        shell.deleteLater()
        _app.processEvents()


def _years_ago(years: int) -> date:
    today = date.today()
    return date(today.year - years, today.month, min(today.day, 28))


def _type_birth_date(form, value: str):
    form.entry_nacimiento.delete(0, "end")
    form.entry_nacimiento.insert(0, value)
    form._actualizar_edad_desde_nacimiento()


def _fill_required(form, monkeypatch):
    errors = []
    monkeypatch.setattr(form, "_highlight_error", lambda widget, message: errors.append(message))
    monkeypatch.setattr(
        "ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6.messagebox.askyesno",
        lambda *a, **k: True,
    )
    form.entry_nombre.insert(0, "PACIENTE SINTETICA")
    form.entry_telefono.insert(0, "8095550101")
    form.entry_ars.insert(0, "SIN SEGURO")
    return errors


def test_birth_date_fills_the_age_and_locks_it(form):
    born = _years_ago(36)
    _type_birth_date(form, born.strftime("%d/%m/%Y"))
    assert (int(form.entry_edad.get()), form.unidad_edad.get()) == age_at(born)
    assert not form.entry_edad.isEnabled()
    assert not form.combo_unidad.isEnabled()


def test_newborn_age_is_counted_in_days(form):
    today = date.today()
    _type_birth_date(form, today.strftime("%d/%m/%Y"))
    assert (form.entry_edad.get(), form.unidad_edad.get()) == ("0", "Días")


def test_clearing_the_birth_date_allows_typing_the_age_again(form):
    _type_birth_date(form, _years_ago(36).strftime("%d/%m/%Y"))
    _type_birth_date(form, "")
    assert form.entry_edad.isEnabled() and form.combo_unidad.isEnabled()


def test_incomplete_birth_date_leaves_the_age_editable(form):
    _type_birth_date(form, "05/03/19")
    assert form.entry_edad.isEnabled()


def test_saved_data_carries_the_birth_date_and_its_age(form, monkeypatch):
    errors = _fill_required(form, monkeypatch)
    born = _years_ago(36)
    _type_birth_date(form, born.strftime("%d/%m/%Y"))
    datos, _hoja = form._validar_campos_o_alertar()
    assert errors == []
    assert datos["FechaNacimiento"] == born.isoformat()
    assert (datos["Edad_num"], datos["Unidad"]) == age_at(born)


def test_age_is_recomputed_when_saving(form, monkeypatch):
    _fill_required(form, monkeypatch)
    born = _years_ago(36)
    _type_birth_date(form, born.strftime("%d/%m/%Y"))
    form.entry_edad.setEnabled(True)
    form.entry_edad.delete(0, "end")
    form.entry_edad.insert(0, "99")
    datos, _hoja = form._validar_campos_o_alertar()
    assert datos["Edad_num"] == age_at(born)[0]


def test_wrong_birth_date_blocks_the_registration(form, monkeypatch):
    errors = _fill_required(form, monkeypatch)
    form.entry_edad.insert(0, "30")
    form.entry_nacimiento.insert(0, "31/02/1990")
    assert form._validar_campos_o_alertar() is None
    assert errors == ["La fecha de nacimiento no existe en el calendario."]


def test_without_birth_date_the_typed_age_is_used(form, monkeypatch):
    errors = _fill_required(form, monkeypatch)
    form.entry_edad.insert(0, "30")
    datos, _hoja = form._validar_campos_o_alertar()
    assert errors == []
    assert (datos["Edad_num"], datos["Unidad"], datos["FechaNacimiento"]) == (30, "Años", "")


def test_known_patient_brings_the_birth_date(form):
    born = _years_ago(40)
    form._apply_patient_ui({"nombre": "PACIENTE", "fecha_nacimiento": born.isoformat()})
    assert form.entry_nacimiento.get() == born.strftime("%d/%m/%Y")
    assert (int(form.entry_edad.get()), form.unidad_edad.get()) == age_at(born)
    assert not form.entry_edad.isEnabled()


def test_patient_without_birth_date_keeps_what_staff_typed(form):
    typed = _years_ago(25).strftime("%d/%m/%Y")
    _type_birth_date(form, typed)
    form._apply_patient_ui({"nombre": "PACIENTE", "fecha_nacimiento": ""})
    assert form.entry_nacimiento.get() == typed


def test_switching_patient_drops_the_previous_autofilled_birth_date(form):
    form._apply_patient_ui({"nombre": "PRIMERA", "fecha_nacimiento": "1990-03-05"})
    form._apply_patient_ui({"nombre": "SEGUNDA", "fecha_nacimiento": None})
    assert form.entry_nacimiento.get() == ""
    assert form.entry_edad.isEnabled()


def test_clearing_the_form_clears_the_birth_date(form, monkeypatch):
    monkeypatch.setattr(form, "_preguntar_limpiar", lambda *a, **k: True, raising=False)
    _type_birth_date(form, _years_ago(36).strftime("%d/%m/%Y"))
    form.limpiar_campos()
    assert form.entry_nacimiento.get() == ""
    assert form.entry_edad.get() == ""
    assert form.entry_edad.isEnabled() and form.combo_unidad.isEnabled()


def test_keyboard_reaches_the_birth_date_before_the_age(form):
    order = form._tab_order
    assert order.index(form.entry_nacimiento) == order.index(form.entry_edad) - 1
