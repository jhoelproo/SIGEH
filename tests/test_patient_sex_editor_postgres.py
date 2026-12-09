"""Central «Editar paciente» corrects the sex (disposable PostgreSQL only)."""

from __future__ import annotations

import json
from uuid import uuid4

from patient_directory import CentralPatientDirectoryRepository
from tests.test_recent_demographics_postgres import demographic_database as demographic_database  # noqa: F401
from tests.test_recent_demographics_postgres import server as server  # noqa: F401


def _patient_with_recent_attention(connect, sex="Femenino"):
    patient_id, attention_id, session, source = (str(uuid4()) for _ in range(4))
    with connect() as con:
        con.execute(
            """INSERT INTO admission_patient_directory(global_patient_id,patient_name,sex)
               VALUES(%s,'PACIENTE',%s)""",
            (patient_id, sex),
        )
        con.execute(
            """INSERT INTO admission_attention_projection(
                   global_attention_id,global_patient_id,created_at_effective_utc,attention_id,
                   latest_payload_json,operational_session_id,operational_source_id)
               VALUES(%s,%s,NOW()-INTERVAL '1 day',1,%s::jsonb,%s,%s)""",
            (
                attention_id,
                patient_id,
                json.dumps(
                    {"name": "PACIENTE", "sex": sex, "age": 30, "service_date": "2026-12-06"}
                ),
                session,
                source,
            ),
        )
    return patient_id


def _edit(connect, patient_id, changes):
    return CentralPatientDirectoryRepository(connect).update_patient(
        patient_id,
        changes,
        actor_user="SYNTHETIC",
        actor_role="administrador",
        propagate_recent=True,
    )


def test_editing_the_sex_updates_the_record_and_recent_visits(demographic_database):
    patient_id = _patient_with_recent_attention(demographic_database)
    result = _edit(demographic_database, patient_id, {"sex": "Masculino"})
    assert result["sexo"] == "Masculino"
    assert result["server_revision"] == 2
    assert result["corrected_attentions"] == 1
    with demographic_database() as con:
        payload = con.execute(
            "SELECT latest_payload_json FROM admission_attention_projection"
        ).fetchone()["latest_payload_json"]
        audit = con.execute(
            "SELECT payload_json FROM admission_patient_directory_events "
            "ORDER BY sequence DESC LIMIT 1"
        ).fetchone()["payload_json"]
    assert payload["sex"] == "Masculino"
    assert payload["age"] == 30
    assert audit["audit"]["fields_changed"] == ["sex"]
    assert audit["sexo"] == "Masculino"


def test_empty_or_unknown_sex_keeps_the_record_unchanged(demographic_database):
    patient_id = _patient_with_recent_attention(demographic_database)
    for value in ("", "X"):
        result = _edit(demographic_database, patient_id, {"sex": value})
        assert result["sexo"] == "Femenino"
        assert int(result["server_revision"]) == 1


def test_other_edits_do_not_touch_the_visit_sex(demographic_database):
    patient_id = _patient_with_recent_attention(demographic_database, sex="Masculino")
    with demographic_database() as con:
        con.execute("UPDATE admission_patient_directory SET sex=NULL")
    _edit(demographic_database, patient_id, {"telefono": "8090000000"})
    with demographic_database() as con:
        payload = con.execute(
            "SELECT latest_payload_json FROM admission_attention_projection"
        ).fetchone()["latest_payload_json"]
    assert payload["sex"] == "Masculino"
