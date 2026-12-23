"""Low-severity audit findings in reports and «Editar paciente».

R2  an attention without a recorded time belongs to the operational day its
    date names, not to the previous one;
R3  reports keep counting attentions and also show distinct people;
R4  typed names and ARS cannot run as Excel formulas;
P2  saving a patient checks the version seen when the record was opened.
"""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from openpyxl import load_workbook

from admission_statistical_reports import build_admission_report_dataset
from admission_v15_adapter import _HybridDatabaseProxy
from tests.test_admission_statistical_reports_v106 import _filters, _row
from tests.test_patient_edit_dialog_identity import editor_callback
from tests.test_patient_sex import CEDULA, _config, _database, _patient
from tests.test_patient_sex import v15 as v15  # noqa: F401  (fixture)
from tests.test_patient_sex_editor import _master_fields


def _summary_values(path):
    workbook = load_workbook(path, data_only=True)
    try:
        sheet = workbook["RESUMEN ESTADÍSTICO"]
        listing = workbook["LISTADO DE PACIENTES"]
        values = {row[0]: row[1] for row in sheet.iter_rows(values_only=True) if row}
        names = [row[1] for row in listing.iter_rows(min_row=6, values_only=True)]
        return values, names, listing["A4"].value, sheet["B2"].value
    finally:
        workbook.close()


# R2 ---------------------------------------------------------------------------


def test_attention_without_time_stays_in_the_day_its_date_names():
    row = _row(1, occurred_at="2026-08-27T00:00:00-04:00")
    del row["created_at_effective_utc"]
    row["service_time"] = ""

    dataset = build_admission_report_dataset([row], _filters())

    assert [record["service_time"] for record in dataset.records] == ["08:00:00"]


def test_recorded_time_is_still_used():
    row = _row(1, occurred_at="2026-08-28T07:30:00-04:00")
    del row["created_at_effective_utc"]

    dataset = build_admission_report_dataset([row], _filters())

    assert dataset.records[0]["service_time"] == "07:30:00"


# R3 ---------------------------------------------------------------------------


def _visits():
    same_person = str(uuid.uuid4())
    rows = [_row(index) for index in range(1, 6)]
    rows[0]["global_patient_id"] = rows[1]["global_patient_id"] = same_person
    rows[2]["cedula"] = rows[3]["cedula"] = "001-0000001-1"
    rows[3]["cedula"] = "00100000011"
    return rows  # five visits, three people (the last one has no documents)


def test_summary_counts_visits_and_people():
    dataset = build_admission_report_dataset(_visits(), _filters())
    assert dataset.summary["total_patients"] == 5
    assert dataset.summary["distinct_patients"] == 3
    rows = {row[1]: row[2] for row in dataset.preview_rows}
    assert rows["Total pacientes"] == 5
    assert rows["Personas distintas"] == 3


def test_placeholder_documents_do_not_merge_people():
    rows = [_row(1), _row(2)]
    rows[0]["nss"] = rows[1]["nss"] = "0000"
    dataset = build_admission_report_dataset(rows, _filters())
    assert dataset.summary["distinct_patients"] == 2


def test_excel_summary_shows_people_without_moving_the_totals(v15, tmp_path):
    dataset = build_admission_report_dataset(_visits(), _filters())
    destination = tmp_path / "personas.xlsx"
    v15.crear_excel_reporte_estadistico(dataset.summary, destino=str(destination))

    values, _names, _turn, total = _summary_values(destination)
    assert total == 5
    assert values["Total de pacientes"] == 5
    assert values["Personas distintas"] == 3


# R4 ---------------------------------------------------------------------------


def test_report_excel_does_not_turn_typed_text_into_formulas(v15, tmp_path):
    rows = [_row(1), _row(2)]
    rows[0]["patient_name"] = '=HYPERLINK("http://example.invalid","X")'
    rows[1]["patient_name"] = "-ANA"
    dataset = build_admission_report_dataset(
        rows, _filters(turn_label="@turno de prueba")
    )
    destination = tmp_path / "formulas.xlsx"
    v15.crear_excel_reporte_estadistico(dataset.summary, destino=str(destination))

    values, names, turn_header, _total = _summary_values(destination)
    assert names == ['\'=HYPERLINK("HTTP://EXAMPLE.INVALID","X")', "'-ANA"]
    assert turn_header == "'@turno de prueba"
    assert values["Turno seleccionado"] == "'@turno de prueba"


def test_formula_guard_keeps_ordinary_values(v15):
    assert v15._texto_excel_seguro("MARIA PEREZ") == "MARIA PEREZ"
    assert v15._texto_excel_seguro(-3) == -3
    assert v15._texto_excel_seguro(None) is None


