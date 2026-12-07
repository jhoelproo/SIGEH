"""Admin maintenance tools inside SIGEH change the server or are refused.

The V15 tools only change this computer's database, and those changes never
reach the server: the outbox only records attention edits. Inside SIGEH each
tool now sends its change to the server, or explains why it is unavailable.
"""

from __future__ import annotations

import inspect
import sqlite3
from contextlib import closing, nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import ars_management as insurers
from admission_v15_adapter import (
    NSS_MERGE_UNAVAILABLE,
    PATIENT_PURGE_UNAVAILABLE,
    _HybridDatabaseProxy,
    load_v15_application_module,
)

PATIENT_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture(scope="module")
def v15():
    return load_v15_application_module()


def _proxy(database, *, offline=False, directory=None):
    instance = object.__new__(_HybridDatabaseProxy)
    runtime = SimpleNamespace(
        offline=offline,
        username="QA",
        current_user={"username": "QA", "role": "administrador"},
        host=SimpleNamespace(connection_factory=lambda: nullcontext("connection")),
        require_write=Mock(),
        patient_directory=directory,
    )
    object.__setattr__(instance, "_database", database)
    object.__setattr__(instance, "_runtime", runtime)
    return instance


@pytest.fixture
def station(v15, tmp_path):
    context = SimpleNamespace(audit_actor="TEST", role="administrador", session_id="t")
    return v15.DatabaseManager(str(tmp_path / "clinical.db"), session_context=context)


def _sql(database, statement, params=()):
    with closing(sqlite3.connect(database.db_name)) as connection:
        rows = connection.execute(statement, params).fetchall()
        connection.commit()
        return rows


def _nss_revision(database):
    _sql(
        database,
        "INSERT INTO pacientes(id,nombre,nss,nss_clean) "
        "VALUES(1,'PACIENTE REFERENCIA','190065476','190065476')",
    )
    _sql(
        database,
        "INSERT INTO pacientes(id,nombre,nss,nss_clean,global_patient_id) "
        "VALUES(2,'PACIENTE NUEVA','190065476','190065476',?)",
        (PATIENT_ID,),
    )
    _sql(
        database,
        "INSERT INTO nss_conflictos(id,nss_normalizado,paciente_nuevo_id,"
        "paciente_referencia_id,detalle) VALUES(7,'190065476',2,1,'prueba')",
    )


def _directory(nss_on_server="190065476"):
    central = SimpleNamespace(
        snapshots_for_ids=Mock(
            return_value=[{"nss_normalized": nss_on_server, "server_revision": 4}]
        )
    )
    return SimpleNamespace(central=central, update_patient=Mock())


# Purging a test patient ---------------------------------------------------


def test_purging_a_patient_is_refused_without_touching_the_station():
    database = Mock()
    proxy = _proxy(database)
    for method in (proxy.previsualizar_eliminacion_paciente, proxy.eliminar_paciente_completo):
        with pytest.raises(RuntimeError, match="Anular atención"):
            method(1)
    database.previsualizar_eliminacion_paciente.assert_not_called()
    database.eliminar_paciente_completo.assert_not_called()
    assert proxy.purga_fisica_no_disponible == PATIENT_PURGE_UNAVAILABLE


def test_purge_dialog_explains_the_refusal_before_asking_anything(v15):
    source = inspect.getsource(v15)
    start = source.index("def eliminar_paciente_total():")
    body = source[start : source.index("_solicitar_autorizacion_admin", start)]
    assert body.index("purga_fisica_no_disponible") < body.index(
        "previsualizar_eliminacion_paciente(paciente_id)"
    )


# ARS maintenance ------------------------------------------------------------


@pytest.mark.parametrize("tool", ["normalizar_todas_ars", "limpiar_ars_cortas_invalidas"])
def test_ars_maintenance_goes_to_the_server(v15, monkeypatch, tool):
    apply = Mock(return_value=2)
    monkeypatch.setattr(insurers, "apply_insurer_rule", apply)
    database = object.__new__(v15.DatabaseManager)
    proxy = _proxy(database)

    assert getattr(proxy, tool)() == 2
    connection, rule, actor = apply.call_args.args
    assert connection == "connection" and actor["username"] == "QA"
    proxy._runtime.require_write.assert_called_once()

    with pytest.raises(RuntimeError, match="Conecta"):
        getattr(_proxy(database, offline=True), tool)()
    assert apply.call_count == 1


