import pytest
import test_billing_consistency_postgres as pg

import station_monitor as monitor
from station_metrics import Measurements

server = pg.server


def test_metrics_limit_and_failures():
    times = Measurements()
    assert times.snapshot() == {}
    for n in range(100):
        times.record("pdf", n)
    assert times.snapshot()["pdf"] == {"samples": 64, "p95": 96}
    with pytest.raises(ValueError):
        times.record("paciente", 5)
    with pytest.raises(ValueError):
        times.record("pdf", -1)


def test_heartbeat_is_throttled_and_optional(monkeypatch):
    calls = []

    def offline():
        calls.append(1)
        raise OSError

    worker = monitor.Reporter()
    for now in [0, 1, 119, 120, 121]:
        worker.publish(offline, lambda: ("id", "test"), 5, now=now)
    assert len(calls) == 2


def test_stations_postgres(server, monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    def connect():
        return pg.Connection(server)

    with connect() as db:
        db.execute(
            "CREATE TABLE active_sessions(device_id TEXT,device_name TEXT,last_seen TEXT)"
        )
        db.execute(
            "INSERT INTO active_sessions VALUES('old','OLD','2025-01-01 00:00:00')"
        )
    worker = monitor.Reporter()
    worker.publish(connect, lambda: ("id", "NEW"), 20, now=0)
    worker.publish(connect, lambda: ("id", "NEW"), 32, now=120)
    monitor.Reporter().publish(connect, lambda: ("id", "NEW"), 32, now=0)
    rows = monitor.list_stations(connect)
    assert len(rows) == 2
    current, legacy = sorted(rows, key=lambda row: row["name"])
    assert current["latency"] == 32 and current["recent"]
    assert current["version"] and current["channel"] == "stable"
    assert legacy["version"] is None
    with pytest.raises(RuntimeError), connect() as db:
        db.execute("DELETE FROM public.sigeh_station_status")
        raise RuntimeError
    assert len(monitor.list_stations(connect)) == 2


def test_failure_status(tmp_path, monkeypatch):
    import update_channel as config

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config.launcher_status() == ("", "")
    for stage in ["OK", "OK", "Consulta", "Descarga"]:
        config.report_launcher(stage)
        assert config.launcher_status() == (monitor.APP_VERSION, stage)
    config.report_launcher("evento desconocido")
    assert config.launcher_status() == ("", "")
    assert monitor.failure_status("OK") is None
    assert monitor.failure_status("Descarga") == "Descarga"
    path = monitor.failed_update_marker()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("sintético")
    assert monitor.failure_status("OK") == "Instalación"
    monkeypatch.setenv("LOCALAPPDATA", str(path))
    config.report_launcher("OK")
    assert config.launcher_status() == ("", "")


def test_record_does_not_capture_arguments(monkeypatch):
    import station_metrics as metrics

    times = Measurements()
    monkeypatch.setattr(metrics, "measurements", times)
    ticks = iter([1, 1.5, 2, 2.45])
    monkeypatch.setattr(metrics, "perf_counter", lambda: next(ticks))

    @metrics.timed("receipt")
    def render(name):
        if name:
            raise RuntimeError(name)
        return 1

    assert render("") == 1
    with pytest.raises(RuntimeError):
        render("sintético")
    assert times.snapshot() == {"receipt": {"samples": 2, "p95": 500}}


def test_station_panel(tmp_path, monkeypatch, qt_application):
    import station_dialog as ui
    import update_channel as config

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    rows = [
        {
            "name": "TEST",
            "version": monitor.APP_VERSION,
            "recent": True,
            "latency": 0,
            "pending": 0,
            "metrics": {"login": {"p95": 4000, "samples": 3}},
        },
        {"name": "Anterior"},
        {"name": "Desconectada", "version": "1.2"},
        {"name": "Prueba", "version": "1.2", "recent": True},
        {"name": "Error", "version": "1.2", "failure": "Descarga"},
    ]
    monkeypatch.setattr(ui, "list_stations", lambda db: rows)
    dialog = ui.StationDialog(None, lambda: None)
    dialog.show()
    qt_application.processEvents()
    assert dialog.table.rowCount() == 5
    assert "objetivo" in dialog.details.text()
    assert dialog.table.item(0, 6).text() == "0"
    dialog.table.setCurrentCell(1, 0)
    assert "Sin mediciones" in dialog.details.text()
    for reply in ["No", "Yes"]:
        dialog.choice.setCurrentIndex(1)
        monkeypatch.setattr(
            ui.QMessageBox,
            "question",
            lambda *_args, button=reply: getattr(ui.QMessageBox.StandardButton, button),
        )
        dialog.save()
        assert config.channel() == ("stable" if reply == "No" else "beta")
    dialog.close()
    dialog = ui.StationDialog(None, lambda: None)
    assert dialog.choice.currentData() == "beta"
    dialog.choice.setCurrentIndex(0)
    dialog.save()
    assert config.channel() == "stable"

    def fail(*args):
        raise OSError

    monkeypatch.setattr(ui, "save_channel", fail)
    dialog.save()
    assert "permisos" in dialog.notice.text()
    rows.clear()
    dialog.reload()
    assert dialog.table.rowCount() == 0
    monkeypatch.setattr(ui, "list_stations", fail)
    dialog.reload()
    assert "Reintenta" in dialog.summary.text()
    dialog.close()


def test_session_worker_skips_inactive(monkeypatch):
    import CALCULOS_QT as app

    calls = []
    monkeypatch.setattr(monitor.reporter, "publish", lambda *args: calls.append(1))
    worker = app.SessionHealthWorker("test", "id")
    for active in (False, True):
        monkeypatch.setattr(
            app, "check_session_health", lambda *_args, alive=active: {"alive": alive}
        )
        worker.run()

    def offline(*args):
        raise OSError

    monkeypatch.setattr(app, "check_session_health", offline)
    worker.run()
    assert calls == [1]


def test_admin_access(monkeypatch, qt_application):
    import admin_dialogs
    import CALCULOS_QT as app
    import station_dialog

    opened = []
    monkeypatch.setattr(admin_dialogs.UsersAdminDialog, "load_users", lambda *_: None)
    monkeypatch.setattr(station_dialog, "list_stations", lambda *_: [])
    monkeypatch.setattr(
        station_dialog.StationDialog, "exec", lambda *_: opened.append(1)
    )
    for admin in (True, False):
        monkeypatch.setattr(app, "user_is_admin", lambda *args, allowed=admin: allowed)
        panel = admin_dialogs.UsersAdminDialog({})
        assert hasattr(panel, "station_button") == admin
        panel.open_stations()
        panel.close()
    assert opened == [1]


def test_catalog_smoke_rejects_invalid_display(monkeypatch, tmp_path):
    import CALCULOS_QT as app
    import catalog_item_presentation

    monkeypatch.setattr(catalog_item_presentation, "display_case", lambda *_: "")
    assert app.run_v15_packaging_check(str(tmp_path / "package.json")) == 3


def test_launcher_updates_without_error_text(tmp_path, monkeypatch, qt_application):
    from types import SimpleNamespace

    import lanzador
    import update_channel

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(lanzador, "write_launcher_log", lambda *_: None)
    fake = SimpleNamespace(
        lbl_status=SimpleNamespace(setText=lambda *_: None),
        launch_main_app=lambda: None,
    )
    for method, status in (
        ("handle_download_error", "Descarga"),
        ("handle_update_check_error", "Consulta"),
        ("handle_no_update", "OK"),
    ):
        getattr(lanzador.LauncherDialog, method)(fake, "dato ficticio")
        assert update_channel.launcher_status()[1] == status


def test_invalid_pending_does_not_replace_last_count():
    worker = monitor.Reporter()
    assert worker.pending is None
    worker.update_pending({"pending_sync_count": 0})
    assert worker.pending == 0
    worker.update_pending({"pending_sync_count": 5})
    assert worker.pending == 5
    for value in (None, "", True, -1, 1.1):
        worker.update_pending({"pending_sync_count": value})
        assert worker.pending == 5
    worker.update_pending({})
    assert worker.pending == 5
