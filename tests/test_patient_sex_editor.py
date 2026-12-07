"""«Editar paciente» can correct the sex stored on the patient record."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from admission_v15_adapter import _HybridDatabaseProxy
from tests.test_patient_edit_dialog_identity import editor_callback
from tests.test_patient_sex import CEDULA, _config, _database, _patient
from tests.test_patient_sex import v15 as v15  # noqa: F401  (fixture)


def _master_fields(database, **changes):
    current = database.buscar_paciente_para_edicion(CEDULA)
    return {
        "Nombre": current["nombre"],
        "Cédula": current["cedula"] or "",
        "Teléfono": current["telefono"] or "",
        "NSS": current["nss"] or "",
        "Dirección": current["direccion"] or "",
        "Nacionalidad": current["nacionalidad"] or "",
        "Aseguradora (ARS)": current["ars"] or "",
        **changes,
    }


def _stored(path, sql):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(sql).fetchone()[0]


def test_editor_shows_the_sex_of_the_record_not_of_the_last_visit(v15, tmp_path):
    path = tmp_path / "clinical.db"
    database = _database(v15, path)
    database.guardar_atencion(_patient(Sexo="Femenino"), "GENERAL", turno_cfg=_config())
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("UPDATE pacientes SET sexo='Masculino'")
        connection.commit()
    assert database.buscar_paciente_para_edicion(CEDULA)["sexo"] == "Masculino"


def test_editor_falls_back_to_the_last_visit_when_the_record_has_no_sex(v15, tmp_path):
    path = tmp_path / "clinical.db"
    database = _database(v15, path)
    database.guardar_atencion(_patient(Sexo="Masculino"), "GENERAL", turno_cfg=_config())
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("UPDATE pacientes SET sexo=NULL")
        connection.commit()
    assert database.buscar_paciente_para_edicion(CEDULA)["sexo"] == "Masculino"


def test_local_edit_changes_the_record_sex_and_keeps_the_visits(v15, tmp_path):
    path = tmp_path / "clinical.db"
    database = _database(v15, path)
    database.guardar_atencion(_patient(Sexo="Femenino"), "GENERAL", turno_cfg=_config())
    database.actualizar_datos_paciente_por_identidad(
        CEDULA, _master_fields(database, Sexo="Masculino")
    )
    assert _stored(path, "SELECT sexo FROM pacientes") == "Masculino"
    assert _stored(path, "SELECT sexo FROM atenciones") == "Femenino"

    # Leaving it empty keeps the known sex.
    database.actualizar_datos_paciente_por_identidad(
        CEDULA, _master_fields(database, Sexo="")
    )
    assert _stored(path, "SELECT sexo FROM pacientes") == "Masculino"


def test_dialog_loads_the_sex_into_its_selector():
    selector = Mock()
    fill = editor_callback(
        "_llenar_formulario_paciente",
        original_identidad={},
        campos={"Sexo": selector},
        estado_var=Mock(),
        btn_eliminar=Mock(),
        self=SimpleNamespace(set_status=Mock()),
    )
    fill({"id": 10, "paciente_id": 1, "sexo": "Masculino"}, "P:1")
    selector.set.assert_called_with("Masculino")

    selector.reset_mock()
    fill({"id": 10, "paciente_id": 1, "sexo": ""}, "P:1")
    selector.current.assert_called_with(-1)


def test_dialog_saves_a_sex_only_change(v15, tmp_path):
    path = tmp_path / "clinical.db"
    database = _database(v15, path)
    database.guardar_atencion(_patient(Sexo="Femenino"), "GENERAL", turno_cfg=_config())
    patient_id = database.buscar_paciente_para_edicion(CEDULA)["paciente_id"]
    fields = {
        key: Mock(get=Mock(return_value=value))
        for key, value in _master_fields(database, Sexo="Masculino").items()
    }
    messages = Mock()
    editor_callback(
        "guardar_edicion",
        original_identidad={"valor": f"P:{patient_id}", "paciente_id": patient_id},
        campos=fields,
        self=Mock(db=database),
        estado_var=Mock(),
        messagebox=messages,
    )()
    messages.showerror.assert_not_called()
    assert messages.showinfo.call_args.args[0] == "Guardado"
    assert _stored(path, "SELECT sexo FROM pacientes") == "Masculino"


def test_dialog_with_unchanged_sex_reports_no_changes(v15, tmp_path):
    path = tmp_path / "clinical.db"
    database = _database(v15, path)
    database.guardar_atencion(_patient(Sexo="Femenino"), "GENERAL", turno_cfg=_config())
    patient_id = database.buscar_paciente_para_edicion(CEDULA)["paciente_id"]
    fields = {
        key: Mock(get=Mock(return_value=value))
        for key, value in _master_fields(database, Sexo="Femenino").items()
    }
    messages = Mock()
    editor_callback(
        "guardar_edicion",
        original_identidad={"valor": f"P:{patient_id}", "paciente_id": patient_id},
        campos=fields,
        self=Mock(db=database),
        estado_var=Mock(),
        messagebox=messages,
    )()
    assert "No se detectaron cambios" in messages.showinfo.call_args.args[1]


@pytest.mark.parametrize(("chosen", "sent"), [("Masculino", "Masculino"), ("", "")])
def test_online_edit_sends_the_sex_to_the_central_directory(chosen, sent):
    patient_id = str(uuid.uuid4())

    class _LocalDatabase:
        def actualizar_datos_paciente_por_identidad(self, *_args, **_kwargs):
            raise AssertionError("online edits go to the central directory")

        def buscar_paciente_para_edicion(self, _identity):
            return {"global_patient_id": patient_id, "server_revision": 3}

    calls = []
    runtime = SimpleNamespace(
        update_patient_directory=lambda *args, **kwargs: (
            calls.append((args, kwargs)) or {"corrected_attentions": 0}
        ),
        verify_patient_with_cloud=lambda **_query: None,
    )
    proxy = _HybridDatabaseProxy(_LocalDatabase(), runtime)
    proxy.actualizar_datos_paciente_por_identidad(
        "P:1", {"Nombre": "PACIENTE", "Sexo": chosen}
    )
    assert calls[0][0][1]["sex"] == sent
