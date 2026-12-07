"""Central patient directory keeps the birth date (disposable PostgreSQL only)."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing

import pytest

from admission_source.emergency_core import db_migrations
from admission_source.emergency_core.backup import BackupManager
from patient_directory import (
    CentralPatientDirectoryRepository,
    LocalPatientDirectory,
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


def _upsert(server, patient_id, revision, birth_date):
    with Connection(server) as con:
        upsert_patient_from_attention_connection(
            con,
            global_patient_id=patient_id,
            source_instance_id="PC-1",
            legacy_patient_id=1,
            patient_name="PACIENTE SINTETICA",
            cedula=CEDULA,
            nss="",
            phone="8095550101",
            address="",
            nationality="",
            ars="HUMANO",
            server_revision=revision,
            birth_date=birth_date,
        )


def test_directory_keeps_the_birth_date_across_stations(server, central):
    patient = str(uuid.uuid4())
    _upsert(server, patient, 1, "1990-03-05")
    assert central.find_by_cedula(CEDULA)["fecha_nacimiento"] == "1990-03-05"

    # A 1.3.19 station sends no birth date: the known one stays.
    _upsert(server, patient, 2, "")
    assert central.find_by_cedula(CEDULA)["fecha_nacimiento"] == "1990-03-05"

    # Unusable data never reaches the DATE column nor erases the value.
    _upsert(server, patient, 3, "31/02/1990")
    assert central.find_by_cedula(CEDULA)["fecha_nacimiento"] == "1990-03-05"

    # A correction replaces it.
    _upsert(server, patient, 4, "1990-05-03")
    assert central.find_by_cedula(CEDULA)["fecha_nacimiento"] == "1990-05-03"


def test_new_patient_without_birth_date_is_created(server, central):
    _upsert(server, str(uuid.uuid4()), 1, "")
    assert central.find_by_cedula(CEDULA)["fecha_nacimiento"] == ""


def test_local_replica_receives_the_birth_date_and_never_erases_it(
    server, central, tmp_path
):
    patient = str(uuid.uuid4())
    _upsert(server, patient, 1, "1990-03-05")
    database = tmp_path / "admission.db"
    db_migrations.migrate_database(database, BackupManager(database, tmp_path / "backups"))
    replica = LocalPatientDirectory(database)
    replica.hydrate(central.find_by_cedula(CEDULA))
    assert replica.find_local(cedula=CEDULA)["fecha_nacimiento"] == "1990-03-05"

    without = {**central.find_by_cedula(CEDULA), "fecha_nacimiento": "", "server_revision": 5}
    replica.hydrate(without)
    with closing(sqlite3.connect(database)) as connection:
        stored = connection.execute(
            "SELECT fecha_nacimiento FROM pacientes WHERE cedula_clean=?", (CEDULA,)
        ).fetchone()
    assert stored == ("1990-03-05",)
