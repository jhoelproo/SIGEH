"""The patient's sex is stored on the patient record, not only per attention."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from admission_demographics import normalize_patient_sex
from admission_sheet_state import confirmed_turn_config
from admission_source.emergency_core import db_migrations
from admission_source.emergency_core.backup import BackupManager
from admission_v15_adapter import load_v15_application_module
from tests.test_admission_sheet_state import state

CEDULA = "00100000001"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Masculino", "Masculino"),
        ("femenino", "Femenino"),
        (" M ", "Masculino"),
        ("f", "Femenino"),
        ("MASCULINO", "Masculino"),
        ("", ""),
        (None, ""),
        ("Otro", ""),
    ],
)
def test_sex_is_normalized_to_the_two_form_values(raw, expected):
    assert normalize_patient_sex(raw) == expected


def _columns(database: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(database)) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_new_local_database_has_the_patient_sex_column(tmp_path):
    database = tmp_path / "admission.db"
    db_migrations.migrate_database(database, BackupManager(database, tmp_path / "backups"))
    assert "sexo" in _columns(database, "pacientes")


@pytest.fixture
def v15(tmp_path, monkeypatch):
    module = load_v15_application_module()
    monkeypatch.setattr(module, "BACKUPS_DIR", str(tmp_path / "backups"))
    return module


def _database(v15, path: Path):
    context = SimpleNamespace(audit_actor="TEST", role="auxiliar", session_id="test")
    return v15.DatabaseManager(str(path), session_context=context)


def _patient(cedula=CEDULA, nss="190065476", **extra):
    return {
        "Nombre": "PACIENTE SINTETICA",
        "NSS": nss,
        "Sexo": "Femenino",
        "Edad_num": 36,
        "Unidad": "Años",
        "Cédula": cedula,
        "Teléfono": "8095550101",
        "Aseguradora (ARS)": "HUMANO",
        "Fecha": "07/12/2026",
        "Hora": "10:00 AM",
        **extra,
    }


def _config(day="2026-12-07T08:00:00"):
    return confirmed_turn_config(state(turn_started_at=day, turn_code="8AM_8AM"))


def test_registering_an_attention_saves_the_sex_on_the_patient(v15, tmp_path):
    database = _database(v15, tmp_path / "clinical.db")
    database.guardar_atencion(_patient(Sexo="Masculino"), "GENERAL", turno_cfg=_config())
    assert database.buscar_paciente(CEDULA)["sexo"] == "Masculino"


def test_the_latest_attention_corrects_the_patient_sex(v15, tmp_path):
    database = _database(v15, tmp_path / "clinical.db")
    database.guardar_atencion(_patient(Sexo="Masculino"), "GENERAL", turno_cfg=_config())
    database.guardar_atencion(
        _patient(Sexo="Femenino", Fecha="08/12/2026"),
        "GENERAL",
        turno_cfg=_config("2026-12-08T08:00:00"),
    )
    assert database.buscar_paciente(CEDULA)["sexo"] == "Femenino"


def test_correcting_the_sex_of_an_attention_corrects_the_patient(v15, tmp_path):
    database = _database(v15, tmp_path / "clinical.db")
    attention_id = database.guardar_atencion(
        _patient(Sexo="Femenino"), "GENERAL", turno_cfg=_config()
    )
    database.actualizar_atencion_especifica(
        attention_id,
        {**_patient(Sexo="Masculino"), "Hoja": "GENERAL"},
        usuario="TEST",
        motivo="Sexo registrado por error",
    )
    assert database.obtener_atencion_por_id(attention_id)["sexo"] == "Masculino"
    assert database.buscar_paciente(CEDULA)["sexo"] == "Masculino"


def _drop_patient_sex_and_downgrade(database: Path) -> None:
    with closing(sqlite3.connect(database)) as connection:
        if "sexo" in {row[1] for row in connection.execute("PRAGMA table_info(pacientes)")}:
            connection.execute("ALTER TABLE pacientes DROP COLUMN sexo")
        connection.execute("UPDATE schema_version SET version=19 WHERE id=1")
        connection.commit()


def _patient_sex(database: Path, cedula: str):
    with closing(sqlite3.connect(database)) as connection:
        return connection.execute(
            "SELECT sexo FROM pacientes WHERE cedula_clean=? OR cedula=?",
            (cedula, cedula),
        ).fetchone()[0]


def test_v19_migration_fills_the_sex_from_the_latest_attention(v15, tmp_path):
    path = tmp_path / "clinical.db"
    database = _database(v15, path)
    later = _config("2026-12-08T08:00:00")
    # Two visits: the latest one wins.
    database.guardar_atencion(_patient(Sexo="Femenino"), "GENERAL", turno_cfg=_config())
    database.guardar_atencion(
        _patient(Sexo="Masculino", Fecha="08/12/2026"), "GENERAL", turno_cfg=later
    )
    # Short legacy value.
    short = database.guardar_atencion(
        _patient(cedula="00200000002", nss="290065476"), "GENERAL", turno_cfg=_config()
    )
    # No usable value: stays empty.
    blank = database.guardar_atencion(
        _patient(cedula="00300000003", nss="390065476"), "GENERAL", turno_cfg=_config()
    )
    # An annulled later visit does not override the active one.
    database.guardar_atencion(
        _patient(cedula="00400000004", nss="490065476", Sexo="Femenino"),
        "GENERAL",
        turno_cfg=_config(),
    )
    annulled = database.guardar_atencion(
        _patient(cedula="00400000004", nss="490065476", Sexo="Masculino", Fecha="08/12/2026"),
        "GENERAL",
        turno_cfg=later,
    )
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("UPDATE atenciones SET sexo='m' WHERE id=?", (short,))
        connection.execute("UPDATE atenciones SET sexo='' WHERE id=?", (blank,))
        connection.execute("UPDATE atenciones SET estado='ANULADA' WHERE id=?", (annulled,))
        connection.commit()
    _drop_patient_sex_and_downgrade(path)

    result = db_migrations.migrate_database(path, BackupManager(path, tmp_path / "backups"))

    assert (result["from_version"], result["to_version"]) == (19, 20)
    assert _patient_sex(path, CEDULA) == "Masculino"
    assert _patient_sex(path, "00200000002") == "Masculino"
    assert _patient_sex(path, "00300000003") in (None, "")
    assert _patient_sex(path, "00400000004") == "Femenino"
    with closing(sqlite3.connect(path)) as connection:
        migration = connection.execute(
            "SELECT name FROM schema_migrations WHERE version=20"
        ).fetchone()
    assert migration == ("patient_birth_date_and_sex",)


def test_sex_backfill_never_overwrites_a_known_sex_and_is_idempotent(v15, tmp_path):
    path = tmp_path / "clinical.db"
    database = _database(v15, path)
    database.guardar_atencion(_patient(Sexo="Masculino"), "GENERAL", turno_cfg=_config())
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("UPDATE pacientes SET sexo='Femenino'")
        assert db_migrations.backfill_patient_sex(connection) == 0
        connection.execute("UPDATE pacientes SET sexo=NULL")
        assert db_migrations.backfill_patient_sex(connection) == 1
        assert db_migrations.backfill_patient_sex(connection) == 0
        connection.commit()
    assert _patient_sex(path, CEDULA) == "Masculino"


def test_second_station_receives_the_sex_on_the_patient(tmp_path, monkeypatch):
    from admission_hybrid import AdmissionSyncService
    from tests.test_admission_reentry_sync_oct08 import station
    from tests.test_admission_sync_architecture import _MemoryCloud

    origin, store, config = station(tmp_path / "PC1.db", monkeypatch)
    origin.guardar_atencion(_patient(Sexo="Masculino", Fecha="04/10/2026"), "GENERAL", turno_cfg=config)
    cloud = _MemoryCloud()
    AdmissionSyncService(store, cloud).push_outbox()
    replica_manager, replica, _config = station(tmp_path / "PC2.db", monkeypatch)
    AdmissionSyncService(replica, cloud).synchronize_once()
    assert _patient_sex(Path(replica_manager.db_name), CEDULA) == "Masculino"

    # A record that lost its sex is filled by the next attention, never erased.
    with closing(sqlite3.connect(replica_manager.db_name)) as connection:
        connection.execute("UPDATE pacientes SET sexo=NULL")
        connection.commit()
    origin.guardar_atencion(
        _patient(Sexo="Masculino", Fecha="05/10/2026"), "GENERAL", turno_cfg=config
    )
    AdmissionSyncService(store, cloud).push_outbox()
    AdmissionSyncService(replica, cloud).synchronize_once()
    assert _patient_sex(Path(replica_manager.db_name), CEDULA) == "Masculino"


# --- Admission form -----------------------------------------------------------


@pytest.fixture
def qapp(monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.fixture
def form(qapp, tmp_path, monkeypatch):
    from tests.test_admission_initial_layout_20260822 import _build_admission_widget

    _app, shell, _stack, _billing, widget = _build_admission_widget(tmp_path, monkeypatch)
    try:
        yield widget.admission
    finally:
        shell.close()


def test_known_patient_brings_the_stored_sex(form):
    assert form.var_sexo.get() == "Femenino"
    form._apply_patient_ui({"nombre": "PACIENTE", "sexo": "Masculino"})
    assert form.var_sexo.get() == "Masculino"


def test_patient_without_stored_sex_keeps_the_form_choice(form):
    form.var_sexo.set("Masculino")
    form._apply_patient_ui({"nombre": "PACIENTE", "sexo": ""})
    assert form.var_sexo.get() == "Masculino"


def test_switching_patient_drops_the_previous_autofilled_sex(form):
    form._apply_patient_ui({"nombre": "PRIMERO", "sexo": "Masculino"})
    form._apply_patient_ui({"nombre": "SEGUNDA", "sexo": None})
    assert form.var_sexo.get() == "Femenino"


def test_cloud_result_does_not_override_a_sex_chosen_after_autofill(form):
    form._apply_patient_ui({"nombre": "PACIENTE", "sexo": "Femenino"})
    form.var_sexo.set("Masculino")
    form._apply_patient_ui(
        {"nombre": "PACIENTE", "sexo": "Femenino"}, respect_dirty=True
    )
    assert form.var_sexo.get() == "Masculino"


def test_pregnancy_is_never_remembered(form, monkeypatch):
    monkeypatch.setattr(form, "_preguntar_limpiar", lambda *a, **k: True, raising=False)
    form.var_sexo.set("Femenino")
    form.var_embarazada.set(True)
    form._apply_patient_ui({"nombre": "OTRA", "sexo": "Femenino", "embarazada": 1})
    form.limpiar_campos()
    form._apply_patient_ui({"nombre": "OTRA", "sexo": "Femenino"})
    assert not form.var_embarazada.get()
