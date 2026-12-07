"""Central patient directory keeps the patient's sex (disposable PostgreSQL only)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing

import pytest

from admission_source.emergency_core import db_migrations
from admission_source.emergency_core.backup import BackupManager
from patient_directory import (
    CentralPatientDirectoryRepository,
    LocalPatientDirectory,
    repair_patient_directory_sex,
    upsert_patient_from_attention_connection,
)
from tests.test_billing_consistency_postgres import Connection
from tests.test_billing_consistency_postgres import server as server

CEDULA = "00100000001"


@pytest.fixture
def central(server):
    with Connection(server) as con:
        con.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    repository = CentralPatientDirectoryRepository(lambda: Connection(server))
    repository.ensure_schema()
    return repository


def _upsert(server, patient_id, revision, sex, cedula=CEDULA):
    with Connection(server) as con:
        upsert_patient_from_attention_connection(
            con,
            global_patient_id=patient_id,
            source_instance_id="PC-1",
            legacy_patient_id=1,
            patient_name="PACIENTE SINTETICA",
            cedula=cedula,
            nss="",
            phone="8095550101",
            address="",
            nationality="",
            ars="HUMANO",
            server_revision=revision,
            sex=sex,
        )


def test_directory_keeps_the_sex_across_stations(server, central):
    patient = str(uuid.uuid4())
    _upsert(server, patient, 1, "Masculino")
    assert central.find_by_cedula(CEDULA)["sexo"] == "Masculino"

    # An older station sends no sex: the known one stays.
    _upsert(server, patient, 2, "")
    assert central.find_by_cedula(CEDULA)["sexo"] == "Masculino"

    # Unusable values never erase it.
    _upsert(server, patient, 3, "X")
    assert central.find_by_cedula(CEDULA)["sexo"] == "Masculino"

    # A correction (short legacy form too) replaces it.
    _upsert(server, patient, 4, "f")
    assert central.find_by_cedula(CEDULA)["sexo"] == "Femenino"


def test_snapshots_carry_the_sex(server, central):
    patient = str(uuid.uuid4())
    _upsert(server, patient, 1, "Femenino")
    assert central.snapshots_for_ids([patient])[0]["sexo"] == "Femenino"


def _projection(con, patient_id, sex, created, *, deleted=False):
    con.execute(
        """CREATE TABLE IF NOT EXISTS admission_attention_projection(
               global_attention_id UUID, global_patient_id UUID,
               created_at_effective_utc TIMESTAMPTZ, is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
               latest_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb)"""
    )
    con.execute(
        """INSERT INTO admission_attention_projection(
               global_attention_id,global_patient_id,created_at_effective_utc,
               is_deleted,latest_payload_json
           ) VALUES(%s::UUID,%s::UUID,%s::timestamptz,%s,%s::jsonb)""",
        (str(uuid.uuid4()), patient_id, created, deleted, json.dumps({"sex": sex})),
    )


def _column(con, name):
    return {
        row["patient"]: row["value"]
        for row in con.execute(
            f"SELECT global_patient_id::TEXT AS patient,{name} AS value "
            "FROM admission_patient_directory"
        ).fetchall()
    }


def test_existing_patients_get_the_sex_of_their_latest_attention_once(server, central):
    latest_male = str(uuid.uuid4())
    annulled_later = str(uuid.uuid4())
    unknown = str(uuid.uuid4())
    known = str(uuid.uuid4())
    for index, patient in enumerate((latest_male, annulled_later, unknown, known)):
        _upsert(server, patient, 1, "", cedula=f"0010000000{index + 2}")
    with Connection(server) as con:
        con.execute(
            "UPDATE admission_patient_directory SET sex='Femenino' WHERE global_patient_id=%s::UUID",
            (known,),
        )
        _projection(con, latest_male, "Femenino", "2026-12-01T10:00:00Z")
        _projection(con, latest_male, "M", "2026-12-05T10:00:00Z")
        _projection(con, annulled_later, "Femenino", "2026-12-01T10:00:00Z")
        _projection(con, annulled_later, "Masculino", "2026-12-05T10:00:00Z", deleted=True)
        _projection(con, unknown, "", "2026-12-01T10:00:00Z")
        _projection(con, known, "Masculino", "2026-12-05T10:00:00Z")
        revisions_before = _column(con, "server_revision")
        assert repair_patient_directory_sex(con) == 2
        # Runs once: a later empty value is not refilled on every startup.
        con.execute(
            "UPDATE admission_patient_directory SET sex=NULL WHERE global_patient_id=%s::UUID",
            (latest_male,),
        )
        assert repair_patient_directory_sex(con) == 0
        con.execute(
            "UPDATE admission_patient_directory SET sex='Masculino' WHERE global_patient_id=%s::UUID",
            (latest_male,),
        )
        rows = _column(con, "sex")
        revisions_after = _column(con, "server_revision")
    assert rows[annulled_later] == "Femenino"
    assert rows[unknown] is None
    assert rows[known] == "Femenino"
    assert revisions_after == revisions_before


def test_repair_without_attention_projection_does_nothing(server, central):
    with Connection(server) as con:
        assert repair_patient_directory_sex(con) == 0


def test_local_replica_receives_the_sex_and_never_erases_it(server, central, tmp_path):
    patient = str(uuid.uuid4())
    _upsert(server, patient, 1, "Masculino")
    database = tmp_path / "admission.db"
    db_migrations.migrate_database(database, BackupManager(database, tmp_path / "backups"))
    replica = LocalPatientDirectory(database)
    replica.hydrate(central.find_by_cedula(CEDULA))
    assert replica.find_local(cedula=CEDULA)["sexo"] == "Masculino"

    without = {**central.find_by_cedula(CEDULA), "sexo": "", "server_revision": 5}
    replica.hydrate(without)
    with closing(sqlite3.connect(database)) as connection:
        stored = connection.execute(
            "SELECT sexo FROM pacientes WHERE cedula_clean=?", (CEDULA,)
        ).fetchone()
    assert stored == ("Masculino",)
