"""Shift summary panel never stays on "Cargando" forever (UX phase 1).

Synthetic admission widget; no database.
"""

from __future__ import annotations

import pytest

from tests.test_admission_initial_layout_20260822 import _build_admission_widget

VALID = {
    "total": 3, "sin_seguro": 1, "GENERAL": 2, "PEDIATRIA": 1,
    "GINECOLOGIA": 0, "URGENCIAS": 0, "CONSULTAS": 0, "_status": "OK",
}


@pytest.fixture
def admission(tmp_path, monkeypatch):
    _app, shell, _stack, _billing, widget = _build_admission_widget(tmp_path, monkeypatch)
    try:
        yield widget.admission
    finally:
        shell.close()


def panel(form):
    return form.turno_total_var.get(), form.turno_resumen_var.get()


def invalid(code):
    return {"_status": "INVALID_REFRESH", "_error_code": code}


def test_without_an_active_turn_the_panel_says_how_to_start_one(admission):
    admission.current_shift_context = {}
    admission.apply_turn_summary(invalid("INVALID_DATASET_STATE"))
    total, text = panel(admission)
    assert total == "Total atenciones: —"
    assert "Sin turno activo" in text and "Cambiar Turno" in text


def test_with_a_turn_a_failed_refresh_explains_it_will_retry(admission):
    admission.current_shift_context = {"operational_session_id": "s-1", "turn_code": "8AM_8PM"}
    admission.mostrar_resumen_turno_no_disponible("DB_TIMEOUT")
    assert "Se reintentará" in panel(admission)[1]


def test_initial_not_loaded_state_keeps_the_loading_text(admission):
    admission.turno_resumen_var.set("Cargando resumen…")
    admission.apply_turn_summary(invalid("SUMMARY_NOT_LOADED"))
    assert panel(admission)[1] == "Cargando resumen…"


def test_a_failed_refresh_never_blanks_valid_numbers(admission):
    admission.apply_turn_summary(VALID)
    shown = panel(admission)
    assert shown[0] == "Total atenciones: 3"
    admission.current_shift_context = {}
    admission.apply_turn_summary(invalid("INVALID_DATASET_STATE"))
    admission.mostrar_resumen_turno_no_disponible("DB_TIMEOUT")
    assert panel(admission) == shown


def test_adapter_reports_discarded_and_failed_refreshes():
    from types import SimpleNamespace

    from admission_v15_adapter import _V15BackgroundRefreshCoordinator as Coordinator

    calls = []
    fake = SimpleNamespace(
        admission=SimpleNamespace(mostrar_resumen_turno_no_disponible=calls.append),
        _summary_pending=False,
        _summary_busy=True,
        _summary_reason="test",
        _summary_started_at=0.0,
    )
    fake._show_summary_unavailable = lambda code: Coordinator._show_summary_unavailable(fake, code)
    assert Coordinator._discard_invalid_summary(fake, invalid("INVALID_DATASET_STATE"), None)
    Coordinator._summary_failed(fake, "DB_TIMEOUT")
    assert calls == ["INVALID_DATASET_STATE", "DB_TIMEOUT"]
