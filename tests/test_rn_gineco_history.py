from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ADMISION_PYSIDE6_V15 import derivaciones_gineco as delivery
from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admission


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("EMERGENCIAS_DATA_DIR", str(tmp_path))
    now = datetime.now().replace(microsecond=0)
    monkeypatch.setattr(admission, "turno_config_es_vigente", lambda *_a, **_kw: True)
    monkeypatch.setattr(
        admission,
        "obtener_rango_turno_efectivo",
        lambda *_: (now, now + timedelta(days=1)),
    )
    db = admission.DatabaseManager(
        db_name=str(tmp_path / "admission.db"),
        session_context=SimpleNamespace(
            audit_actor="QA", role="administrador", session_id="QA"
        ),
    )
    db.test_shift = {
        "fecha_base": now.date(),
        "turno_codigo": "8AM_8AM",
        "representante": "QA",
        "inicio_real_dt": now,
    }
    return db


def patient(name="RN- MADRE DE PRUEBA"):
    return {
        "Nombre": name,
        "Sexo": "Femenino",
        "Edad_num": 1,
        "Unidad": "Días",
        "Cédula": "00100000011",
        "Teléfono": "8095550101",
        "Dirección": "CALLE DEMO",
        "Nacionalidad": "DOMINICANA",
        "Aseguradora (ARS)": "HUMANO",
        "NSS": "001002003",
        "Fecha": datetime.now().strftime("%d/%m/%Y"),
        "Hora": "10:30 AM",
        "TipoAtencion": "EMERGENCIA",
    }


def test_rn_snapshot_and_reopened_pdf_keep_prefix_but_master_keeps_mother(
    manager, monkeypatch
):
    data = patient()
    identity = manager.guardar_atencion(data, "PEDIATRIA", turno_cfg=manager.test_shift)
    snapshot = manager.obtener_atencion_por_id(identity)
    assert snapshot["nombre"] == data["Nombre"]
    with closing(manager._connect()) as con:
        master = con.execute(
            "SELECT nombre,telefono,direccion,nacionalidad FROM pacientes"
        ).fetchone()
    assert tuple(master) == (
        "MADRE DE PRUEBA",
        data["Teléfono"],
        data["Dirección"],
        data["Nacionalidad"],
    )
    data["Nombre"] = "rn : MADRE CORREGIDA"
    data["Hoja"] = "PEDIATRIA"
    manager.actualizar_atencion_especifica(
        identity, data, actualizar_ficha=True, motivo="Corregir nombre de madre"
    )
    snapshot = manager.obtener_atencion_por_id(identity)
    assert snapshot["nombre"] == "RN- MADRE CORREGIDA"
    pdf = Mock(return_value="synthetic.pdf")
    monkeypatch.setattr(admission, "crear_pdf_temporal", pdf)
    form = SimpleNamespace(
        db=manager,
        _snapshot_a_datos=lambda row: admission.App._snapshot_a_datos(None, row),
    )
    assert (
        admission.App._crear_hoja_temporal_atencion(form, identity) == "synthetic.pdf"
    )
    assert pdf.call_args.args[1]["Nombre"] == "RN- MADRE CORREGIDA"
    with closing(manager._connect()) as con:
        assert (
            con.execute("SELECT nombre FROM pacientes").fetchone()[0]
            == "MADRE CORREGIDA"
        )


@pytest.mark.parametrize(
    "mode,enabled,queued",
    [
        (delivery.SOLO_ENVIAR, True, True),
        (delivery.ENVIAR_E_IMPRIMIR, True, True),
        (delivery.SOLO_IMPRIMIR, True, False),
        (delivery.SOLO_ENVIAR, False, False),
    ],
)
def test_general_to_gineco_queues_in_the_correction_transaction(
    manager, mode, enabled, queued
):
    data = patient("PACIENTE DEMO")
    identity = manager.guardar_atencion(data, "GENERAL", turno_cfg=manager.test_shift)
    data.update(Hoja="GINECOLOGIA")
    data[delivery.PREFERENCIA] = mode
    data[delivery.PREFERENCIA_ENVIO] = enabled
    manager.actualizar_atencion_especifica(
        identity, data, motivo="Cambiar a ginecologia"
    )
    with closing(manager._connect()) as con:
        row = con.execute(
            "SELECT sobre FROM gineco_envio WHERE visita=?", (identity,)
        ).fetchone()
    assert bool(row and row[0]) is queued


