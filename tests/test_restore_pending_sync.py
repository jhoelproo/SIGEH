"""Restoring a backup must not lose changes the central server has not received.

The hybrid outbox (sync_outbox) lives in the same SQLite file a restore
replaces. Synthetic data only; everything lives in tmp_path.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from admission_v15_adapter import load_v15_application_module
from tests import test_admission_hybrid as fixtures


@pytest.fixture
def station(tmp_path, monkeypatch):
    """A V15 database with the hybrid outbox active, as on a connected station."""
    from admission_hybrid import OfflineAdmissionStore

    module = load_v15_application_module()
    monkeypatch.setattr(module, "BACKUPS_DIR", str(tmp_path / "backups"))
    context = SimpleNamespace(audit_actor="TEST", role="administrador", session_id="t")
    database = module.DatabaseManager(str(tmp_path / "clinical.db"), session_context=context)
    store = OfflineAdmissionStore(database.db_name)
    store.configure_runtime_context(fixtures.session(), device_id="PC-1")
    return database


def _sql(database, statement, params=()):
    with closing(sqlite3.connect(database.db_name)) as connection:
        rows = connection.execute(statement, params).fetchall()
        connection.commit()
        return rows


def _add_attention(database, name="PACIENTE SINTETICA"):
    _sql(database, "INSERT INTO pacientes(nombre) VALUES(?)", (name,))
    _sql(
        database,
        """INSERT INTO atenciones(
               paciente_id,dia_operativo_id,turno_id,nombre,estado,tipo_atencion,hoja
           ) VALUES((SELECT MAX(id) FROM pacientes),1,1,?,'ACTIVA','EMERGENCIA','GENERAL')""",
        (name,),
    )
    return _sql(database, "SELECT MAX(id) FROM atenciones")[0][0]


def _backups(database):
    return sorted(path.name for path in Path(database.backup_manager.backup_root).iterdir())


@pytest.mark.parametrize("status", ["PENDING", "RETRY", "CONFLICT"])
def test_restore_is_refused_while_changes_have_not_reached_the_server(station, status):
    backup = station.backup_manager.create("before_attention")
    attention_id = _add_attention(station)
    _sql(station, "UPDATE sync_outbox SET sync_status=?", (status,))
    before = _backups(station)

    with pytest.raises(Exception) as refused:
        station.backup_manager.restore_database(backup)

    assert getattr(refused.value, "code", "") == "RESTORE_BLOCKED_PENDING_SYNC"
    assert refused.value.count == 1
    assert "servidor central" in str(refused.value)
    # Nothing changed: the attention, its queued event and the backup list.
    assert _sql(station, "SELECT id FROM atenciones") == [(attention_id,)]
    assert _sql(station, "SELECT sync_status FROM sync_outbox") == [(status,)]
    assert _backups(station) == before


def test_restore_works_once_every_change_was_accepted(station):
    backup = station.backup_manager.create("before_attention")
    _add_attention(station)
    _sql(station, "UPDATE sync_outbox SET sync_status='SYNCED'")
    assert station.backup_manager.unsent_sync_events() == 0

    station.backup_manager.restore_database(backup)

    assert _sql(station, "SELECT COUNT(*) FROM atenciones") == [(0,)]


def test_restore_never_reuses_a_local_id_already_used(station):
    backup = station.backup_manager.create("before_attentions")
    used = [_add_attention(station, f"PACIENTE {n}") for n in range(3)]
    _sql(station, "UPDATE sync_outbox SET sync_status='SYNCED'")

    station.backup_manager.restore_database(backup)
    new_id = _add_attention(station, "PACIENTE NUEVA")

    # The synced attentions are known centrally by these IDs.
    assert new_id > max(used)


def test_a_database_without_hybrid_outbox_restores_as_before(tmp_path):
    from admission_source.emergency_core.backup import BackupManager

    database = tmp_path / "plain.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT, v TEXT)")
        connection.execute("INSERT INTO t(v) VALUES('old')")
        connection.commit()
    manager = BackupManager(database, tmp_path / "backups")
    backup = manager.create("before")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("INSERT INTO t(v) VALUES('new')")
        connection.commit()

    assert manager.unsent_sync_events() == 0
    manager.restore_database(backup)

    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT v FROM t").fetchall() == [("old",)]
        connection.execute("INSERT INTO t(v) VALUES('next')")
        assert connection.execute("SELECT MAX(id) FROM t").fetchone() == (3,)


def test_a_damaged_database_can_still_be_restored(tmp_path):
    from admission_source.emergency_core.backup import BackupManager

    database = tmp_path / "damaged.db"
    database.write_bytes(b"not a database" * 100)
    manager = BackupManager(database, tmp_path / "backups")

    # Unreadable: nothing can be sent from it, so it must not block recovery.
    assert manager.unsent_sync_events() == 0


def test_restore_screen_checks_pending_changes_before_asking_for_the_admin():
    source = Path(__file__).resolve().parents[1].joinpath(
        "ADMISION_PYSIDE6_V15", "facturacion_tabs_pyside6.py"
    ).read_text(encoding="utf-8")
    start = source.index("def restaurar_respaldo_ui():")
    body = source[start:source.index("backup_actions = ", start)]
    assert body.index("unsent_sync_events()") < body.index("_solicitar_autorizacion_admin(")
