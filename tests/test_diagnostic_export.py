"""«Exportar diagnóstico» never carries secrets or patient identifiers."""

from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from diagnostic_export import (
    MAX_LOG_BYTES,
    default_file_name,
    default_log_sources,
    export_diagnostics,
    redact,
)


@pytest.mark.parametrize(
    ("raw", "kept", "removed"),
    [
        (
            "connect postgresql://sigeh:Sup3rS3cret@db.example.co:5432/postgres failed",
            "connect [CONEXION] failed",
            "Sup3rS3cret",
        ),
        ("login password=hunter2 ok", "password=[OCULTO]", "hunter2"),
        ("token: abc.def.ghi", "token: [OCULTO]", "abc.def"),
        ("cedula 001-1234567-8 rechazada", "[NUMERO]", "1234567"),
        ("NSS 190065476 no valido", "[NUMERO]", "190065476"),
        ("tel 809-555-0101", "[NUMERO]", "555-0101"),
        ("correo ana@example.com", "[CORREO]", "ana@example.com"),
        ("nombre=MARIA PEREZ edad=30", "nombre=[PACIENTE] edad=30", "MARIA"),
        ('patient_name: "JUAN DE LA CRUZ"', "patient_name: [PACIENTE]", "CRUZ"),
        ("fecha_nacimiento=1990-03-05", "fecha_nacimiento=[PACIENTE]", "1990-03-05"),
    ],
)
def test_redaction_removes_secrets_and_identifiers(raw, kept, removed):
    cleaned = redact(raw)
    assert kept in cleaned
    assert removed not in cleaned


def test_redaction_keeps_dates_times_and_codes():
    line = "[2026-12-07 10:15:03] UPDATE_CHECK_FAILED code=DNS_FAILURE elapsed_ms=1532.4"
    assert redact(line) == line


def _logs(tmp_path):
    app = tmp_path / "SIGEH"
    (app / "logs").mkdir(parents=True)
    (app / "_internal" / "data" / "LOGS").mkdir(parents=True)
    (app / "lanzador_log.txt").write_text(
        "[2026-12-07 08:00:00] Iniciando\n"
        "[2026-12-07 08:00:02] UPDATE_CHECK_FAILED code=TLS_INTERCEPTED\n",
        encoding="utf-8",
    )
    (app / "app_error.log").write_text(
        "error con postgresql://u:clave@h/db y cedula 00112345678\n", encoding="utf-8"
    )
    (app / "_internal" / "data" / "LOGS" / "app.log").write_text(
        "Guardado nombre=ANA SOSA nss=190065476\nPRINT_JOB_FAILED\n", encoding="utf-8"
    )
    (app / "_internal" / "data" / "pacientes.db").write_bytes(b"SQLite format 3\x00")
    return app


def test_sources_cover_every_sigeh_log(tmp_path):
    app = _logs(tmp_path)
    names = [name for name, _path in default_log_sources(app, environment={"PROGRAMDATA": str(tmp_path / "PD")})]
    assert names[:4] == ["lanzador_log.txt", "app_error.log", "pdf_performance.log", "main_app.log"]
    assert "admision/app.log" in names
    assert not any(name.endswith(".db") for name in names)


def test_export_writes_a_clean_zip_with_a_summary(tmp_path):
    app = _logs(tmp_path)
    sources = default_log_sources(app, environment={"PROGRAMDATA": str(tmp_path / "PD")})
    target = export_diagnostics(
        tmp_path / "out" / "diag.zip",
        sources=sources,
        version="1.3.20",
        now=datetime(2026, 12, 7, 9, 30),
    )
    with zipfile.ZipFile(target) as archive:
        names = set(archive.namelist())
        content = "\n".join(archive.read(name).decode("utf-8") for name in names)
        summary = archive.read("resumen.txt").decode("utf-8")
    assert names == {
        "resumen.txt",
        "registros/lanzador_log.txt",
        "registros/app_error.log",
        "registros/admision/app.log",
    }
    for secret in ("clave", "00112345678", "190065476", "ANA SOSA", "SQLite"):
        assert secret not in content
    assert "Versión: 1.3.20" in summary
    assert "TLS_INTERCEPTED" in summary and "PRINT_JOB_FAILED" in summary
    assert summary.index("TLS_INTERCEPTED") < summary.index("PRINT_JOB_FAILED")
    assert "main_app.log" in summary.split("no encontrados")[1]
    assert not (tmp_path / "out" / "diag.zip.tmp").exists()


def test_only_the_recent_part_of_a_large_log_is_exported(tmp_path):
    log = tmp_path / "big.log"
    old = "linea vieja\n" * (MAX_LOG_BYTES // 12 + 10)
    log.write_bytes((old + "ULTIMA_LINEA_FAILED\n").encode("utf-8"))
    target = export_diagnostics(
        tmp_path / "d.zip", sources=[("big.log", log)], version="x"
    )
    with zipfile.ZipFile(target) as archive:
        text = archive.read("registros/big.log").decode("utf-8")
    assert text.endswith("ULTIMA_LINEA_FAILED\n")
    assert len(text.encode("utf-8")) <= MAX_LOG_BYTES


def test_default_name_carries_the_moment():
    assert default_file_name(datetime(2026, 12, 7, 9, 5)) == "SIGEH_diagnostico_20261207_0905.zip"


def test_header_button_saves_the_zip_where_the_user_chooses(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

    import diagnostic_export

    app = tmp_path / "app"
    app.mkdir()
    (app / "app_error.log").write_text("ERROR DB_CONNECT_FAILED\n", encoding="utf-8")
    target = tmp_path / "salida" / "diag"
    target.parent.mkdir()
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(target), ""))
    )
    shown = []
    monkeypatch.setattr(
        QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(a[2]))
    )
    parent = QWidget()
    button = diagnostic_export.create_diagnostic_button(
        parent, app_dir=app, version="1.3.20"
    )
    assert button.objectName() == "ExportDiagnosticsButton"
    assert button.accessibleName() == "Exportar diagnóstico"

    button.click()

    saved = tmp_path / "salida" / "diag.zip"
    assert saved.exists()
    assert str(saved) in shown[0]
    with zipfile.ZipFile(saved) as archive:
        assert "1.3.20" in archive.read("resumen.txt").decode("utf-8")
    parent.deleteLater()


def test_cancelling_the_save_dialog_writes_nothing(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    import diagnostic_export

    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: ("", ""))
    )
    assert (
        diagnostic_export.export_diagnostics_interactive(
            None, app_dir=tmp_path, version="x"
        )
        is None
    )
    assert list(tmp_path.iterdir()) == []


def test_main_window_header_has_the_diagnostic_button():
    source = (Path(__file__).resolve().parents[1] / "CALCULOS_QT.py").read_text(
        encoding="utf-8"
    )
    assert "from diagnostic_export import create_diagnostic_button" in source
    assert "create_diagnostic_button(self, app_dir=APP_DIR, version=SIGEH_VERSION)" in source
