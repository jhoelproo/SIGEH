"""ARS maintenance on the shared patient records (disposable PostgreSQL only)."""

from __future__ import annotations

from uuid import uuid4

import pytest

import CALCULOS_QT as app
from ars_management import apply_insurer_rule
from patient_directory import CentralPatientDirectoryRepository
from tests.test_ars_material_rules_postgres import ADMIN
from tests.test_ars_material_rules_postgres import catalog as catalog  # noqa: F401
from tests.test_billing_consistency_postgres import server as server  # noqa: F401
from tests.test_receipt_optional_uuid_postgres import receipts as receipts  # noqa: F401

AUXILIARY = {"username": "rules-aux", "role": app.ROLE_AUX}


def _short_rule(ars, _nss):
    return "SIN SEGURO" if ars == "123" else ""


def _patients():
    CentralPatientDirectoryRepository(app.db_connect).ensure_schema()
    ids = {"123": str(uuid4()), "SENASA": str(uuid4())}
    with app.db_connect() as con:
        for ars, patient_id in ids.items():
            con.execute(
                """INSERT INTO admission_patient_directory(
                       global_patient_id,patient_name,canonical_ars,nss,nss_normalized)
                   VALUES(%s,'PACIENTE QA',%s,'',''
                   )""",
                (patient_id, ars),
            )
    return ids


def _state(patient_id):
    with app.db_connect() as another_computer:
        row = another_computer.execute(
            "SELECT canonical_ars,server_revision FROM admission_patient_directory "
            "WHERE global_patient_id=%s",
            (patient_id,),
        ).fetchone()
    return row[0], int(row[1])


def test_rule_changes_only_matching_patients_and_is_seen_elsewhere(catalog):
    ids = _patients()
    with app.db_connect() as con:
        assert apply_insurer_rule(con, _short_rule, ADMIN, allowed=app.user_is_admin) == 1
    assert _state(ids["123"]) == ("SIN SEGURO", 2)
    assert _state(ids["SENASA"]) == ("SENASA", 1)


def test_rule_requires_an_administrator(catalog):
    ids = _patients()
    with app.db_connect() as con, pytest.raises(PermissionError):
        apply_insurer_rule(con, _short_rule, AUXILIARY, allowed=app.user_is_admin)
    assert _state(ids["123"]) == ("123", 1)


def test_unlinking_an_nss_clears_it_on_the_shared_record(catalog):
    repository = CentralPatientDirectoryRepository(app.db_connect)
    repository.ensure_schema()
    repository.upsert_patient(
        {"nombre": "PACIENTE QA", "ars": "SENASA", "nss": "190065476"},
        source_instance_id="QA",
        legacy_patient_id=1,
    )
    patient = repository.find_by_nss("190065476")
    repository.update_patient(
        patient["global_patient_id"],
        {"nss": ""},
        expected_revision=patient["server_revision"],
        actor_user="rules-admin",
        actor_role=app.ROLE_ADMIN,
        propagate_recent=False,
    )
    assert repository.find_by_nss("190065476") is None
