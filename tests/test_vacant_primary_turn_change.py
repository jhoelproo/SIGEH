"""The incoming operator can change the turn after the outgoing one logs out."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from admission_hybrid import AdmissionWriteBlocked, StationRole
from admission_v15_adapter import _HybridAdmissionRuntime, load_v15_application_module
from tests.test_operational_primary_transition import _configured_primary, _service

INCOMING = {"id": 9, "username": "entrante", "role": "auxiliar"}


def _station(service, user, device, login):
    service.attach_device(
        login_username=user["username"],
        login_user_id=user["id"],
        login_role=user["role"],
        device_id=device,
        login_session_id=login,
    )


def _state(service, user, device, login):
    return service.resolve_operational_state(
        current_user=user, current_session_id=login, current_device_id=device
    )


def _after_logout(user=INCOMING, device="PC-A"):
    database, service = _service()
    _configured_primary(
        database, service, username="saliente", user_id=8, device_id="PC-A",
        login_session_id="LOGIN-A", turn_id=500,
    )
    assert service.release_login_session(device_id="PC-A", login_session_id="LOGIN-A")
    _station(service, user, device, "LOGIN-B")
    return database, service


@pytest.mark.parametrize("device", ["PC-A", "PC-B"])
def test_incoming_operator_takes_the_turn_after_the_outgoing_logs_out(device):
    database, service = _after_logout(device=device)
    state = _state(service, INCOMING, device, "LOGIN-B")

    # Logging in changed nothing; the station is only offered the change.
    assert database.session["primary_device_id"] == ""
    assert state.device_role is StationRole.SECONDARY
    assert state.primary_available and not state.write_allowed

    claimed = service.claim_available_primary(
        current_user=INCOMING, device_id=device, login_session_id="LOGIN-B"
    )
    assert claimed.primary_device_id == device
    assert (claimed.active_username, claimed.turn_id) == ("saliente", 500)

    state = _state(service, INCOMING, device, "LOGIN-B")
    assert state.device_role is StationRole.PRIMARY
    assert state.can_change_turn and not state.write_allowed
    assert not state.primary_available

    result = service.transition_primary_user(
        operational_session_id=claimed.operational_session_id,
        primary_device_id=device,
        new_login_session_id="LOGIN-B",
        new_user=INCOMING,
        new_turn_id=501,
        expected_generation=claimed.generation,
        expected_previous_turn_id=500,
    )
    assert result.committed
    assert result.operational_session.active_username == "entrante"
    assert _state(service, INCOMING, device, "LOGIN-B").write_allowed


def test_a_working_primary_is_neither_offered_nor_claimed():
    database, service = _service()
    _configured_primary(
        database, service, username="saliente", user_id=8, device_id="PC-A",
        login_session_id="LOGIN-A", turn_id=500,
    )
    _station(service, INCOMING, "PC-B", "LOGIN-B")

    assert not _state(service, INCOMING, "PC-B", "LOGIN-B").primary_available
    with pytest.raises(AdmissionWriteBlocked, match="Otra estación"):
        service.claim_available_primary(
            current_user=INCOMING, device_id="PC-B", login_session_id="LOGIN-B"
        )
    assert database.session["primary_device_id"] == "PC-A"


def test_a_silent_primary_is_offered():
    database, service = _service()
    _configured_primary(
        database, service, username="saliente", user_id=8, device_id="PC-A",
        login_session_id="LOGIN-A", turn_id=500,
    )
    _station(service, INCOMING, "PC-B", "LOGIN-B")
    database.session["primary_idle"] = True
    assert _state(service, INCOMING, "PC-B", "LOGIN-B").primary_available


def test_only_the_first_station_claims_the_role():
    database, service = _after_logout(device="PC-B")
    other = {"id": 10, "username": "otro", "role": "auxiliar"}
    _station(service, other, "PC-C", "LOGIN-C")
    service.claim_available_primary(
        current_user=INCOMING, device_id="PC-B", login_session_id="LOGIN-B"
    )
    with pytest.raises(AdmissionWriteBlocked):
        service.claim_available_primary(
            current_user=other, device_id="PC-C", login_session_id="LOGIN-C"
        )
    assert database.session["primary_device_id"] == "PC-B"


def test_audit_and_stale_logins_cannot_claim():
    _database, service = _after_logout()
    audit = {"id": 12, "username": "auditor", "role": "facturador de auditoria"}
    with pytest.raises(AdmissionWriteBlocked, match="rol"):
        service.claim_available_primary(
            current_user=audit, device_id="PC-A", login_session_id="LOGIN-B"
        )
    with pytest.raises(AdmissionWriteBlocked, match="ya no está conectada"):
        service.claim_available_primary(
            current_user=INCOMING, device_id="PC-A", login_session_id="LOGIN-OLD"
        )


def _runtime(service, device="PC-A"):
    runtime = _HybridAdmissionRuntime(
        SimpleNamespace(
            user=INCOMING, device_id=device, session_id="LOGIN-B",
            device_name="PC", current_shift={}, logger=Mock(),
            connection_factory=Mock(),
        )
    )
    runtime.session_service = service
    runtime._refresh_authoritative_state(reason="test")
    return runtime


def _window(runtime):
    v15 = load_v15_application_module()
    app = object.__new__(v15.App)
    app._turn_change_in_progress = app._turn_change_committing = False
    app.root = None
    app.db = SimpleNamespace(_runtime=runtime)
    app._set_turn_change_controls_enabled = Mock()
    app.apply_operational_snapshot = Mock()
    app._dialogo_turno = Mock()
    return v15, app


def test_pressing_the_button_claims_the_role_and_opens_the_dialog(monkeypatch):
    database, service = _after_logout()
    runtime = _runtime(service)
    v15, app = _window(runtime)
    asked = Mock(return_value=False)
    monkeypatch.setattr(v15.messagebox, "askyesno", asked)

    assert app.can_change_admission_turn()[:2] == (True, "PRIMARY_AVAILABLE")
    app.request_change_admission_turn()
    assert database.session["primary_device_id"] == ""
    app._dialogo_turno.assert_not_called()

    asked.return_value = True
    app.request_change_admission_turn()
    assert "pasará a ser la principal" in asked.call_args.args[1]
    assert database.session["primary_device_id"] == "PC-A"
    assert app.apply_operational_snapshot.call_args.args[0]["role"] == "PRIMARY"
    assert runtime.is_primary_shift_handover()
    assert runtime.require_primary_turn_change().allowed
    app._dialogo_turno.assert_called_once()


def test_losing_the_race_explains_and_releases_the_button(monkeypatch):
    database, service = _after_logout(device="PC-B")
    runtime = _runtime(service, "PC-B")
    v15, app = _window(runtime)
    warning = Mock()
    monkeypatch.setattr(v15.messagebox, "askyesno", lambda *_a, **_k: True)
    monkeypatch.setattr(v15.messagebox, "showwarning", warning)
    owner = {"id": 8, "username": "saliente", "role": "auxiliar"}
    _station(service, owner, "PC-A", "LOGIN-A2")

    app.request_change_admission_turn()

    assert database.session["primary_device_id"] == "PC-A"
    assert "Otra estación" in warning.call_args.args[1]
    assert app._turn_change_in_progress is False
    app._dialogo_turno.assert_not_called()


def test_disabled_button_explains_itself():
    database, service = _service()
    _configured_primary(
        database, service, username="saliente", user_id=8, device_id="PC-A",
        login_session_id="LOGIN-A", turn_id=500,
    )
    _station(service, INCOMING, "PC-B", "LOGIN-B")
    _v15, app = _window(_runtime(service, "PC-B"))
    app.boton_cambiar_turno = Mock()
    app.explain_turn_button(False)
    assert "estación principal" in app.boton_cambiar_turno.setToolTip.call_args.args[0]
    app.explain_turn_button(True)
    app.boton_cambiar_turno.setToolTip.assert_called_with("")
