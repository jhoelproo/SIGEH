from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import CALCULOS_QT as app
from tests.test_secondary_startup_bootstrap import _Connection


@pytest.mark.parametrize("stage", ["probe", "pool", "schema"])
def test_network_failure_keeps_its_recovery_path_in_every_startup_stage(
    monkeypatch, stage
):
    error = TimeoutError("timeout expired")
    monkeypatch.setattr(app, "write_main_app_log", Mock())
    monkeypatch.setattr(
        app, "resolve_database_url", lambda: "postgresql://qa@127.0.0.1/qa"
    )
    monkeypatch.setattr(
        app,
        "probe_database_connection",
        Mock(side_effect=error if stage == "probe" else None),
    )
    monkeypatch.setattr(
        app, "init_pool", Mock(side_effect=error if stage == "pool" else None)
    )
    monkeypatch.setattr(app, "db_connect", lambda: _Connection())
    monkeypatch.setattr(
        app,
        "inspect_database_schema_compatibility",
        Mock(side_effect=error if stage == "schema" else None),
    )
    monkeypatch.setattr(app, "reset_database_pool", Mock())
    failures = []
    worker = app.ApplicationBootstrapWorker()
    worker.failed.connect(failures.append)
    worker.run()
    assert len(failures) == 1
    assert failures[0]["code"] == "DB-PROD-001"
    assert failures[0]["retryable"] is True
    app.reset_database_pool.assert_called_once()


@pytest.mark.parametrize(
    "code,cached,accepted,expected",
    [
        ("DB-PROD-001", True, False, "offline"),
        ("DB-PROD-001", False, True, "retry"),
        ("DB-PROD-001", False, False, "close"),
        ("DB-PROD-002", True, True, "retry"),
        ("DB-PROD-002", True, False, "close"),
    ],
)
def test_recovery_respects_authorized_cache_and_explicit_close(
    monkeypatch, code, cached, accepted, expected
):
    monkeypatch.setattr(app, "_local_device_identity", lambda: ("PC-QA", "QA"))
    cache = Mock()
    cache.list_valid_usernames.return_value = ["QA"] if cached else []
    monkeypatch.setattr(app, "_OFFLINE_AUTH_CACHE", cache)
    monkeypatch.setattr(app, "write_runtime_log", Mock())
    prompt = Mock(return_value=accepted)
    monkeypatch.setattr(app, "request_database_retry", prompt)
    failure = {"code": code, "reason": "timeout", "retryable": code == "DB-PROD-001"}
    assert app._bootstrap_recovery_action(failure, 1) == expected
    if expected == "offline":
        prompt.assert_not_called()
    else:
        assert prompt.call_args.kwargs["retry_after_ms"] == (
            1500 if code == "DB-PROD-001" else None
        )
    if code == "DB-PROD-002":
        cache.list_valid_usernames.assert_not_called()


def test_pool_reset_failure_keeps_the_original_network_error(monkeypatch):
    log = Mock()
    monkeypatch.setattr(app, "write_main_app_log", log)
    monkeypatch.setattr(
        app, "resolve_database_url", lambda: "postgresql://qa@127.0.0.1/qa"
    )
    monkeypatch.setattr(
        app, "probe_database_connection", Mock(side_effect=TimeoutError("timed out"))
    )
    monkeypatch.setattr(
        app, "reset_database_pool", Mock(side_effect=RuntimeError("already closed"))
    )
    failures = []
    worker = app.ApplicationBootstrapWorker()
    worker.failed.connect(failures.append)
    worker.run()
    assert failures[0]["code"] == "DB-PROD-001"
    assert failures[0]["exception_type"] == "TimeoutError"
    assert any(call.args[0] == "BOOT_POOL_RESET_FAILED" for call in log.call_args_list)


def test_cancelling_during_a_blocking_probe_never_triggers_reconnection(monkeypatch):
    state = {"cancelled": False}
    thread = Mock()
    thread.isInterruptionRequested.side_effect = lambda: state["cancelled"]
    monkeypatch.setattr(app.QThread, "currentThread", lambda: thread)
    monkeypatch.setattr(app, "write_main_app_log", Mock())
    monkeypatch.setattr(
        app, "resolve_database_url", lambda: "postgresql://qa@127.0.0.1/qa"
    )

    def interrupted_probe(*_args):
        state["cancelled"] = True
        raise TimeoutError("timed out")

    monkeypatch.setattr(app, "probe_database_connection", interrupted_probe)
    monkeypatch.setattr(app, "reset_database_pool", Mock())
    failures = []
    worker = app.ApplicationBootstrapWorker()
    worker.failed.connect(failures.append)
    worker.run()
    assert failures[0]["code"] == "DB-PROD-CANCELLED"
    assert failures[0]["retryable"] is False
    app.reset_database_pool.assert_not_called()


def test_explicit_bootstrap_cancellation_is_not_reported_as_an_outage(monkeypatch):
    monkeypatch.setattr(app, "write_main_app_log", Mock())
    monkeypatch.setattr(app, "reset_database_pool", Mock())
    failures = []
    worker = app.ApplicationBootstrapWorker()
    worker._check_cancelled = Mock(side_effect=app.BootstrapCancelled("User cancelled"))
    worker.failed.connect(failures.append)
    worker.run()
    assert failures[0]["code"] == "DB-PROD-CANCELLED"
    app.reset_database_pool.assert_not_called()


