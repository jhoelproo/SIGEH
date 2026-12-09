"""Admin tools on a SIGEH station's database, called without SIGEH's proxy.

The station's SQLite file also holds the hybrid outbox (sync_outbox). Only
INSERT/UPDATE on ``atenciones`` enqueue events, so tools that DELETE patients
or UPDATE ``pacientes`` would change this PC only. Inside SIGEH the proxy
sends them to the server or refuses them (PR #41, tests in
test_admin_tools_reach_server.py). V15's own DatabaseManager now refuses them
too whenever the database is a SIGEH station's, so no other path can bypass
the server. Synthetic data only; everything lives in tmp_path.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from admission_v15_adapter import load_v15_application_module
from tests import test_admission_hybrid as fixtures


@pytest.fixture
def v15(tmp_path, monkeypatch):
    module = load_v15_application_module()
    monkeypatch.setattr(module, "BACKUPS_DIR", str(tmp_path / "backups"))
    return module


@pytest.fixture
def station(v15, tmp_path):
    """A V15 database with the hybrid outbox active, as on a connected station."""
    from admission_hybrid import OfflineAdmissionStore

    context = SimpleNamespace(audit_actor="TEST", role="administrador", session_id="t")
    database = v15.DatabaseManager(str(tmp_path / "clinical.db"), session_context=context)
    store = OfflineAdmissionStore(database.db_name)
    store.configure_runtime_context(fixtures.session(), device_id="PC-1")
    return database


def _sql(database, statement, params=()):
    with closing(sqlite3.connect(database.db_name)) as connection:
        rows = connection.execute(statement, params).fetchall()
        connection.commit()
        return rows


def _add_patient_with_attention(database, *, ars="SENASA"):
    _sql(
        database,
        "INSERT INTO pacientes(id,nombre,ars,nss) VALUES(1,'PACIENTE SINTETICA',?,'190065476')",
        (ars,),
    )
    _sql(
        database,
        """INSERT INTO atenciones(
               paciente_id,dia_operativo_id,turno_id,nombre,estado,tipo_atencion,hoja,ars
           ) VALUES(1,1,1,'PACIENTE SINTETICA','ACTIVA','EMERGENCIA','GENERAL',?)""",
        (ars,),
    )
    # The create event was already sent; only later changes matter here.
    _sql(database, "UPDATE sync_outbox SET sync_status='SENT'")


def _pending(database):
    return _sql(
        database,
        "SELECT entity_type,operation FROM sync_outbox WHERE sync_status='PENDING'",
    )


def test_control_editing_an_attention_is_sent_to_the_server(station):
    _add_patient_with_attention(station)
    _sql(station, "UPDATE atenciones SET hoja='PEDIATRIA' WHERE id=1")
    assert _pending(station), "control: an attention edit must enqueue an event"


def _counts(database):
    return _sql(
        database,
        "SELECT (SELECT COUNT(*) FROM pacientes),(SELECT COUNT(*) FROM atenciones)",
    )[0]


def test_purging_a_synced_patient_is_refused_without_touching_the_station(
    station, tmp_path
):
    _add_patient_with_attention(station)
    backups = tmp_path / "backups"

    def backup_files():
        return sorted(p.relative_to(backups) for p in backups.rglob("*")) if backups.exists() else []

    before = backup_files()
    with pytest.raises(RuntimeError, match="servidor central de SIGEH"):
        station.eliminar_paciente_completo(
            1, "paciente de prueba", "ADMIN", confirmado_prueba=True
        )
    with pytest.raises(RuntimeError, match="servidor central de SIGEH"):
        station.previsualizar_eliminacion_paciente(1)
    assert _counts(station) == (1, 1)
    assert backup_files() == before, "no backup or quarantine was made"


@pytest.mark.parametrize(
    "tool, args",
    [
        ("reemplazar_ars_global", ("SENASA", "HUMANO")),
        ("eliminar_ars_global", ("SENASA",)),
        ("normalizar_todas_ars", ()),
        ("limpiar_ars_cortas_invalidas", ()),
    ],
)
def test_patient_ars_tools_are_refused_on_a_station(station, tool, args):
    _add_patient_with_attention(station, ars="SENASA")
    with pytest.raises(RuntimeError, match="servidor central de SIGEH"):
        getattr(station, tool)(*args)
    assert _sql(station, "SELECT ars FROM pacientes WHERE id=1") == [("SENASA",)]


def test_standalone_v15_still_replaces_ars_locally(v15, tmp_path):
    context = SimpleNamespace(audit_actor="TEST", role="administrador", session_id="t")
    database = v15.DatabaseManager(str(tmp_path / "standalone.db"), session_context=context)
    _sql(
        database,
        "INSERT INTO pacientes(id,nombre,ars,nss) VALUES(1,'PACIENTE SINTETICA','SENASA','190065476')",
    )
    assert database.reemplazar_ars_global("SENASA", "HUMANO") == 1
    assert _sql(database, "SELECT ars FROM pacientes WHERE id=1") == [("HUMANO",)]
