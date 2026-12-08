"""History: resend to Ginecología only for gynecology attentions.
Attention editor: a newly typed cédula/NSS fills the patient's data, and the
fields are wide enough to show the whole name.
"""

from __future__ import annotations

import inspect
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.test_patient_sex import v15 as v15  # noqa: F401  (fixture)

CEDULA = "40213951680"
NSS = "080985261"


class _Tree:
    def __init__(self, values=None):
        self._values = values

    def selection(self):
        return ("1",) if self._values is not None else ()

    def item(self, _iid, _option=None):
        return self._values


class _Field:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def delete(self, *_args):
        self.value = ""

    def insert(self, _index, value):
        self.value = str(value)

    def set(self, value):
        self.value = value


def _fields(**values):
    labels = (
        "Nombre", "Sexo", "Teléfono", "Dirección", "Nacionalidad",
        "Aseguradora (ARS)", "NSS", "Cédula",
    )
    return {label: _Field(values.get(label, "")) for label in labels}


def _editor(v15, *, local=None, runtime=None):
    db = SimpleNamespace(
        buscar_paciente=Mock(return_value=local),
        buscar_por_nss=Mock(return_value=local),
        _runtime=runtime,
    )
    owner = SimpleNamespace(db=db, root=None)
    owner._patient_mapping = v15.App._patient_mapping
    for name in ("_autocompletar_editor_atencion", "_aplicar_paciente_editor"):
        setattr(owner, name, MethodType(getattr(v15.App, name), owner))
    return owner


PATIENT = {
    "nombre": "Yogeily Saturria De Los Santos",
    "cedula": CEDULA,
    "nss": NSS,
    "telefono": "8095550101",
    "direccion": "",
    "nacionalidad": "DOMINICANA",
    "ars": "SENASA",
    "sexo": "Femenino",
}


# Resend to Ginecología -------------------------------------------------------


@pytest.mark.parametrize(
    ("rows", "values", "expected"),
    [
        ({"1": {"hoja": "GINECOLOGIA"}}, None, True),
        ({"1": {"hoja": "PEDIATRIA"}}, None, False),
        (None, ("84", "07/12/2026", "03:09 PM", "X", "GINECOLOGIA"), True),
        (None, ("84", "07/12/2026", "03:09 PM", "X", "GENERAL"), False),
    ],
)
def test_only_gynecology_attentions_offer_the_resend(v15, rows, values, expected):
    tree = _Tree(values if values is not None else ())
    assert v15.App._atencion_es_ginecologia(tree, rows) is expected


def test_nothing_selected_hides_the_resend(v15):
    assert v15.App._atencion_es_ginecologia(_Tree(None), {}) is False


def test_resending_another_specialty_explains_and_sends_nothing(v15):
    owner = SimpleNamespace(
        _exigir_permiso=Mock(return_value=True),
        _mostrar_dialogo_modal_unico=Mock(),
        _atencion_es_ginecologia=v15.App._atencion_es_ginecologia,
        _ejecutar_en_segundo_plano=Mock(),
        db=Mock(),
    )
    v15.App.reenviar_ginecologia_seleccionada(
        owner, _Tree(()), {"1": {"id": 84, "hoja": "PEDIATRIA"}}
    )
    assert "Solo las atenciones de Ginecología" in (
        owner._mostrar_dialogo_modal_unico.call_args.args[1]
    )
    owner._ejecutar_en_segundo_plano.assert_not_called()


def test_history_hides_the_resend_until_a_gynecology_row_is_selected(v15):
    source = inspect.getsource(v15.App)
    start = source.index("def _ajustar_reenvio_gineco")
    body = source[start : source.index("def _mostrar_menu_historial", start)]
    assert "control.setVisible(visible)" in body
    assert '"<<TreeviewSelect>>", _ajustar_reenvio_gineco' in body


# Attention editor autocomplete ---------------------------------------------------


def test_new_cedula_fills_the_patient_data(v15):
    owner = _editor(v15, local=PATIENT)
    fields = _fields(**{"Cédula": CEDULA, "Dirección": "EL DEAN"})

    assert owner._autocompletar_editor_atencion(fields, "CEDULA", "", {}) == PATIENT

    assert fields["Nombre"].value == "YOGEILY SATURRIA DE LOS SANTOS"
    assert fields["NSS"].value == NSS
    assert fields["Teléfono"].value == "8095550101"
    assert fields["Aseguradora (ARS)"].value
    assert fields["Sexo"].value == "Femenino"
    # A value the record does not know is kept, never erased.
    assert fields["Dirección"].value == "EL DEAN"