@pytest.fixture
def main_environment(monkeypatch):
    from PySide6.QtWidgets import QApplication

    qt = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        qt,
        "_global_gui_responsiveness_monitor",
        getattr(qt, "_global_gui_responsiveness_monitor", None),
        raising=False,
    )
    monkeypatch.setattr(app, "ICON_PATH", "")
    monkeypatch.setattr(app, "cleanup_old_updates", Mock())
    monkeypatch.setattr(
        app,
        "GuiResponsivenessMonitor",
        Mock(return_value=SimpleNamespace(max_observed_lag_ms=0.0)),
    )
    monkeypatch.setattr(app, "write_main_app_log", Mock())
    monkeypatch.setattr(app, "write_runtime_log", Mock())
    monkeypatch.setattr(app, "_local_device_identity", lambda: ("PC-QA", "QA"))
    cache = Mock()
    cache.list_valid_usernames.return_value = []
    monkeypatch.setattr(app, "_OFFLINE_AUTH_CACHE", cache)
    controller = Mock()
    controller.run.return_value = 0
    monkeypatch.setattr(app, "AppController", Mock(return_value=controller))
    monkeypatch.setattr(app, "CENTRAL_OFFLINE_BOOT", False)
    monkeypatch.setattr(app, "BOOTSTRAP_OPERATIONAL_SNAPSHOT", {})
    monkeypatch.setattr(app, "BOOTSTRAP_LOGIN_USERNAMES", [])
    return qt, controller, cache


def test_main_retries_network_failure_and_then_reaches_login(
    main_environment, monkeypatch
):
    success = app.ApplicationBootstrapResult(
        True, "ALREADY_COMPATIBLE", {}, login_usernames=("QA",)
    )
    failure = {
        "code": "DB-PROD-001",
        "stage": "DB_POOL_READY",
        "reason": "timeout",
        "retryable": True,
    }
    runner = Mock(side_effect=[(None, failure), (success, None)])
    monkeypatch.setattr(app, "run_application_bootstrap", runner)
    prompt = Mock(return_value=True)
    monkeypatch.setattr(app, "request_database_retry", prompt)
    assert app.main() == 0
    assert runner.call_count == 2
    assert prompt.call_args.kwargs["retry_after_ms"] == 1500
    main_environment[1].run.assert_called_once()


@pytest.mark.parametrize(
    "cached,code,result",
    [
        (True, "DB-PROD-001", 0),
        (False, "DB-PROD-001", 1),
        (True, "DB-PROD-002", 1),
        (False, "DB-PROD-CANCELLED", 0),
    ],
)
def test_main_never_opens_unauthorized_offline_access(
    main_environment, monkeypatch, cached, code, result
):
    main_environment[2].list_valid_usernames.return_value = ["QA"] if cached else []
    failure = {
        "code": code,
        "stage": "DB_SCHEMA_CHECK",
        "reason": "initialization",
        "retryable": False,
    }
    monkeypatch.setattr(
        app, "run_application_bootstrap", Mock(return_value=(None, failure))
    )
    prompt = Mock(return_value=False)
    monkeypatch.setattr(app, "request_database_retry", prompt)
    assert app.main() == result
    assert main_environment[1].run.call_count == int(cached and code == "DB-PROD-001")
    if code == "DB-PROD-CANCELLED":
        prompt.assert_not_called()


def test_real_retry_dialog_recovers_after_a_failed_bootstrap_dialog(
    main_environment, monkeypatch
):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    import startup_connection_recovery as policy

    monkeypatch.setattr(policy, "_RETRY_DELAYS_MS", (1, 2))
    failure = {
        "code": "DB-PROD-001",
        "stage": "DB_POOL_READY",
        "reason": "timeout",
        "retryable": True,
        "exception_type": "TimeoutError",
    }
    attempts = []

    def run_bootstrap():
        attempts.append(True)
        if len(attempts) == 1:
            dialog = app.ApplicationBootstrapDialog()
            QTimer.singleShot(0, lambda: dialog.fail_bootstrap(failure))
            dialog.exec()
            return None, dialog.failure_payload
        return app.ApplicationBootstrapResult(True, "ALREADY_COMPATIBLE", {}), None

    monkeypatch.setattr(app, "run_application_bootstrap", run_bootstrap)
    fired = []

    def timeout():
        fired.append(True)
        for widget in main_environment[0].topLevelWidgets():
            if isinstance(widget, QMessageBox):
                widget.reject()

    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(timeout)
    watchdog.start(3000)
    try:
        assert app.main() == 0
    finally:
        watchdog.stop()
    assert not fired
    assert len(attempts) == 2


@pytest.mark.parametrize("automatic", [False, True])
def test_real_connection_dialog_allows_explicit_close_or_auto_retry(
    main_environment, automatic
):
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QMessageBox
    from pathlib import Path

    original_font = main_environment[0].font()
    assert QFontDatabase.addApplicationFont("C:/Windows/Fonts/segoeui.ttf") >= 0
    main_environment[0].setFont(QFont("Segoe UI", 10))
    dialogs = []

    close_timer = QTimer()

    def close_dialog():
        for widget in main_environment[0].topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                path = Path("output/v1317-startup-recovery-dialog.png")
                path.parent.mkdir(exist_ok=True)
                dialogs.append((widget.text(), widget.grab().save(str(path))))
                button = next(
                    button for button in widget.buttons() if button.text() == "Cerrar"
                )
                button.click()

    close_timer.timeout.connect(close_dialog)
    close_timer.start(100 if automatic else 1)
    try:
        result = app.request_database_retry(
            None, failure={"reason": "timeout"}, retry_after_ms=1 if automatic else None
        )
    finally:
        close_timer.stop()
        main_environment[0].setFont(original_font)
    assert result is automatic
    if not automatic:
        assert len(dialogs) == 1 and dialogs[0][1]
        assert "no respondió a tiempo" in dialogs[0][0]