def test_manual_resend_reuses_delivery_identity_and_rejects_invalid_cases(manager):
    data = patient("PACIENTE DEMO")
    data[delivery.PREFERENCIA] = delivery.SOLO_ENVIAR
    identity = manager.guardar_atencion(
        data, "GINECOLOGIA", turno_cfg=manager.test_shift
    )
    sent = []
    with closing(manager._connect()) as con:
        delivery.entregar_pendientes(con, sent.append)
    preferences = {
        delivery.PREFERENCIA: delivery.SOLO_ENVIAR,
        delivery.PREFERENCIA_ENVIO: True,
    }
    manager.reenviar_a_ginecologia(identity, preferencias=preferences, usuario="QA")
    with closing(manager._connect()) as con:
        delivery.entregar_pendientes(con, sent.append)
    assert len(sent) == 2 and json.loads(sent[0])["id"] == json.loads(sent[1])["id"]
    assert json.loads(sent[1])["campos"]["direccion"] == data["Dirección"]
    with pytest.raises(ValueError, match="Habilita"):
        manager.reenviar_a_ginecologia(identity, preferencias={}, usuario="QA")
    with pytest.raises(ValueError):
        manager.reenviar_a_ginecologia(999, preferencias=preferences, usuario="QA")
    with closing(manager._connect()) as con, con:
        con.execute("UPDATE atenciones SET hoja='GENERAL' WHERE id=?", (identity,))
    with pytest.raises(ValueError, match="Ginecología"):
        manager.reenviar_a_ginecologia(identity, preferencias=preferences, usuario="QA")


@pytest.mark.parametrize(
    "name,master,display",
    [
        ("rn :  Madre   Demo", "Madre Demo", "RN- Madre Demo"),
        ("RN– Madre Demo", "Madre Demo", "RN- Madre Demo"),
        ("ERNESTO DEMO", "ERNESTO DEMO", "ERNESTO DEMO"),
        ("MADRE DEMO", "MADRE DEMO", "MADRE DEMO"),
        ("", "", ""),
    ],
)
def test_rn_names_are_explicit_and_preserve_regular_names(name, master, display):
    from admission_demographics import attention_display_name, patient_autocomplete_name

    assert patient_autocomplete_name(name) == master
    assert attention_display_name(name) == display


def test_resend_and_automatic_transition_rollback_with_audit_failure(
    manager, monkeypatch
):
    data = patient("PACIENTE DEMO")
    identity = manager.guardar_atencion(data, "GENERAL", turno_cfg=manager.test_shift)
    data.update(Hoja="GINECOLOGIA")
    data[delivery.PREFERENCIA] = delivery.SOLO_ENVIAR
    data[delivery.PREFERENCIA_ENVIO] = True
    monkeypatch.setattr(
        manager,
        "_registrar_auditoria_conn",
        Mock(side_effect=RuntimeError("audit failed")),
    )
    with pytest.raises(RuntimeError, match="audit failed"):
        manager.actualizar_atencion_especifica(
            identity, data, motivo="Cambiar a ginecologia"
        )
    with closing(manager._connect()) as con:
        assert (
            con.execute(
                "SELECT hoja FROM atenciones WHERE id=?", (identity,)
            ).fetchone()[0]
            == "GENERAL"
        )
        assert con.execute("SELECT COUNT(*) FROM gineco_envio").fetchone()[0] == 0


def test_pending_delivery_keeps_newer_correction_when_old_ack_arrives(manager):
    data = patient("PACIENTE DEMO")
    data[delivery.PREFERENCIA] = delivery.SOLO_ENVIAR
    identity = manager.guardar_atencion(
        data, "GINECOLOGIA", turno_cfg=manager.test_shift
    )

    def changed_while_sending(_envelope):
        data["Dirección"] = "DIRECCION CORREGIDA"
        with closing(manager._connect()) as other, other:
            delivery.encolar(other, identity, "GINECOLOGIA", data)

    with closing(manager._connect()) as con:
        delivery.entregar_pendientes(con, changed_while_sending)
        pending = con.execute(
            "SELECT sobre FROM gineco_envio WHERE visita=?", (identity,)
        ).fetchone()[0]
        assert json.loads(pending)["campos"]["direccion"] == "DIRECCION CORREGIDA"


