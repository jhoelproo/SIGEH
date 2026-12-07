"""Report deletion: only active administrators, only inside REPORTS_DIR (audit R1, S5).

Full ``db_init`` schema on the disposable PostgreSQL fixture; synthetic data; never production.
"""

from types import SimpleNamespace

import pytest
from psycopg2.pool import ThreadedConnectionPool

import CALCULOS_QT as app
import transfer_budget
from tests.test_billing_consistency_postgres import server  # noqa: F401

ADMIN = {"username": "adm.reportes"}
AUX = {"username": "aux.reportes"}


@pytest.fixture
def reports(server, tmp_path, monkeypatch):
    meter = SimpleNamespace(record=lambda *_args, **_kwargs: None)
    monkeypatch.setattr(transfer_budget, "get_transfer_meter", lambda: meter)
    pool = ThreadedConnectionPool(1, 4, server)
    monkeypatch.setattr(app, "db_pool", pool)
    folder = tmp_path / "reportes"
    folder.mkdir()
    monkeypatch.setattr(app, "REPORTS_DIR", str(folder))
    monkeypatch.setattr(app, "write_runtime_log", lambda message: None)
    try:
        with app.db_connect() as con:
            con.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        app.db_init()
        with app.db_connect() as con:
            for username, role, active in (
                ("adm.reportes", app.ROLE_ADMIN, 1),
                ("aux.reportes", app.ROLE_AUX, 1),
                ("adm.inactivo", app.ROLE_ADMIN, 0),
            ):
                con.execute(
                    """INSERT INTO users(full_name,username,role,password_hash,password_salt,
                                         security_question,security_answer_hash,
                                         security_answer_salt,is_active,created_at)
                       VALUES(%s,%s,%s,'x','x','q','x','x',%s,'2026-12-06')""",
                    (username, username, role, active),
                )
        yield folder
    finally:
        pool.closeall()


def add_report(path):
    with app.db_connect() as con:
        return con.execute(
            """INSERT INTO report_history(report_type,start_date,end_date,generated_at,
                                          generated_by,filepath,totals_json)
               VALUES('DIARIO','2026-12-06','2026-12-06','2026-12-06 08:00','otro.usuario',%s,'{}')
               RETURNING id""",
            (str(path),),
        ).fetchone()[0]


def is_deleted(report_id):
    with app.db_connect() as con:
        return bool(
            con.execute("SELECT is_deleted FROM report_history WHERE id=%s", (report_id,)).fetchone()[0]
        )


def pdf(folder, name="reporte.pdf"):
    path = folder / name
    path.write_bytes(b"%PDF sintetico")
    return path


@pytest.mark.parametrize("actor", [AUX, {"username": "adm.inactivo"}, None, {"username": "no.existe"}])
def test_only_an_active_administrator_can_delete_reports(reports, actor):
    path = pdf(reports)
    report_id = add_report(path)
    with pytest.raises(PermissionError, match="administrador"):
        app.delete_report_record("report_history", report_id, str(path), actor=actor)
    assert not is_deleted(report_id)
    assert path.is_file()


def test_stale_admin_snapshot_is_not_trusted(reports):
    report_id = add_report(pdf(reports))
    # The UI still holds an admin-looking dict for a user whose role is auxiliary.
    with pytest.raises(PermissionError):
        app.delete_report_record(
            "report_history", report_id, actor={"username": "aux.reportes", "role": app.ROLE_ADMIN}
        )
    assert not is_deleted(report_id)


def test_administrator_hides_report_and_removes_its_pdf(reports):
    path = pdf(reports)
    report_id = add_report(path)
    app.delete_report_record("report_history", report_id, str(path), actor=ADMIN)
    assert is_deleted(report_id)
    assert not path.exists()


def test_path_outside_reports_dir_is_never_deleted(reports, tmp_path):
    outside = tmp_path / "Documentos" / "personal.docx"
    outside.parent.mkdir()
    outside.write_bytes(b"archivo del usuario")
    report_id = add_report(outside)
    app.delete_report_record("report_history", report_id, actor=ADMIN)
    assert is_deleted(report_id)
    assert outside.read_bytes() == b"archivo del usuario"


def test_caller_supplied_path_is_ignored(reports, tmp_path):
    outside = tmp_path / "otro.pdf"
    outside.write_bytes(b"ajeno")
    report_id = add_report(pdf(reports))
    app.delete_report_record("report_history", report_id, str(outside), actor=ADMIN)
    assert outside.is_file()


def test_parent_directory_name_is_not_followed(reports):
    report_id = add_report("..")
    app.delete_report_record("report_history", report_id, actor=ADMIN)
    assert reports.is_dir()


def test_unknown_table_is_rejected(reports):
    with pytest.raises(ValueError):
        app.delete_report_record("users", 1, actor=ADMIN)
