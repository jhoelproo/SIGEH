"""Emergency form: sex is never preselected (UX phase 1).

A preselected "Femenino" was silently recorded for male patients whenever
staff skipped the field. Synthetic widgets only; no database.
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


def test_new_form_has_no_sex_selected(admission):
    assert admission.var_sexo.get() == ""
    assert sex_buttons(admission) == (False, False)
    # "Embarazada" only applies once Femenino is chosen.
    assert not admission.check_embarazada.winfo_ismapped()


def test_clearing_the_form_does_not_preselect_a_sex(admission, monkeypatch):
    admission.lbl_sexo_m.setChecked(True)
    assert admission.var_sexo.get() == "Masculino"
    monkeypatch.setattr(admission, "_preguntar_limpiar", lambda *a, **k: True, raising=False)
    admission.limpiar_campos()
    assert admission.var_sexo.get() == ""
    assert sex_buttons(admission) == (False, False)


def test_form_without_sex_is_not_accepted(admission, monkeypatch):
    errors = []
    monkeypatch.setattr(admission, "_highlight_error", lambda widget, message: errors.append(message))
    admission.entry_nombre.insert(0, "PACIENTE SINTETICO")
    assert admission._validar_campos_o_alertar() is None
    assert errors == ["Seleccione explícitamente el sexo del paciente."]
