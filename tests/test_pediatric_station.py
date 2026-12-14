"""A Pediatrics station from sign-in to the next day's cut."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from PySide6.QtWidgets import QApplication
import pytest

import ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 as v15
import CALCULOS_QT as app
from admission_v15_adapter import AdmissionV15EventBus, AdmissionV15Factory
import service_area
from tests import test_pediatric_area_postgres as area

server = area.server
central = area.central
clean = area.clean

USER = {
    "id": 7,
    "username": "pediatra",
    "full_name": "Facturación Pediatría",
    "role": service_area.ROLE_PEDIATRICS,
    "is_active": 1,
}


@pytest.fixture
def morning(monkeypatch):
    """Registration hours, whatever the time of the machine running this."""
    monkeypatch.setattr(service_area, "PEDIATRIC_OPENS", datetime.min.time())
    monkeypatch.setattr(service_area, "PEDIATRIC_CLOSES", datetime.max.time())


@pytest.fixture
def station(central, tmp_path, monkeypatch, morning):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    application = QApplication.instance() or QApplication([])
    monkeypatch.setattr(v15, "TURNOS_CFG", str(tmp_path / "turnos_config.json"))
    monkeypatch.setattr(v15, "EXCEL_PATH", str(tmp_path / "turno.xlsx"))
    monkeypatch.setattr(v15, "app_data_path", lambda name: str(tmp_path / name))
    service_area.use_session_area(service_area.PEDIATRICS)
    host = SimpleNamespace(
        connection_factory=central,
        prepare_central_schema=lambda: "READY",
        user=dict(USER),
        session_id=str(uuid4()),
        device_id="PC-PEDIATRIA",
        device_name="Pediatría",
        current_shift={},
        configuration={"central_schema_ready": True},
        logger=None,
        event_bus=AdmissionV15EventBus(),
    )
    widget = AdmissionV15Factory(
        host,
        session_checker=lambda: True,
        users_provider=list,
        credential_verifier=lambda *_: None,
    ).create_widget(None)
    try:
        yield widget.admission
    finally:
        widget.admission.db._runtime.shutdown()
        widget.close()
        application.processEvents()


def sync(station):
    """One timer cycle: the coordinator mirrors a new turn and tries again."""
    runtime = station.db._runtime
    state = runtime.synchronize()
    if state.get("local_mirror_pending"):
        runtime.apply_operational_mirror_to_v15()
        state = runtime.synchronize()
    return state


def patient(**changes):
    return {
        "Fecha": datetime.now().strftime("%d/%m/%Y"),
        "Hora": "09:00 AM",
        "Nombre": "NIÑO SINTETICO",
        "Sexo": "Masculino",
        "Edad_num": 4,
        "Unidad": "Años",
        "Cédula": "",
        "Teléfono": "8095550101",
        "Dirección": "",
        "Nacionalidad": "DOMINICANA",
        "Aseguradora (ARS)": "SIN SEGURO",
        "NSS": "",
        "TipoAtencion": "EMERGENCIA",
        **changes,
    }


def test_the_station_opens_its_turn_admits_and_counts_both(station, central):
    runtime = station.db._runtime
    state = sync(station)
    assert (state["role"], state["writable"]) == ("PRIMARY", True)
    with service_area.area_scope(service_area.GENERAL), central() as con:
        general = area.admit(con, 50, at=area.now(), specialty="PEDIATRIA")
        area.admit(con, 51, at=area.now(), specialty="GENERAL")
        assert not con.execute(
            "SELECT 1 FROM admission_operational_sessions"
        ).fetchone()
    attention = station.db.guardar_atencion(
        patient(), "GENERAL", station._generation_turn_config()
    )
    sync(station)
    sync(station)
    assert runtime.store.pending_count() == 0
    with central() as con:
        rows = area.copies(con)
    assert len(rows) == 2 and general in rows
    own = next(row for key, row in rows.items() if key != general)
    assert own["specialty"].upper().startswith("PED") and not own["mirrored"]
    assert own["turn_id"] == rows[general]["turn_id"]
    summary = station.db.refresh_turn_summary()
    assert (summary["PEDIATRIA"], summary["GENERAL"]) == (2, 0)

    local = runtime.store.local_attention_ids([general])
    copy_id = next(iter(local.values()))
    assert station.db.atencion_es_de_general(copy_id)
    assert not station.db.atencion_es_de_general(attention)
    with pytest.raises(ValueError, match="sistema general"):
        station.db.actualizar_atencion_especifica(
            copy_id, patient(Hoja="PEDIATRIA"), motivo="prueba de edición"
        )
    with service_area.area_scope(service_area.GENERAL), central() as con:
        count = con.execute("SELECT COUNT(*) FROM admission_attention_projection")
        assert count.fetchone()[0] == 2


def test_the_first_cycle_after_eight_opens_the_next_day(station, central):
    yesterday = area.day_start() - timedelta(hours=3)
    with central() as con:
        previous = area.open_turn(con, yesterday)
    state = sync(station)
    assert state["writable"]
    assert int(state["turn_id"]) != previous
    with central() as con:
        closed = con.execute("SELECT turn_id FROM billing_close_snapshots").fetchall()
        assert [row[0] for row in closed] == [previous]


def test_pediatrics_only_takes_its_ages_and_its_hours(station, monkeypatch):
    sync(station)
    turn = station._generation_turn_config()
    station.db.guardar_atencion(patient(Edad_num=15), "PEDIATRIA", turn)
    for age in (16, 40):
        with pytest.raises(ValueError, match="General"):
            station.db.guardar_atencion(patient(Edad_num=age), "PEDIATRIA", turn)
    monkeypatch.setattr(service_area, "PEDIATRIC_CLOSES", datetime.min.time())
    with pytest.raises(ValueError, match="5:00 p. m."):
        station.db.guardar_atencion(patient(), "PEDIATRIA", turn)


def test_the_form_has_no_general_options(station, monkeypatch):
    warnings = []
    monkeypatch.setattr(
        v15.messagebox, "showwarning", lambda title, text, **_: warnings.append(text)
    )
    station.var_sexo.set("Femenino")
    station.var_embarazada.set(True)
    assert station.determinar_hoja() == "PEDIATRIA"
    assert not station.check_embarazada.winfo_ismapped()
    assert not station.check_urgencia.isVisibleTo(station.frame)
    station.entry_nombre.insert(0, "PACIENTE SINTETICA")
    station.entry_telefono.insert(0, "8095550101")
    station.entry_edad.insert(0, "16")
    assert station._validar_campos_o_alertar() is None
    assert warnings == [service_area.AGE_IS_GENERAL]
    station.entry_edad.delete(0, "end")
    station.entry_edad.insert(0, "15")
    station.entry_ars.insert(0, "SIN SEGURO")
    monkeypatch.setattr(v15.messagebox, "askyesno", lambda *a, **k: True)
    data, sheet = station._validar_campos_o_alertar()
    assert (sheet, data["TipoAtencion"]) == ("PEDIATRIA", "EMERGENCIA")


def test_nobody_changes_the_turn_by_hand(station):
    from admission_hybrid import can_change_admission_turn

    sync(station)
    assert not can_change_admission_turn(USER, station.db._runtime.state())


def test_the_role_means_nothing_in_the_general_system():
    from admission_hybrid import user_can_operate_admission

    assert not user_can_operate_admission(USER)
    with service_area.area_scope(service_area.PEDIATRICS):
        assert user_can_operate_admission(USER)
    assert app.user_has_permission(USER, app.PERMISSION_EDIT_PENDING)
    assert not app.user_has_permission(USER, app.PERMISSION_VALIDATE_RECEIPT)
