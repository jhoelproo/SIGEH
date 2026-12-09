"""The birth date is stored once per patient and travels with each attention."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from admission_sheet_state import confirmed_turn_config
from admission_source.emergency_core import db_migrations
from admission_source.emergency_core.backup import BackupManager
from admission_v15_adapter import load_v15_application_module
from tests.test_admission_sheet_state import state


def _columns(database: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(database)) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_new_local_database_has_birth_date_columns(tmp_path):
    database = tmp_path / "admission.db"
    db_migrations.migrate_database(database, BackupManager(database, tmp_path / "backups"))
    assert "fecha_nacimiento" in _columns(database, "pacientes")
    assert "fecha_nacimiento" in _columns(database, "atenciones")


def test_v19_station_is_migrated_after_a_verified_backup(tmp_path):
    database = tmp_path / "admission.db"
    backups = BackupManager(database, tmp_path / "backups")
    db_migrations.migrate_database(database, backups)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("ALTER TABLE pacientes DROP COLUMN fecha_nacimiento")
        connection.execute("ALTER TABLE atenciones DROP COLUMN fecha_nacimiento")
        connection.execute("UPDATE schema_version SET version=19 WHERE id=1")
        connection.commit()

    result = db_migrations.migrate_database(database, backups)

    assert result["migrated"] is True
    assert (result["from_version"], result["to_version"]) == (19, 20)
    assert backups.verify(Path(result["backup"]))["database"] == database.name
    assert "fecha_nacimiento" in _columns(database, "pacientes")
    assert "fecha_nacimiento" in _columns(database, "atenciones")
    with closing(sqlite3.connect(database)) as connection:
        migration = connection.execute(
            "SELECT name,details_json FROM schema_migrations WHERE version=20"
        ).fetchone()
    assert migration == (
        "patient_birth_date_and_sex",
        '{"from_version": 19, "patients_with_sex": 0}',
    )


@pytest.fixture
def v15(tmp_path, monkeypatch):
    module = load_v15_application_module()
    monkeypatch.setattr(module, "BACKUPS_DIR", str(tmp_path / "backups"))
    return module


def _database(v15, tmp_path):
    context = SimpleNamespace(audit_actor="TEST", role="auxiliar", session_id="test")
    return v15.DatabaseManager(str(tmp_path / "clinical.db"), session_context=context)


def _patient(**extra):
    return {
        "Nombre": "PACIENTE SINTETICA",
        "NSS": "190065476",
        "Sexo": "Femenino",
        "Edad_num": 36,
        "Unidad": "Años",
        "Cédula": "00100000001",
        "Teléfono": "8095550101",
        "Aseguradora (ARS)": "HUMANO",
        "Fecha": "07/12/2026",
        "Hora": "10:00 AM",
        **extra,
    }


def _config(day="2026-12-07T08:00:00"):
    return confirmed_turn_config(state(turn_started_at=day, turn_code="8AM_8AM"))


def test_birth_date_is_saved_on_the_patient_and_the_attention(v15, tmp_path):
    database = _database(v15, tmp_path)
    attention = database.guardar_atencion(
        _patient(FechaNacimiento="1990-03-05"), "GENERAL", turno_cfg=_config()
    )
    assert database.obtener_atencion_por_id(attention)["fecha_nacimiento"] == "1990-03-05"
    assert database.buscar_paciente("00100000001")["fecha_nacimiento"] == "1990-03-05"


def test_a_later_visit_without_birth_date_keeps_the_known_one(v15, tmp_path):
    database = _database(v15, tmp_path)
    database.guardar_atencion(
        _patient(FechaNacimiento="1990-03-05"), "GENERAL", turno_cfg=_config()
    )
    database.guardar_atencion(
        _patient(Fecha="08/12/2026"), "GENERAL", turno_cfg=_config("2026-12-08T08:00:00")
    )
    assert database.buscar_paciente("00100000001")["fecha_nacimiento"] == "1990-03-05"


def test_a_corrected_birth_date_replaces_the_old_one(v15, tmp_path):
    database = _database(v15, tmp_path)
    database.guardar_atencion(
        _patient(FechaNacimiento="1990-03-05"), "GENERAL", turno_cfg=_config()
    )
    database.guardar_atencion(
        _patient(Fecha="08/12/2026", FechaNacimiento="1990-05-03"),
        "GENERAL",
        turno_cfg=_config("2026-12-08T08:00:00"),
    )
    assert database.buscar_paciente("00100000001")["fecha_nacimiento"] == "1990-05-03"


def test_attention_events_send_the_birth_date_to_the_central_server(tmp_path):
    from admission_hybrid import OfflineAdmissionStore
    from tests import test_admission_hybrid as fixtures

    database = tmp_path / "admission.db"
    fixtures.HybridAdmissionTests._create_v15_like_database(database)
    store = OfflineAdmissionStore(database)
    store.configure_runtime_context(fixtures.session(), device_id="PC-1")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("INSERT INTO pacientes(id,nombre) VALUES(1,'SYNTHETIC')")
        connection.execute(
            """INSERT INTO atenciones(
                   paciente_id,dia_operativo_id,turno_id,nombre,estado,tipo_atencion,
                   hoja,fecha_nacimiento
               ) VALUES(1,1,1,'SYNTHETIC','ACTIVA','EMERGENCIA','GENERAL','1990-03-05')"""
        )
        connection.execute("UPDATE atenciones SET fecha_nacimiento='1990-05-03' WHERE id=1")
        connection.commit()
        payloads = [
            json.loads(row[0])
            for row in connection.execute(
                "SELECT payload_json FROM sync_outbox ORDER BY rowid"
            )
        ]
    assert payloads[0]["birth_date"] == "1990-03-05"
    assert payloads[-1]["birth_date"] == "1990-05-03"
    assert len(payloads) == 2  # the correction itself produced an event