def test_new_nss_fills_the_cedula(v15):
    owner = _editor(v15, local=PATIENT)
    fields = _fields(NSS=NSS)
    owner._autocompletar_editor_atencion(fields, "NSS", "", {})
    assert fields["Cédula"].value == CEDULA
    owner.db.buscar_por_nss.assert_called_once_with(NSS)


def test_unchanged_or_incomplete_document_does_not_search(v15):
    owner = _editor(v15, local=PATIENT)
    assert owner._autocompletar_editor_atencion(
        _fields(**{"Cédula": CEDULA}), "CEDULA", "402-1395168-0", {}
    ) is None
    assert owner._autocompletar_editor_atencion(
        _fields(**{"Cédula": "4021"}), "CEDULA", "", {}
    ) is None
    owner.db.buscar_paciente.assert_not_called()


def test_same_document_is_searched_once(v15):
    owner = _editor(v15, local=PATIENT)
    state = {}
    fields = _fields(**{"Cédula": CEDULA})
    owner._autocompletar_editor_atencion(fields, "CEDULA", "", state)
    owner._autocompletar_editor_atencion(fields, "CEDULA", "", state)
    assert owner.db.buscar_paciente.call_count == 1


@pytest.mark.parametrize(("answer", "expected"), [(True, "YOGEILY SATURRIA DE LOS SANTOS"), (False, "ANA RITA")])
def test_another_persons_document_asks_before_replacing(v15, monkeypatch, answer, expected):
    ask = Mock(return_value=answer)
    monkeypatch.setattr(v15.messagebox, "askyesno", ask)
    owner = _editor(v15, local=PATIENT)
    fields = _fields(**{"Cédula": CEDULA, "Nombre": "ANA RITA"})

    owner._autocompletar_editor_atencion(fields, "CEDULA", "", {})

    assert "YOGEILY SATURRIA DE LOS SANTOS" in ask.call_args.args[1]
    assert fields["Nombre"].value == expected


def test_same_person_is_filled_without_asking(v15, monkeypatch):
    ask = Mock()
    monkeypatch.setattr(v15.messagebox, "askyesno", ask)
    owner = _editor(v15, local=PATIENT)
    fields = _fields(**{"Cédula": CEDULA, "Nombre": "yogeily  saturria de los santos"})
    owner._autocompletar_editor_atencion(fields, "CEDULA", "", {})
    ask.assert_not_called()
    assert fields["NSS"].value == NSS


def test_local_miss_asks_the_server_when_connected(v15, monkeypatch):
    class _Immediate:
        def __init__(self, target, **_kwargs):
            self._target = target

        def start(self):
            self._target()

    monkeypatch.setattr(v15.threading, "Thread", _Immediate)
    runtime = SimpleNamespace(offline=False, verify_patient_with_cloud=Mock(return_value=PATIENT))
    owner = _editor(v15, local=None, runtime=runtime)
    parent = SimpleNamespace(after=lambda _ms, callback: callback())
    fields = _fields(**{"Cédula": CEDULA})

    owner._autocompletar_editor_atencion(fields, "CEDULA", "", {}, parent=parent)

    runtime.verify_patient_with_cloud.assert_called_once()
    assert fields["Nombre"].value == "YOGEILY SATURRIA DE LOS SANTOS"


def test_local_miss_offline_changes_nothing(v15):
    runtime = SimpleNamespace(offline=True, verify_patient_with_cloud=Mock())
    owner = _editor(v15, local=None, runtime=runtime)
    fields = _fields(**{"Cédula": CEDULA})
    assert owner._autocompletar_editor_atencion(fields, "CEDULA", "", {}) is None
    runtime.verify_patient_with_cloud.assert_not_called()
    assert fields["Nombre"].value == ""


# Whole names -----------------------------------------------------------------


def test_editor_fields_take_the_spare_width(v15):
    source = inspect.getsource(v15.App._abrir_editor_atencion)
    assert "form.columnconfigure(0, weight=1)" in source
    assert "form.columnconfigure(2, weight=1)" in source


def test_table_cells_show_their_full_text_on_hover():
    from PySide6.QtWidgets import QApplication

    from ADMISION_PYSIDE6_V15 import qt_compat

    app = QApplication.instance() or QApplication([])
    assert app is not None
    tree = qt_compat.Treeview(None, columns=("id", "nombre"))
    tree.insert("", "end", values=(1, "ERNESTO BENJAMIN CONTRERAS DE LA ROSA"))
    assert tree.item(0, 1).toolTip() == "ERNESTO BENJAMIN CONTRERAS DE LA ROSA"
    assert tree.item(0, 0).toolTip() == "1"