def test_history_resend_uses_worker_and_surfaces_disabled_configuration(monkeypatch):
    tree = Mock()
    tree.selection.return_value = ("row",)
    tree.item.return_value = (17,)
    form = Mock()
    form.app_settings = {}
    form._exigir_permiso.return_value = True
    admission.App.reenviar_ginecologia_seleccionada(form, tree)
    args = form._ejecutar_en_segundo_plano.call_args
    form.db.reenviar_a_ginecologia.assert_not_called()
    args.args[1]()
    form.db.reenviar_a_ginecologia.assert_called_once_with(
        17,
        preferencias={},
        usuario=form._actor_actual.return_value,
        global_attention_id="",
    )
    args.kwargs["al_error"](ValueError("Habilita el envío"))
    form._mostrar_dialogo_modal_unico.assert_called_once_with(
        "Ginecología", "Habilita el envío"
    )
    args.kwargs["al_terminar"](True)
    form._mostrar_notificacion.assert_called_once()


def test_rn_sync_to_another_station_preserves_attendance_and_mother(tmp_path):
    import sqlite3
    from uuid import uuid4
    from admission_hybrid import OfflineAdmissionStore
    from tests.test_admission_hybrid_offline_sync import (
        create_v15_database,
        operational_session,
    )

    path = tmp_path / "replica.db"
    create_v15_database(path)
    store = OfflineAdmissionStore(path)
    store.configure_runtime_context(operational_session(), device_id="PC-2")
    attention, mother = str(uuid4()), str(uuid4())
    store.apply_remote_event(
        {
            "sequence": 1,
            "event_uuid": str(uuid4()),
            "entity_type": "attention",
            "entity_uuid": attention,
            "operation": "CREATE",
            "origin_device_id": "PC-1",
            "resulting_version": 1,
            "payload_json": {
                "global_attention_id": attention,
                "global_patient_id": mother,
                "name": "RN- MADRE REMOTA",
                "turn_id": 316,
                "ars": "HUMANO",
                "version": 1,
                "age": 1,
                "age_unit": "Días",
                "phone": "8095550101",
                "address": "CALLE DEMO",
                "nationality": "DOMINICANA",
            },
        }
    )
    with closing(sqlite3.connect(path)) as con:
        assert (
            con.execute("SELECT nombre FROM atenciones").fetchone()[0]
            == "RN- MADRE REMOTA"
        )
        assert (
            con.execute("SELECT nombre FROM pacientes").fetchone()[0] == "MADRE REMOTA"
        )


def test_newborn_pdf_contains_prefix_on_the_actual_sheet(tmp_path, monkeypatch):
    from pypdf import PdfReader

    monkeypatch.setenv("EMERGENCIAS_DATA_DIR", str(tmp_path))
    path = admission.crear_pdf_temporal("PEDIATRIA", patient(), mostrar_error=False)
    assert path
    try:
        text = " ".join(page.extract_text() for page in PdfReader(path).pages)
        assert "RN- MADRE DE PRUEBA" in text
    finally:
        Path(path).unlink(missing_ok=True)


@pytest.mark.parametrize("allowed,selected", [(False, ("row",)), (True, ())])
def test_history_resend_does_not_submit_without_permission_or_selection(
    allowed, selected
):
    form, tree = Mock(), Mock()
    form._exigir_permiso.return_value = allowed
    tree.selection.return_value = selected
    admission.App.reenviar_ginecologia_seleccionada(form, tree)
    form._ejecutar_en_segundo_plano.assert_not_called()


def test_gineco_to_general_stops_a_pending_delivery(manager):
    data = patient("PACIENTE DEMO")
    data[delivery.PREFERENCIA] = delivery.SOLO_ENVIAR
    identity = manager.guardar_atencion(
        data, "GINECOLOGIA", turno_cfg=manager.test_shift
    )
    data["Hoja"] = "GENERAL"
    manager.actualizar_atencion_especifica(
        identity, data, motivo="Corregir especialidad"
    )
    sender = Mock()
    with closing(manager._connect()) as con:
        assert delivery.entregar_pendientes(con, sender) == 0
    sender.assert_not_called()


