"""A central database created before 1.3.20 gets the directory columns at startup.

Without ``birth_date`` and ``sex`` every central patient lookup and attention
sync failed with UndefinedColumn, while startup still reported the schema as
compatible and skipped the migration that adds them.
"""

from unittest.mock import MagicMock, Mock
from uuid import uuid4

import psycopg2
import pytest

import CALCULOS_QT as app
from patient_directory import (
    POSTGRES_PATIENT_DIRECTORY_SCHEMA,
    CentralPatientDirectoryRepository,
)
from tests.test_billing_consistency_postgres import server as server, database as database

DIRECTORY_MISSING = [
    "column:admission_patient_directory.birth_date",
    "column:admission_patient_directory.sex",
    "table:admission_patient_directory_backfills",
]


def _directory_columns(connection):
    """Which of the columns and table added in 1.3.20 the server has."""
    rows = connection.execute(
        """SELECT column_name FROM information_schema.columns
            WHERE table_schema='public' AND table_name='admission_patient_directory'
              AND column_name IN ('birth_date','sex')
           UNION ALL
           SELECT 'backfills' FROM information_schema.tables
            WHERE table_schema='public'
              AND table_name='admission_patient_directory_backfills'"""
    ).fetchall()
    return {row["column_name"] for row in rows}


def _old_directory(connection):
    """The directory as servers created before 1.3.20 still have it."""
    for statement in POSTGRES_PATIENT_DIRECTORY_SCHEMA.split(";"):
        if statement.strip():
            connection.execute(statement)
    connection.execute(
        "ALTER TABLE admission_patient_directory DROP COLUMN birth_date, DROP COLUMN sex"
    )
    connection.execute("DROP TABLE admission_patient_directory_backfills")
    connection.execute(
        "ALTER TABLE admission_attention_projection ADD COLUMN IF NOT EXISTS latest_payload_json JSONB"
    )


def test_startup_detects_the_missing_directory_columns():
    rows = [
        (table, column)
        for table, columns in app._BOOTSTRAP_REQUIRED_SCHEMA.items()
        for column in columns
        if table != "admission_patient_directory_backfills"
        and (table, column)
        not in {
            ("admission_patient_directory", "birth_date"),
            ("admission_patient_directory", "sex"),
        }
    ]
    connection = Mock()
    connection.execute.return_value.fetchall.return_value = rows
    compatible, missing = app.inspect_database_schema_compatibility(connection)
    assert not compatible
    assert sorted(missing) == sorted(DIRECTORY_MISSING)


def test_startup_runs_only_the_directory_migration(monkeypatch):
    connection = MagicMock()
    connection.__enter__.return_value = connection
    monkeypatch.setattr(app, "db_connect", lambda: connection)
    monkeypatch.setattr(app, "ensure_sigeh_production_schema", Mock())
    monkeypatch.setattr(
        app,
        "_read_database_schema_state",
        Mock(return_value=(True, False, list(DIRECTORY_MISSING))),
    )
    monkeypatch.setattr(
        app, "inspect_database_schema_compatibility", Mock(return_value=(True, []))
    )
    monkeypatch.setattr(app, "validate_database_url", lambda value: "postgresql://synthetic/db")
    monkeypatch.setattr(app.psycopg2, "connect", Mock(return_value=MagicMock()))
    monkeypatch.setattr(app, "write_main_app_log", Mock())
    full_migration = Mock()
    monkeypatch.setattr(app, "db_init", full_migration)
    assert app.prepare_database_schema() == "MIGRATED"
    full_migration.assert_not_called()
    scripts = [call.args[0] for call in connection.executescript.call_args_list]
    assert any("ADD COLUMN IF NOT EXISTS sex" in sql for sql in scripts)


def test_old_server_is_repaired_and_lookups_work_again(database):
    patient = str(uuid4())
    with app.db_connect() as connection:
        _old_directory(connection)
        connection.execute(
            """INSERT INTO admission_patient_directory(
                   global_patient_id,patient_name,cedula,cedula_normalized,nss,nss_normalized)
               VALUES(%s,'PACIENTE SINTETICO','00700094617','00700094617','172140781','172140781')""",
            (patient,),
        )
        connection.execute(
            """UPDATE admission_attention_projection
                  SET global_patient_id=%s,
                      latest_payload_json='{"sex":"M"}'::jsonb""",
            (patient,),
        )
        assert _directory_columns(connection) == set()
    repository = CentralPatientDirectoryRepository(app.db_connect)
    with pytest.raises(psycopg2.errors.UndefinedColumn):
        repository.find_by_cedula("00700094617")

    with app.db_connect() as connection:
        app._install_patient_directory_columns(connection)
        app._install_patient_directory_columns(connection)
        assert _directory_columns(connection) == {"birth_date", "sex", "backfills"}

    found = repository.find_by_cedula("00700094617")
    assert found["global_patient_id"] == patient
    assert found["sexo"] == "Masculino"
    assert repository.find_by_nss("172140781")["nombre"] == "PACIENTE SINTETICO"


def test_skipped_sex_fill_runs_once_without_blocking_startup(database, monkeypatch):
    patient = str(uuid4())
    with app.db_connect() as connection:
        _old_directory(connection)
        connection.execute(
            "ALTER TABLE admission_patient_directory ADD COLUMN birth_date DATE, ADD COLUMN sex TEXT"
        )
        connection.execute(
            """CREATE TABLE admission_patient_directory_backfills(
                   name TEXT PRIMARY KEY,
                   rows_updated INTEGER NOT NULL DEFAULT 0,
                   applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""
        )
        connection.execute(
            """INSERT INTO admission_patient_directory(global_patient_id,patient_name)
               VALUES(%s,'PACIENTE SINTETICO')""",
            (patient,),
        )
        connection.execute(
            """UPDATE admission_attention_projection
                  SET global_patient_id=%s, latest_payload_json='{"sex":"F"}'::jsonb""",
            (patient,),
        )
    app._repair_patient_directory_sex_once()
    with app.db_connect() as connection:
        connection.execute(
            "UPDATE admission_patient_directory SET sex=NULL WHERE global_patient_id=%s",
            (patient,),
        )
    app._repair_patient_directory_sex_once()
    with app.db_connect() as connection:
        row = connection.execute(
            """SELECT d.sex, b.rows_updated
                 FROM admission_patient_directory d, admission_patient_directory_backfills b
                WHERE d.global_patient_id=%s""",
            (patient,),
        ).fetchone()
    # The first run filled it; the marker keeps later startups from scanning again.
    assert row["sex"] is None and row["rows_updated"] == 1

    log = Mock()
    monkeypatch.setattr(app, "write_main_app_log", log)
    monkeypatch.setattr(app, "db_connect", Mock(side_effect=RuntimeError("sin red")))
    app._repair_patient_directory_sex_once()
    assert log.call_args.args[0] == "PATIENT_DIRECTORY_SEX_REPAIR_SKIPPED"