def test_ars_maintenance_uses_the_same_rules_as_the_station(v15, monkeypatch):
    apply = Mock(return_value=0)
    monkeypatch.setattr(insurers, "apply_insurer_rule", apply)
    proxy = _proxy(object.__new__(v15.DatabaseManager))

    proxy.limpiar_ars_cortas_invalidas()
    short_rule = apply.call_args.args[1]
    assert short_rule("123", "") == "SIN SEGURO"
    assert short_rule("SENASA", "") == ""

    proxy.normalizar_todas_ars()
    assert apply.call_args.args[1] is v15.normalizar_seguro


# NSS review -------------------------------------------------------------------


def test_merging_records_is_refused(station):
    _nss_revision(station)
    proxy = _proxy(station, directory=_directory())
    with pytest.raises(RuntimeError, match="fusión"):
        proxy.resolver_revision_nss(7, "FUSIONAR_CON_EXISTENTE", "ADMIN", "motivo de prueba")
    assert _sql(station, "SELECT estado FROM nss_conflictos")[0][0] == "PENDIENTE"
    assert _sql(station, "SELECT COUNT(*) FROM pacientes")[0][0] == 2
    assert proxy.fusion_fichas_no_disponible == NSS_MERGE_UNAVAILABLE


def test_unlinking_an_nss_reaches_the_server_first(station):
    _nss_revision(station)
    directory = _directory()
    proxy = _proxy(station, directory=directory)

    proxy.resolver_revision_nss(7, "DESVINCULAR_NSS", "ADMIN", "motivo de prueba")

    directory.update_patient.assert_called_once_with(
        PATIENT_ID,
        {"nss": ""},
        expected_revision=4,
        actor_user="QA",
        actor_role="administrador",
        propagate_recent=False,
    )
    assert _sql(station, "SELECT nss FROM pacientes WHERE id=2")[0][0] is None
    assert _sql(station, "SELECT estado FROM nss_conflictos")[0][0] == "RESUELTO"


def test_unlinking_leaves_a_different_server_nss_alone(station):
    _nss_revision(station)
    directory = _directory(nss_on_server="999999999")
    _proxy(station, directory=directory).resolver_revision_nss(
        7, "DESVINCULAR_NSS", "ADMIN", "motivo de prueba"
    )
    directory.update_patient.assert_not_called()
    assert _sql(station, "SELECT estado FROM nss_conflictos")[0][0] == "RESUELTO"


def test_unlinking_offline_changes_nothing(station):
    _nss_revision(station)
    directory = _directory()
    with pytest.raises(RuntimeError, match="Conecta"):
        _proxy(station, offline=True, directory=directory).resolver_revision_nss(
            7, "DESVINCULAR_NSS", "ADMIN", "motivo de prueba"
        )
    directory.update_patient.assert_not_called()
    assert _sql(station, "SELECT nss FROM pacientes WHERE id=2")[0][0] == "190065476"
    assert _sql(station, "SELECT estado FROM nss_conflictos")[0][0] == "PENDIENTE"


def test_keeping_both_records_stays_local(station):
    _nss_revision(station)
    directory = _directory()
    proxy = _proxy(station, offline=True, directory=directory)
    proxy.resolver_revision_nss(7, "MANTENER_AMBOS", "ADMIN", "motivo de prueba")
    directory.update_patient.assert_not_called()
    proxy._runtime.require_write.assert_called_once()
    assert _sql(station, "SELECT estado FROM nss_conflictos")[0][0] == "RESUELTO"


def test_merge_dialog_explains_the_refusal_before_asking_for_a_reason(v15):
    source = inspect.getsource(v15)
    start = source.index("def resolver_nss(tipo, descripcion):")
    body = source[start : source.index("simpledialog.askstring", start)]
    assert "fusion_fichas_no_disponible" in body