def test_resend_cannot_reactivate_cancelled_attendance(manager):
    data = patient("PACIENTE DEMO")
    data[delivery.PREFERENCIA] = delivery.SOLO_ENVIAR
    identity = manager.guardar_atencion(
        data, "GINECOLOGIA", turno_cfg=manager.test_shift
    )
    with closing(manager._connect()) as con, con:
        con.execute("UPDATE atenciones SET estado='ANULADA' WHERE id=?", (identity,))
    preferences = {
        delivery.PREFERENCIA: delivery.SOLO_ENVIAR,
        delivery.PREFERENCIA_ENVIO: True,
    }
    with pytest.raises(ValueError, match="activa"):
        manager.reenviar_a_ginecologia(identity, preferencias=preferences, usuario="QA")
    with closing(manager._connect()) as con:
        assert delivery.entregar_pendientes(con, Mock()) == 0


def test_resend_rejects_a_different_central_identity_without_enqueuing(manager):
    identity = manager.guardar_atencion(
        patient("PACIENTE DEMO"), "GINECOLOGIA", turno_cfg=manager.test_shift
    )
    preferences = {
        delivery.PREFERENCIA: delivery.SOLO_ENVIAR,
        delivery.PREFERENCIA_ENVIO: True,
    }
    with pytest.raises(ValueError, match="identidad"):
        manager.reenviar_a_ginecologia(
            identity, preferencias=preferences, global_attention_id="another-attention"
        )
    with closing(manager._connect()) as con:
        assert (
            con.execute(
                "SELECT sobre FROM gineco_envio WHERE visita=?", (identity,)
            ).fetchone()[0]
            is None
        )


def test_history_resend_binds_the_selected_row_to_its_central_identity():
    form, tree = Mock(), Mock()
    form.app_settings = {}
    form._exigir_permiso.return_value = True
    tree.selection.return_value = ("selected",)
    rows = {
        "selected": {"id": 17, "global_attention_id": "selected-central-attention"},
        "another": {"id": 17, "global_attention_id": "another-central-attention"},
    }
    admission.App.reenviar_ginecologia_seleccionada(form, tree, rows)
    form._ejecutar_en_segundo_plano.call_args.args[1]()
    assert (
        form.db.reenviar_a_ginecologia.call_args.kwargs["global_attention_id"]
        == "selected-central-attention"
    )
    tree.item.assert_not_called()


def test_history_resend_ignores_placeholder_rows():
    form, tree = Mock(), Mock()
    form._exigir_permiso.return_value = True
    tree.selection.return_value = ("placeholder",)
    admission.App.reenviar_ginecologia_seleccionada(form, tree, {})
    form._ejecutar_en_segundo_plano.assert_not_called()


def test_resend_accepts_the_verified_central_identity(manager):
    identity = manager.guardar_atencion(
        patient("PACIENTE DEMO"), "GINECOLOGIA", turno_cfg=manager.test_shift
    )
    with closing(manager._connect()) as con, con:
        columns = {row[1] for row in con.execute("PRAGMA table_info(atenciones)")}
        if "global_attention_id" not in columns:
            con.execute("ALTER TABLE atenciones ADD COLUMN global_attention_id TEXT")
        con.execute(
            "UPDATE atenciones SET global_attention_id=? WHERE id=?",
            ("selected-central-attention", identity),
        )
    assert manager.reenviar_a_ginecologia(
        identity,
        preferencias={
            delivery.PREFERENCIA: delivery.SOLO_ENVIAR,
            delivery.PREFERENCIA_ENVIO: True,
        },
        global_attention_id="selected-central-attention",
    )
    with closing(manager._connect()) as con:
        assert con.execute(
            "SELECT sobre FROM gineco_envio WHERE visita=?", (identity,)
        ).fetchone()[0]


@pytest.mark.parametrize("allowed", [False, True])
def test_resend_obeys_the_authenticated_write_guard(allowed):
    from admission_v15_adapter import _HybridDatabaseProxy

    database = Mock()
    runtime = SimpleNamespace(require_write=Mock())
    proxy = _HybridDatabaseProxy(database, runtime)
    if allowed:
        assert (
            proxy.reenviar_a_ginecologia(17, preferencias={})
            == database.reenviar_a_ginecologia.return_value
        )
        database.reenviar_a_ginecologia.assert_called_once_with(17, preferencias={})
    else:
        runtime.require_write.side_effect = PermissionError(
            "Sesión sin permiso de escritura"
        )
        with pytest.raises(PermissionError):
            proxy.reenviar_a_ginecologia(17, preferencias={})
        database.reenviar_a_ginecologia.assert_not_called()
    runtime.require_write.assert_called_once_with()