# P2 ---------------------------------------------------------------------------


def test_online_save_checks_the_version_seen_when_opened():
    patient_id = str(uuid.uuid4())

    class _LocalDatabase:
        def actualizar_datos_paciente_por_identidad(self, *_args, **_kwargs):
            raise AssertionError("online edits go to the central directory")

        def buscar_paciente_para_edicion(self, _identity):
            # The cache already holds another station's newer edit.
            return {"global_patient_id": patient_id, "server_revision": 5}

    calls = []
    runtime = SimpleNamespace(
        update_patient_directory=lambda *args, **kwargs: (
            calls.append(kwargs) or {"corrected_attentions": 0}
        ),
        verify_patient_with_cloud=lambda **_query: None,
    )
    proxy = _HybridDatabaseProxy(_LocalDatabase(), runtime)
    proxy.actualizar_datos_paciente_por_identidad(
        "P:1", {"Nombre": "PACIENTE"}, revision_vista=3
    )
    proxy.actualizar_datos_paciente_por_identidad("P:1", {"Nombre": "PACIENTE"})
    assert [call["expected_revision"] for call in calls] == [3, 5]


def test_dialog_remembers_the_version_it_opened():
    state = {}
    editor_callback(
        "_llenar_formulario_paciente",
        original_identidad=state,
        campos={},
        estado_var=Mock(),
        btn_eliminar=Mock(),
        self=SimpleNamespace(set_status=Mock()),
    )({"id": 10, "paciente_id": 1, "server_revision": 4}, "P:1")
    assert state["server_revision"] == 4


class _CentralStation:
    """The local V15 database seen through SIGEH's central editing."""

    uses_central_history = True

    def __init__(self, database, path):
        self._database, self._path, self.versions = database, path, []

    def __getattr__(self, name):
        return getattr(self._database, name)

    def actualizar_datos_paciente_por_identidad(
        self, identity, changes, actualizar_ficha=True, **version
    ):
        self.versions.append(version.get("revision_vista"))
        result = self._database.actualizar_datos_paciente_por_identidad(
            identity, changes, actualizar_ficha=actualizar_ficha
        )
        with closing(sqlite3.connect(self._path)) as connection:
            connection.execute("UPDATE pacientes SET server_revision=server_revision+1")
            connection.commit()
        return result


def test_dialog_sends_the_opened_version_and_keeps_up_with_its_own_saves(v15, tmp_path):
    path = tmp_path / "clinical.db"
    database = _database(v15, path)
    database.guardar_atencion(_patient(Sexo="Femenino"), "GENERAL", turno_cfg=_config())
    patient_id = database.buscar_paciente_para_edicion(CEDULA)["paciente_id"]
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("UPDATE pacientes SET server_revision=2")
        connection.commit()
    station = _CentralStation(database, path)
    state = {"valor": f"P:{patient_id}", "paciente_id": patient_id, "server_revision": 2}
    messages = Mock()

    for sex in ("Masculino", "Femenino"):
        fields = {
            key: Mock(get=Mock(return_value=value))
            for key, value in _master_fields(database, Sexo=sex).items()
        }
        editor_callback(
            "guardar_edicion",
            original_identidad=state,
            campos=fields,
            self=Mock(db=station),
            estado_var=Mock(),
            messagebox=messages,
        )()

    messages.showerror.assert_not_called()
    assert station.versions == [2, 3]
    assert state["server_revision"] == 4


@pytest.mark.parametrize(
    ("problem", "title"),
    [
        (PermissionError("La edición requiere una sesión válida."), "Guardar"),
        (PermissionError(13, "archivo en uso"), "Excel abierto"),
    ],
)
def test_dialog_does_not_blame_excel_for_a_refused_edit(v15, tmp_path, problem, title):
    database = _database(v15, tmp_path / "clinical.db")
    database.guardar_atencion(_patient(Sexo="Femenino"), "GENERAL", turno_cfg=_config())
    patient_id = database.buscar_paciente_para_edicion(CEDULA)["paciente_id"]
    station = Mock(wraps=database, uses_central_history=False)
    station.actualizar_datos_paciente_por_identidad.side_effect = problem
    messages = Mock()

    editor_callback(
        "guardar_edicion",
        original_identidad={"valor": f"P:{patient_id}", "paciente_id": patient_id},
        campos={
            key: Mock(get=Mock(return_value=value))
            for key, value in _master_fields(database, Sexo="Masculino").items()
        },
        self=Mock(db=station),
        estado_var=Mock(),
        messagebox=messages,
    )()

    shown, text = messages.showwarning.call_args.args
    assert shown == title
    assert (text == str(problem)) is (title == "Guardar")
