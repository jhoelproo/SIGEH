"""Urgencies only on the general sheet; ID card and phone write their own hyphens."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStackedWidget

import service_area
from admission_sheet_state import confirmed_turn_config
from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as v15
from ADMISION_PYSIDE6_V15 import qt_compat as compat
from tests.test_admission_oct08_corrections import state
from tests.test_patient_birth_date_form import (  # noqa: F401
    _fill_required,
    _type_birth_date,
    _years_ago,
    form,
    qapp,
)

CEDULA, PHONE = compat.CEDULA_GROUPS, compat.PHONE_GROUPS
GENERAL_TEXT = "Atención de urgencia (conteo aparte)"


@pytest.fixture
def entry(qapp):  # noqa: F811
    created = []

    def build(groups):
        widget = compat.Entry(None, digit_groups=groups)
        created.append(widget)
        return widget

    yield build
    for widget in created:
        widget.deleteLater()


def _paste(widget, text):
    QApplication.clipboard().setText(text)
    widget.paste()


def _type(field, text):
    field.setEnabled(True)  # Locked until a shift is confirmed, which these tests skip.
    QTest.keyClicks(field, text)


# Hyphens ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "groups,typed,shown",
    [
        (CEDULA, "402", "402"),
        (CEDULA, "4021", "402-1"),
        (CEDULA, "40212345678", "402-1234567-8"),
        (PHONE, "8095", "809-5"),
        (PHONE, "8095550101", "809-555-0101"),
        (PHONE, "809-555-0101", "809-555-0101"),
        (PHONE, "80a9 55", "809-55"),
        (PHONE, "80955501019", "809-555-0101"),
    ],
)
def test_typing_writes_the_hyphens_and_the_value_keeps_only_digits(entry, groups, typed, shown):
    field = entry(groups)
    QTest.keyClicks(field, typed)
    assert field.text() == shown
    assert field.get() == shown.replace("-", "")
    assert field.cursorPosition() == len(shown)


@pytest.mark.parametrize(
    "groups,pasted,shown",
    [
        (PHONE, "8095550101", "809-555-0101"),
        (PHONE, " 809-555-0101 ", "809-555-0101"),
        (PHONE, "+1 (809) 555-0101", "809-555-0101"),
        (CEDULA, "001-0000000-1", "001-0000000-1"),
        (CEDULA, "00100000001", "001-0000000-1"),
        (CEDULA, "001000000012", ""),
    ],
)
def test_pasting_accepts_both_forms_and_rejects_what_does_not_fit(entry, groups, pasted, shown):
    field = entry(groups)
    _paste(field, pasted)
    assert field.text() == shown


def test_backspace_empties_the_field_without_stopping_at_a_hyphen(entry):
    field = entry(PHONE)
    QTest.keyClicks(field, "8095550101")
    left = []
    for _ in range(10):
        QTest.keyClick(field, Qt.Key_Backspace)
        left.append(field.get())
    assert left == ["8095550101"[:size] for size in range(9, -1, -1)]


def test_editing_in_the_middle_keeps_the_cursor_on_its_digit(entry):
    field = entry(PHONE)
    QTest.keyClicks(field, "809555010")
    field.setCursorPosition(4)  # 809-|555-010
    QTest.keyClicks(field, "7")
    assert (field.text(), field.cursorPosition()) == ("809-755-5010", 5)
    QTest.keyClick(field, Qt.Key_Backspace)
    assert field.text() == "809-555-010"
    field.setCursorPosition(4)
    QTest.keyClick(field, Qt.Key_Backspace)  # Crosses the hyphen.
    assert field.get() == "80555010"
    field.setCursorPosition(3)
    QTest.keyClick(field, Qt.Key_Delete)
    assert field.get() == "8055010"
    field.setSelection(0, 3)
    QTest.keyClicks(field, "9")
    assert field.get() == "95010"


@pytest.mark.parametrize("old", ["N/A", "PP1234567", "001000000012345", ""])
def test_old_data_that_does_not_fit_is_shown_as_it_is(entry, old):
    field = entry(CEDULA)
    field.insert(0, old)
    assert field.text() == old
    assert field.get() == old


def test_a_longer_stored_number_can_be_shortened(entry):
    field = entry(PHONE)
    field.insert(0, "809555010199")
    for _ in range(2):
        QTest.keyClick(field, Qt.Key_Backspace)
    assert field.text() == "809-555-0101"


def test_plain_fields_do_not_change(entry):
    field = entry(None)
    QTest.keyClicks(field, "8095550101")
    assert field.text() == field.get() == "8095550101"


def test_the_form_saves_digits(form, monkeypatch):  # noqa: F811
    errors = _fill_required(form, monkeypatch)
    form.entry_telefono.delete(0, "end")
    _type(form.entry_telefono, "8095550101")
    _type(form.entry_cedula, "00100000001")
    form.entry_edad.insert(0, "30")
    assert form.entry_telefono.text() == "809-555-0101"
    assert form.entry_cedula.text() == "001-0000000-1"
    monkeypatch.setattr(v15, "is_valid_cedula_key", lambda _value: True)
    result = form._validar_campos_o_alertar()
    assert result, errors
    assert (result[0]["Cédula"], result[0]["Teléfono"]) == ("00100000001", "8095550101")


# Urgencies on screen ----------------------------------------------------------


def _shown(form):  # noqa: F811
    return form.var_urgencia.get(), form.check_urgencia.isEnabled(), form.check_urgencia.text()


def test_typing_an_adult_age_keeps_the_mark(form):  # noqa: F811
    form.var_sexo.set("Masculino")
    form.check_urgencia.click()
    _type(form.entry_edad, "4")
    assert _shown(form) == (False, False, "Urgencia: no aplica en Pediatría")
    _type(form.entry_edad, "5")
    assert _shown(form) == (True, True, GENERAL_TEXT)


def test_age_unit_and_pregnancy_decide_whether_it_applies(form):  # noqa: F811
    form.var_sexo.set("Femenino")
    form.entry_edad.insert(0, "30")
    form.check_urgencia.click()
    form.var_embarazada.set(True)
    assert _shown(form) == (False, False, "Urgencia: no aplica en Ginecología")
    form.var_embarazada.set(False)
    assert _shown(form) == (True, True, GENERAL_TEXT)
    form.unidad_edad.set("Meses")
    assert _shown(form)[:2] == (False, False)
    form.unidad_edad.set("Años")
    assert _shown(form)[:2] == (True, True)


def test_the_birth_date_also_decides(form):  # noqa: F811
    form.check_urgencia.click()
    _type_birth_date(form, _years_ago(6).strftime("%d/%m/%Y"))
    assert _shown(form)[:2] == (False, False)
    _type_birth_date(form, _years_ago(40).strftime("%d/%m/%Y"))
    assert _shown(form)[:2] == (True, True)


def test_clearing_forgets_the_mark_and_undo_brings_it_back(form, monkeypatch):  # noqa: F811
    _fill_required(form, monkeypatch)
    form.check_urgencia.click()
    form.entry_edad.insert(0, "4")
    form._guardar_formulario_actual()
    form.limpiar_campos()
    assert _shown(form) == (False, True, GENERAL_TEXT)
    form.entry_edad.insert(0, "40")
    assert form.var_urgencia.get() is False
    form._restaurar_formulario()
    assert _shown(form)[:2] == (False, False)
    form.entry_edad.insert("end", "5")
    assert _shown(form)[:2] == (True, True)


def test_tab_skips_the_urgency_while_it_does_not_apply(form):  # noqa: F811
    window = form.entry_edad.window()
    window.show()
    window.findChild(QStackedWidget).setCurrentIndex(1)
    for field in form.all_entries:
        field.setEnabled(True)

    def after_tab(field, key):
        field.setFocus()
        QTest.keyClick(field, key)
        return window.focusWidget()

    form.entry_edad.insert(0, "30")
    assert after_tab(form.combo_unidad, Qt.Key_Tab) is form.check_urgencia
    form.entry_edad.delete(0, "end")
    form.entry_edad.insert(0, "6")
    assert after_tab(form.combo_unidad, Qt.Key_Tab) is form.entry_cedula
    assert after_tab(form.entry_cedula, Qt.Key_Backtab) is form.combo_unidad
    _type_birth_date(form, _years_ago(40).strftime("%d/%m/%Y"))  # Locks age and unit.
    assert after_tab(form.entry_nacimiento, Qt.Key_Tab) is form.check_urgencia


@pytest.mark.parametrize(
    "age,pregnant,sheet,kind",
    [
        ("30", False, "GENERAL", "URGENCIA"),
        ("30", True, "GINECOLOGIA", "EMERGENCIA"),
        ("6", False, "PEDIATRIA", "EMERGENCIA"),
    ],
)
def test_the_form_sends_the_type_its_sheet_admits(form, monkeypatch, age, pregnant, sheet, kind):  # noqa: F811
    errors = _fill_required(form, monkeypatch)
    form.check_urgencia.click()
    form.entry_edad.insert(0, age)
    form.var_embarazada.set(pregnant)
    result = form._validar_campos_o_alertar()
    assert result, errors
    assert (result[1], result[0]["TipoAtencion"]) == (sheet, kind)


# Urgencies when saving --------------------------------------------------------


@pytest.mark.parametrize("sheet", ["GENERAL", "PEDIATRIA", "GINECOLOGIA"])
def test_only_the_general_sheet_admits_urgencies(sheet):
    expected = "URGENCIA" if sheet == "GENERAL" else "EMERGENCIA"
    assert service_area.attention_type_for_sheet(" urgencia ", sheet) == expected
    assert service_area.attention_type_for_sheet("CONSULTA", sheet) == "CONSULTA"
    assert service_area.attention_type_for_sheet(None, sheet) == "EMERGENCIA"


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(v15, "BACKUPS_DIR", str(tmp_path / "backups"))
    context = SimpleNamespace(audit_actor="TEST", role="auxiliar", session_id="test")
    return v15.DatabaseManager(str(tmp_path / "clinical.db"), session_context=context)


PATIENT = {
    "Nombre": "PACIENTE SINTETICA",
    "NSS": "190065476",
    "Sexo": "Femenino",
    "Edad_num": 30,
    "Unidad": "Años",
    "Cédula": "00100000001",
    "Teléfono": "8095550101",
    "Aseguradora (ARS)": "HUMANO",
    "Fecha": "04/10/2026",
    "Hora": "10:27 PM",
    "TipoAtencion": "URGENCIA",
}


def _save(database, sheet, **changes):
    config = confirmed_turn_config(
        state(turn_started_at="2026-10-04T08:00:00", turn_code="8AM_8AM")
    )
    return database.guardar_atencion({**PATIENT, **changes}, sheet, turno_cfg=config)


def _stored(database, attention):
    row = database.obtener_atencion_por_id(attention)
    return row["hoja"], row["tipo_atencion"]


def _make_old_urgency(database, attention):
    with sqlite3.connect(database.db_name) as con:
        con.execute("UPDATE atenciones SET tipo_atencion='URGENCIA' WHERE id=?", (attention,))


@pytest.mark.parametrize(
    "sheet,kind,stored",
    [
        ("GENERAL", "URGENCIA", "URGENCIA"),
        ("GINECOLOGIA", "URGENCIA", "EMERGENCIA"),
        ("PEDIATRIA", "URGENCIA", "EMERGENCIA"),
        ("GINECOLOGIA", "CONSULTA", "CONSULTA"),
    ],
)
def test_a_new_attention_is_stored_with_the_rule(database, sheet, kind, stored):
    attention = _save(database, sheet, TipoAtencion=kind)
    assert _stored(database, attention) == (sheet, stored)


def test_a_correction_cannot_create_an_urgency_on_another_sheet(database):
    attention = _save(database, "GENERAL")
    database.actualizar_atencion_especifica(attention, {**PATIENT, "Hoja": "GINECOLOGIA"})
    assert _stored(database, attention) == ("GINECOLOGIA", "EMERGENCIA")
    database.actualizar_atencion_especifica(attention, {**PATIENT, "Hoja": "GINECOLOGIA"})
    assert _stored(database, attention) == ("GINECOLOGIA", "EMERGENCIA")
    database.actualizar_atencion_especifica(attention, {**PATIENT, "Hoja": "GENERAL"})
    assert _stored(database, attention) == ("GENERAL", "URGENCIA")


def test_an_old_urgency_stays_until_its_sheet_or_type_changes(database):
    attention = _save(database, "GINECOLOGIA")
    _make_old_urgency(database, attention)
    old = {**PATIENT, "Hoja": "GINECOLOGIA"}
    database.actualizar_atencion_especifica(attention, {**old, "Teléfono": "8095550102"})
    assert _stored(database, attention) == ("GINECOLOGIA", "URGENCIA")
    database.actualizar_atencion_especifica(attention, {**old, "TipoAtencion": "EMERGENCIA"})
    assert _stored(database, attention) == ("GINECOLOGIA", "EMERGENCIA")
    database.actualizar_atencion_especifica(attention, old, restaurar=True)  # Ctrl+Z
    assert _stored(database, attention) == ("GINECOLOGIA", "URGENCIA")


# Correction dialog ------------------------------------------------------------


@pytest.fixture
def editor(form, monkeypatch):  # noqa: F811
    windows = []

    def open_editor(**record):
        row = {
            "nombre": "PACIENTE SINTETICA", "sexo": "Femenino", "fecha": "04/10/2026",
            "hora": "10:27 PM", "hoja": "GENERAL", "edad_num": 30, "unidad": "Años",
            "tipo_atencion": "EMERGENCIA", "ars": "HUMANO", "nss": "190065476",
            "cedula": "00100000001", "telefono": "8095550101", "direccion": "",
            "nacionalidad": "", **record,
        }
        database = SimpleNamespace(
            obtener_atencion_por_id=lambda _id: row,
            atencion_es_de_general=lambda _id: False,
            obtener_revision_nss_atencion=lambda _id: None,
            actualizar_atencion_especifica=Mock(),
        )
        monkeypatch.setattr(form, "db", database)
        for name in (
            "_invalidar_cache_ars", "_reconstruir_excel_si_necesario", "_invalidar_caches_datos",
            "_refrescar_resumen_en_vivo", "_mostrar_notificacion", "_push_undo_action",
            "_autocompletar_editor_atencion",
        ):
            monkeypatch.setattr(form, name, Mock())
        monkeypatch.setattr(v15.simpledialog, "askstring", lambda *a, **k: "Corrección de prueba")
        monkeypatch.setattr(v15, "is_valid_cedula_key", lambda _value: True)
        for name in ("showinfo", "showerror", "showwarning"):
            monkeypatch.setattr(v15.messagebox, name, Mock())
        form._abrir_editor_atencion(7)
        window = next(
            w for w in QApplication.topLevelWidgets()
            if isinstance(w, compat.Toplevel) and w.windowTitle() == "Editar atención #7"
        )
        windows.append(window)
        QTest.qWait(30)  # The lists choose their value on the next cycle.
        combos = window.findChildren(compat.Combobox)
        kind = next(c for c in combos if c.findText("CONSULTA") >= 0)
        sheet = next(c for c in combos if c.findText("GINECOLOGIA") >= 0)
        return window, sheet, kind, database

    yield open_editor
    for window in windows:
        window.destroy()


def _options(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def test_the_dialog_offers_urgency_only_on_the_general_sheet(editor):
    _window, sheet, kind, _database = editor(tipo_atencion="URGENCIA")
    assert "URGENCIA" in _options(kind) and kind.get() == "URGENCIA"
    for other in ("GINECOLOGIA", "PEDIATRIA"):
        sheet.set(other)
        assert _options(kind) == ["EMERGENCIA", "CONSULTA"]
        assert kind.get() == "EMERGENCIA"
    sheet.set("GENERAL")
    assert kind.get() == "URGENCIA"


def test_the_dialog_keeps_the_type_chosen_by_hand(editor):
    _window, sheet, kind, _database = editor(tipo_atencion="URGENCIA")
    kind.set("CONSULTA")
    sheet.set("GINECOLOGIA")
    assert kind.get() == "CONSULTA"
    sheet.set("GENERAL")
    assert kind.get() == "CONSULTA"


def test_the_dialog_shows_an_old_urgency_as_it_was_saved(editor):
    _window, sheet, kind, _database = editor(hoja="GINECOLOGIA", tipo_atencion="URGENCIA")
    assert (sheet.get(), kind.get()) == ("GINECOLOGIA", "URGENCIA")
    sheet.set("PEDIATRIA")
    assert _options(kind) == ["EMERGENCIA", "CONSULTA"]


def test_the_dialog_shows_hyphens_and_saves_digits(editor):
    window, _sheet, _kind, database = editor()
    texts = [w.text() for w in window.findChildren(compat.Entry)]
    assert "001-0000000-1" in texts and "809-555-0101" in texts
    next(b for b in window.findChildren(compat.Button) if "Guardar" in b.text()).click()
    saved = database.actualizar_atencion_especifica.call_args.args[1]
    assert (saved["Cédula"], saved["Teléfono"]) == ("00100000001", "8095550101")


def test_the_patient_dialog_also_writes_the_hyphens(form, monkeypatch):  # noqa: F811
    monkeypatch.setattr(form, "_exigir_permiso", lambda *a, **k: True)
    form._abrir_edicion_paciente()
    window = next(
        w for w in QApplication.topLevelWidgets()
        if isinstance(w, compat.Toplevel) and w.windowTitle() == "Editar paciente"
    )
    try:
        hints = [w.placeholderText() for w in window.findChildren(compat.Entry)]
        assert hints.count("000-0000000-0") == hints.count("000-000-0000") == 1
    finally:
        window.destroy()
