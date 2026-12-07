"""Emergency form: a new patient starts as Femenino.

UX phase 1 removed this preselection. The hospital asked to restore it
because the vast majority of its patients are women. A record without sex
is still rejected, and the patient editor does not invent one. Synthetic
widgets only; no database.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from ADMISION_PYSIDE6_V15 import qt_compat as compat
from tests.test_admission_initial_layout_20260822 import _build_admission_widget


@pytest.fixture
def qapp(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_resetting_the_variable_unchecks_an_exclusive_radio(qapp):
    parent = QWidget()
    sex = compat.StringVar("Femenino")
    male = compat.Radiobutton(parent, text="Masculino", variable=sex, value="Masculino")
    female = compat.Radiobutton(parent, text="Femenino", variable=sex, value="Femenino")
    assert female.isChecked() and not male.isChecked()
    sex.set("")
    assert not female.isChecked() and not male.isChecked()
    sex.set("Masculino")
    assert male.isChecked() and not female.isChecked()
    assert female.autoExclusive()


@pytest.fixture
def admission(tmp_path, monkeypatch):
    _app, shell, _stack, _billing, widget = _build_admission_widget(tmp_path, monkeypatch)
    try:
        yield widget.admission
    finally:
        shell.close()


def sex_buttons(form):
    return form.lbl_sexo_m.isChecked(), form.lbl_sexo_f.isChecked()


def test_new_patient_form_preselects_femenino(admission):
    assert admission.var_sexo.get() == "Femenino"
    assert sex_buttons(admission) == (False, True)
    admission.lbl_sexo_m.setChecked(True)
    assert admission.var_sexo.get() == "Masculino"
    assert sex_buttons(admission) == (True, False)


def test_clearing_the_form_returns_to_femenino_for_the_next_patient(
    admission, monkeypatch
):
    admission.lbl_sexo_m.setChecked(True)
    assert admission.var_sexo.get() == "Masculino"
    monkeypatch.setattr(admission, "_preguntar_limpiar", lambda *a, **k: True, raising=False)
    admission.limpiar_campos()
    assert admission.var_sexo.get() == "Femenino"
    assert sex_buttons(admission) == (False, True)


def test_form_without_sex_is_not_accepted(admission, monkeypatch):
    errors = []
    monkeypatch.setattr(admission, "_highlight_error", lambda widget, message: errors.append(message))
    admission.entry_nombre.insert(0, "PACIENTE SINTETICO")
    admission.var_sexo.set("")
    assert admission._validar_campos_o_alertar() is None
    assert errors == ["Seleccione explícitamente el sexo del paciente."]


@pytest.mark.parametrize(
    "relative_path",
    ["ADMISION_PYSIDE6_V15/facturacion_tabs_pyside6.py", "admission_source/facturacion_tabs.py"],
)
def test_both_admission_versions_default_new_patients_to_femenino(relative_path):
    # Read from source: the legacy module needs ttkbootstrap to import.
    import ast
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / relative_path
    tree = ast.parse(source.read_text(encoding="utf-8"))
    values = {
        node.targets[0].id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
    }
    assert values.get("DEFAULT_NEW_PATIENT_SEX") == "Femenino"
    text = source.read_text(encoding="utf-8")
    assert 'self.var_sexo = tk.StringVar(value=DEFAULT_NEW_PATIENT_SEX)' in text
    assert 'self.var_sexo.set(DEFAULT_NEW_PATIENT_SEX)' in text
