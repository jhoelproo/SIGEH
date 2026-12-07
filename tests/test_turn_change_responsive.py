"""Shift change: the screen keeps responding and the button never stays dead."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

import ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 as v15_module
from ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 import App
from admission_handoff_ui import HandoffSubmission
from admission_v15_adapter import load_v15_application_module
from gui_blocking_work import run_without_freezing
from tests.test_turn_operation_dialog import dialog_callback

SLOW_SECONDS = 0.5
TICK_MS = 20


@pytest.fixture
def qt_app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


class Heartbeat:
    """Counts GUI timer ticks; a frozen GUI thread produces none."""

    def __init__(self):
        self.ticks = 0
        self.timer = QTimer()
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self):
        self.ticks += 1

    def stop(self):
        self.timer.stop()
        return self.ticks


def slow(value=None, error=None):
    def run(*_args, **_kwargs):
        time.sleep(SLOW_SECONDS)
        if error is not None:
            raise error
        return value

    return run


# Ticks expected while one slow step runs; generous for loaded CI machines.
MIN_TICKS_PER_STEP = 5


def test_blocking_work_keeps_the_event_loop_running(qt_app):
    beat = Heartbeat()
    threads = []

    def work():
        threads.append(threading.current_thread())
        time.sleep(SLOW_SECONDS)
        return 42

    assert run_without_freezing(None, "Procesando…", work) == 42
    assert beat.stop() >= MIN_TICKS_PER_STEP
    assert threads[0] is not threading.main_thread()


def test_blocking_work_reraises_the_original_error(qt_app):
    error = PermissionError("respaldo bloqueado")
    with pytest.raises(PermissionError) as raised:
        run_without_freezing(None, "Procesando…", slow(error=error))
    assert raised.value is error


def test_progress_window_blocks_input_and_cannot_be_dismissed(qt_app):
    seen = {}

    def inspect_dialog():
        dialogs = [
            widget
            for widget in QApplication.topLevelWidgets()
            if widget.objectName() == "SigehBlockingWorkDialog" and widget.isVisible()
        ]
        seen["count"] = len(dialogs)
        if dialogs:
            dialog = dialogs[0]
            seen["modal"] = dialog.windowModality()
            dialog.reject()
            dialog.close()
            seen["still_visible"] = dialog.isVisible()

    QTimer.singleShot(int(SLOW_SECONDS * 500), inspect_dialog)
    run_without_freezing(None, "Aplicando cambio…", slow("ok"))
    qt_app.processEvents()

    from PySide6.QtCore import Qt

    assert seen == {
        "count": 1,
        "modal": Qt.ApplicationModal,
        "still_visible": True,
    }
    assert not [
        widget
        for widget in QApplication.topLevelWidgets()
        if widget.objectName() == "SigehBlockingWorkDialog" and widget.isVisible()
    ]


def test_quick_work_shows_no_progress_window(qt_app):
    shown = []
    QTimer.singleShot(0, lambda: shown.extend(
        w for w in QApplication.topLevelWidgets()
        if w.objectName() == "SigehBlockingWorkDialog" and w.isVisible()
    ))
    assert run_without_freezing(None, "Procesando…", lambda: "rápido") == "rápido"
    qt_app.processEvents()
    assert shown == []


def test_work_started_off_the_gui_thread_runs_inline(qt_app):
    result = {}

    def background():
        result["thread"] = run_without_freezing(
            None, "x", lambda: threading.current_thread()
        )
        result["caller"] = threading.current_thread()

    worker = threading.Thread(target=background)
    worker.start()
    worker.join()
    assert result["thread"] is result["caller"]


def _turn_change_callback(v15, db):
    from admission_sheet_state import ConfirmedTurnConfig

    now = datetime(2026, 9, 6, 20, 1)
    window = Mock(
        db=db,
        session_context=SimpleNamespace(
            role="auxiliar",
            display_name="REPRESENTANTE NUEVO",
            username="new",
            session_id="new-session",
        ),
        _generation_turn_config=Mock(
            return_value=ConfirmedTurnConfig(
                representante="REPRESENTANTE NUEVO",
                turno_codigo="8AM_8PM",
                fecha_base=now.date(),
                inicio_real_dt=now,
                turn_id=8,
            )
        ),
    )
    return dialog_callback(
        v15,
        self=window,
        win=Mock(),
        fecha_base=now.date(),
        combo_turno=Mock(get=Mock(return_value="8AM_8PM")),
        normalizar_turno_desde_combo=lambda value: value,
        administrative_var=Mock(get=Mock(return_value=False)),
        datetime=Mock(now=Mock(return_value=now)),
        cargar_turno_config=Mock(return_value={"turn_id": 7}),
        capture_outgoing_turn_context=Mock(return_value={}),
        bind_outgoing_turn_transition=Mock(return_value={}),
        guardar_turno_config=Mock(return_value=True),
        guardar_representante_catalogo=Mock(),
        enqueue_excel_export_job=Mock(),
        enqueue_turn_excel_delivery=Mock(),
        schedule_turn_closure_post_commit=Mock(),
        messagebox=Mock(),
        APP_LOG=Mock(),
    )


def _slow_turn_database(handoff):
    runtime = SimpleNamespace(
        state=lambda: {"active_username": "REPRESENTANTE ANTERIOR"},
        is_primary_shift_handover=lambda: True,
    )
    return Mock(
        _runtime=runtime,
        backup_manager=Mock(create=Mock(side_effect=slow("backup-folder"))),
        perform_explicit_turn_handoff=Mock(side_effect=handoff),
        cerrar_turno_existente=Mock(side_effect=slow(True)),
        obtener_o_crear_turno=Mock(side_effect=slow(18)),
    )


def test_screen_keeps_responding_during_backup_handoff_and_closure(qt_app):
    v15 = load_v15_application_module()
    transition = SimpleNamespace(
        committed=True,
        operational_session=SimpleNamespace(turn_id=8),
        transition_id="synthetic-transition",
        old_turn_id=7,
    )
    db = _slow_turn_database(slow(transition))
    callback = _turn_change_callback(v15, db)

    beat = Heartbeat()
    assert callback() is True
    ticks = beat.stop()

    db.backup_manager.create.assert_called_once()
    db.perform_explicit_turn_handoff.assert_called_once()
    db.cerrar_turno_existente.assert_called_once()
    db.obtener_o_crear_turno.assert_called_once()
    # Four slow steps; the old code produced zero ticks until all finished.
    assert ticks >= 4 * MIN_TICKS_PER_STEP


def test_uncommitted_handoff_error_still_reaches_the_dialog(qt_app):
    v15 = load_v15_application_module()
    db = _slow_turn_database(slow(error=ConnectionError("servidor central caído")))
    callback = _turn_change_callback(v15, db)

    with pytest.raises(ConnectionError, match="servidor central caído"):
        callback()
    db.cerrar_turno_existente.assert_not_called()


@pytest.mark.parametrize("printed", [True, False])
def test_turn_report_prints_in_the_worker_not_on_the_gui_thread(
    monkeypatch, tmp_path, printed
):
    from tests.test_turn_excel_post_commit import _ImmediatePostCommitApp, _v15_module

    v15 = _v15_module()
    monkeypatch.setattr(v15, "EXCEL_PRINT_QUEUE_PATH", str(tmp_path / "q.sqlite3"))
    context = v15.OutgoingTurnContext(
        operational_source_id="source-old",
        turn_id=410,
        generation=17,
        operational_revision=29,
        representative_id="user-old",
        representative_display_name="REPRESENTANTE ANTERIOR",
        started_at=datetime(2026, 9, 2, 8),
        closed_at=datetime(2026, 9, 3, 8),
        turn_code="8AM_8AM",
        base_date=datetime(2026, 9, 2).date(),
        transition_id="99999999-9999-4999-8999-999999999999",
        new_turn_id=411,
        new_representative_id="user-new",
    )
    files = v15.TurnClosureReportFiles(
        pdf_path="C:/reports/old.pdf",
        excel_path="C:/reports/old.xlsx",
        patient_count=2,
        dataset_revision="revision-1",
        pdf_generated=True,
        excel_generated=True,
    )
    monkeypatch.setattr(
        v15,
        "build_turn_closure_report_snapshot",
        lambda *_args: SimpleNamespace(patient_count=2, dataset_revision="r1"),
    )
    monkeypatch.setattr(
        v15, "generate_turn_closure_report_files", lambda *_a, **_k: files
    )
    monkeypatch.setattr(v15, "abrir_pdf", lambda *_a, **_k: True)
    monkeypatch.setattr(v15, "abrir_excel_generado", lambda *_a, **_k: True)
    print_threads = []
    monkeypatch.setattr(
        v15,
        "imprimir_pdf",
        lambda *_a, **_k: print_threads.append(threading.current_thread()) or printed,
    )
    current = _ImmediatePostCommitApp(v15)
    current.app_settings["print_auto_excel_turno"] = False
    captured = {}
    current._ejecutar_en_segundo_plano = (
        lambda _message, operation, al_terminar=None, al_error=None: captured.update(
            operation=operation, finish=al_terminar
        )
    )

    v15.App._run_turn_post_commit_effects(current, context)
    worker = threading.Thread(
        target=lambda: captured.update(result=captured["operation"]())
    )
    worker.start()
    worker.join()
    captured["finish"](captured["result"])

    assert print_threads == [worker]
    assert current.statuses[-1][1] == ("ok" if printed else "warning")


def test_secondary_snapshot_reenables_turn_button_and_explains(monkeypatch):
    app = object.__new__(App)
    app._turn_change_in_progress = True
    app._turn_change_committing = False
    app.root = object()
    app._snapshot_operacional_integrado = lambda: {"role": "SECONDARY"}
    app.apply_operational_snapshot = Mock()
    app._set_turn_change_controls_enabled = Mock()
    warning = Mock()
    monkeypatch.setattr(v15_module.messagebox, "showwarning", warning)

    App._dialogo_turno(app)

    assert app._turn_change_in_progress is False
    app._set_turn_change_controls_enabled.assert_called_once_with(True)
    assert "SECUNDARIA" in warning.call_args.args[1]


def _request_app(monkeypatch, *, dialog):
    app = object.__new__(App)
    app._turn_change_in_progress = True
    app._turn_change_committing = False
    app.root = object()
    app.turno_win = dialog
    app.can_change_admission_turn = lambda **_kwargs: (True, "ALLOWED", "")
    app._set_turn_change_controls_enabled = Mock()
    app._dialogo_turno = Mock()
    monkeypatch.setattr(
        v15_module.messagebox, "askyesno", lambda *_args, **_kwargs: True
    )
    return app


def test_stale_in_progress_flag_no_longer_blocks_the_turn_change(monkeypatch):
    app = _request_app(monkeypatch, dialog=None)

    assert App.request_change_admission_turn(app) == "break"

    app._dialogo_turno.assert_called_once()
    assert app._turn_change_in_progress is True


def test_open_turn_dialog_is_focused_instead_of_opening_another(monkeypatch):
    dialog = Mock(winfo_exists=Mock(return_value=True))
    app = _request_app(monkeypatch, dialog=dialog)

    assert App.request_change_admission_turn(app) == "break"

    app._dialogo_turno.assert_not_called()
    dialog.deiconify.assert_called_once()


def test_closing_dialog_mid_commit_defers_the_release():
    v15 = load_v15_application_module()
    submission = HandoffSubmission(active=True)
    owner = SimpleNamespace(
        _turn_change_in_progress=True,
        _turn_change_committing=True,
        _set_turn_change_controls_enabled=Mock(),
    )
    release = dialog_callback(
        v15, "release_turn_action", aplicando=submission, self=owner, win=Mock()
    )

    release()
    assert owner._turn_change_in_progress is True
    assert owner._turn_change_committing is True
    owner._set_turn_change_controls_enabled.assert_not_called()

    submission.finish()
    release()
    assert owner._turn_change_in_progress is False
    owner._set_turn_change_controls_enabled.assert_called_once_with(True)


def test_commit_ending_after_dialog_closed_releases_button_and_reports_error():
    v15 = load_v15_application_module()
    owner = SimpleNamespace(
        can_change_admission_turn=lambda **_kwargs: (True, "ALLOWED", ""),
        _turn_change_in_progress=True,
        _turn_change_committing=False,
        _set_turn_change_controls_enabled=Mock(),
        root="ROOT",
    )
    messages = Mock()
    callback = dialog_callback(
        v15,
        "aplicar_una_vez",
        self=owner,
        win=Mock(winfo_exists=Mock(return_value=False)),
        aplicar_btn=Mock(),
        aviso_var=Mock(),
        _aplicar_cambio=Mock(side_effect=RuntimeError("sin conexión")),
        messagebox=messages,
        APP_LOG=Mock(),
    )

    callback()

    assert owner._turn_change_in_progress is False
    assert owner._turn_change_committing is False
    owner._set_turn_change_controls_enabled.assert_called_once_with(True)
    assert messages.showerror.call_args.kwargs["parent"] == "ROOT"
