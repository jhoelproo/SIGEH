"""Bounded demographic correction using the canonical patient identity."""

import json
import re
from uuid import NAMESPACE_URL, uuid5

from service_area import billable_attention_sql


def patient_autocomplete_name(name):
    value = re.sub(r"^\s*RN\s*[-–—:]\s*", "", str(name or ""), flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", value).strip()


def normalize_patient_sex(value):
    """Return "Masculino", "Femenino" or "" (legacy rows may hold M/F)."""
    key = str(value or "").strip().upper()
    if key in ("M", "MASCULINO"):
        return "Masculino"
    if key in ("F", "FEMENINO"):
        return "Femenino"
    return ""


def attention_display_name(name):
    value = str(name or "").strip()
    if re.match(r"^RN\s*[-–—:]", value, flags=re.IGNORECASE):
        return "RN- " + patient_autocomplete_name(value)
    return value


ATTENTION_DEMOGRAPHIC_FIELDS = {
    "sex": "sexo",
    "age": "edad_num",
    "age_unit": "unidad",
    # Kept when an older station edits without sending it (see admission_hybrid).
    "birth_date": "fecha_nacimiento",
    "phone": "telefono",
    "address": "direccion",
    "nationality": "nacionalidad",
}


def restore_attention_demographics(connection, attention_id, payload):
    missing = [field for field in ATTENTION_DEMOGRAPHIC_FIELDS if field not in payload]
    if not attention_id or not missing:
        return payload
    rows = connection.execute(
        """SELECT requested.field, last_value.value
             FROM unnest(%s::text[]) AS requested(field)
             CROSS JOIN LATERAL (
                 SELECT e.payload_json -> requested.field AS value
                   FROM admission_sync_events e
                  WHERE e.entity_type='attention' AND e.entity_uuid=%s::uuid
                    AND e.payload_json ? requested.field
                  ORDER BY e.resulting_version DESC, e.sequence DESC
                  LIMIT 1
             ) last_value""",
        (missing, attention_id),
    ).fetchall()
    return {**{row["field"]: row["value"] for row in rows}, **payload}


def demographic_patch(patient):
    fields = {
        "nombre": "name",
        "cedula": "cedula",
        "nss": "nss",
        "telefono": "phone",
        "direccion": "address",
        "nacionalidad": "nationality",
        "ars": "ars",
        "sexo": "sex",
    }
    return {
        target: patient[source]
        for source, target in fields.items()
        if source in patient
    }


def lock_recent_attentions(connection, patient_id):
    """Match synchronization's attention-before-patient lock order."""
    rows = connection.execute(
        f"""SELECT global_attention_id FROM admission_attention_projection
           WHERE global_patient_id=%s::UUID AND global_attention_id IS NOT NULL
             AND {billable_attention_sql('admission_attention_projection')}
             AND ((created_at_effective_utc BETWEEN NOW()-INTERVAL '7 days' AND NOW()) OR EXISTS (SELECT 1 FROM recibos r WHERE COALESCE(r.is_deleted,0)=0 AND (r.admission_global_attention_id=admission_attention_projection.global_attention_id OR (r.admission_global_attention_id IS NULL AND r.admission_atencion_id=admission_attention_projection.attention_id AND COALESCE(r.admission_source_instance_id,'LEGACY')=admission_attention_projection.source_instance_id))))
           ORDER BY global_attention_id""",
        (patient_id,),
    ).fetchall()
    for row in rows:
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (f"admission-sync:attention:{row['global_attention_id']}",),
        )


def correct_recent_attentions(connection, patient, *, edited_at):
    """Correct recent or explicitly linked attention snapshots in the patient transaction."""
    patient_id = patient["global_patient_id"]
    candidates = connection.execute(
        f"""SELECT global_attention_id FROM admission_attention_projection
           WHERE global_patient_id=%s::UUID
             AND global_attention_id IS NOT NULL
             AND {billable_attention_sql('admission_attention_projection')}
             AND ((created_at_effective_utc BETWEEN %s::timestamptz-INTERVAL '7 days'
                                             AND %s::timestamptz) OR EXISTS (SELECT 1 FROM recibos r WHERE COALESCE(r.is_deleted,0)=0 AND (r.admission_global_attention_id=admission_attention_projection.global_attention_id OR (r.admission_global_attention_id IS NULL AND r.admission_atencion_id=admission_attention_projection.attention_id AND COALESCE(r.admission_source_instance_id,'LEGACY')=admission_attention_projection.source_instance_id))))
           ORDER BY global_attention_id""",
        (patient_id, edited_at, edited_at),
    ).fetchall()
    count = 0
    for candidate in candidates:
        identity = str(candidate["global_attention_id"])
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (f"admission-sync:attention:{identity}",),
        )
        row = connection.execute(
            """SELECT * FROM admission_attention_projection
               WHERE global_attention_id=%s::UUID AND global_patient_id=%s::UUID
                 AND ((created_at_effective_utc BETWEEN %s::timestamptz-INTERVAL '7 days'
                                                 AND %s::timestamptz) OR EXISTS (SELECT 1 FROM recibos r WHERE COALESCE(r.is_deleted,0)=0 AND (r.admission_global_attention_id=admission_attention_projection.global_attention_id OR (r.admission_global_attention_id IS NULL AND r.admission_atencion_id=admission_attention_projection.attention_id AND COALESCE(r.admission_source_instance_id,'LEGACY')=admission_attention_projection.source_instance_id))))
               FOR UPDATE""",
            (identity, patient_id, edited_at, edited_at),
        ).fetchone()
        if row:
            _correct_snapshot(connection, dict(row), patient, edited_at)
            count += 1
    return count


def _snapshot_session(connection, event, row):
    identity = str(event.get("operational_session_id") or "").strip()
    if identity:
        return identity
    session = connection.execute(
        """SELECT operational_session_id FROM admission_operational_sessions
           WHERE operational_source_id=%s::UUID
           ORDER BY updated_at DESC,operational_session_id DESC LIMIT 1""",
        (row.get("operational_source_id"),),
    ).fetchone()
    if not session:
        raise ValueError(
            "La atención heredada no tiene una sesión de origen identificada."
        )
    return str(session["operational_session_id"])


def _correct_snapshot(connection, row, patient, edited_at, *, attention_patch=None):
    from admission_hybrid import AdmissionCloudRepository
    from admission_contract import (
        assess_coverage,
        assess_billing_readiness,
        stable_snapshot_hash,
    )

    event = AdmissionCloudRepository._readthrough_event(row)
    payload = event["payload_json"]
    for key in (
        "operational_session_id",
        "operational_source_id",
        "turn_id",
        "generation",
        "origin_device_id",
        "origin_user_id",
        "created_at_device",
        "created_at_effective_utc",
        "device_local_sequence",
        "admission_username",
    ):
        if row.get(key) is not None:
            payload[key] = row[key]
            event["origin_username" if key == "admission_username" else key] = row[key]
    _apply_authoritative_fields(payload, row)
    previous_coverage = (payload.get("ars"), payload.get("nss"))
    newborn = attention_display_name(payload.get("name")).startswith("RN- ")
    payload.update(demographic_patch(patient))
    if newborn:
        payload["name"] = attention_display_name(
            "RN- " + patient_autocomplete_name(payload["name"])
        )
    payload.update(attention_patch or {})
    from admission_hybrid import _normalize_service_date

    service_date = _normalize_service_date(payload.get("service_date"))
    if service_date:
        payload["service_date"] = service_date
    event["operational_session_id"] = _snapshot_session(connection, event, row)
    payload["operational_session_id"] = event["operational_session_id"]
    coverage = assess_coverage(payload["ars"], payload["nss"])
    coverage = _preserved_coverage(coverage, previous_coverage, payload, row)
    readiness = assess_billing_readiness(
        name=payload["name"],
        service_date=payload.get("service_date"),
        attention_type=payload.get("service_type"),
        coverage=coverage,
        cedula=payload["cedula"],
    )
    revision = int(row["server_revision"]) + 1
    payload["version"] = revision
    event_id = str(
        uuid5(
            NAMESPACE_URL,
            (
                f"sigeh-patient-correction:{patient['global_patient_id']}:"
                f"{patient['server_revision']}:{row['global_attention_id']}:{revision}"
            ),
        )
    )
    encoded = json.dumps(payload, ensure_ascii=False, default=str)
    connection.execute(
        """UPDATE admission_attention_projection SET
               patient_name=%s,cedula_snapshot=%s,nss_snapshot=%s,canonical_ars=%s,
               latest_payload_json=%s::jsonb,server_revision=%s,version=%s,
               coverage_status=%s,readiness=%s,readiness_reasons=%s,
               snapshot_hash=%s,source_updated_at=%s,
               service_date=%s,specialty=%s,authorization_snapshot=%s
           WHERE global_attention_id=%s::UUID""",
        (
            payload["name"],
            payload["cedula"],
            payload["nss"],
            coverage.canonical_ars,
            encoded,
            revision,
            revision,
            coverage.status,
            readiness.status,
            json.dumps(list(readiness.reasons), ensure_ascii=False),
            stable_snapshot_hash(json.loads(encoded)),
            str(edited_at),
            payload.get("service_date") or row.get("service_date"),
            payload.get("specialty") or row.get("specialty"),
            payload.get("authorization", row.get("authorization_snapshot") or ""),
            row["global_attention_id"],
        ),
    )
    connection.execute(
        """INSERT INTO admission_sync_events(
               event_uuid,entity_type,entity_uuid,operation,payload_json,
               operational_session_id,generation,origin_device_id,
               base_version,resulting_version,created_at,operational_source_id,
               turn_id,origin_user_id,origin_username,created_at_device,
               created_at_effective_utc,device_local_sequence
           ) VALUES(%s,'attention',%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s,
                    %s,%s,%s,%s,%s,%s,%s)""",
        (
            event_id,
            row["global_attention_id"],
            event["operation"],
            encoded,
            event["operational_session_id"],
            event["generation"],
            event["origin_device_id"],
            row["server_revision"],
            revision,
            edited_at,
            event["operational_source_id"],
            event["turn_id"],
            event["origin_user_id"],
            event["origin_username"],
            event["created_at_device"],
            event["created_at_effective_utc"],
            event["device_local_sequence"],
        ),
    )


def _apply_authoritative_fields(payload, row):
    for source, target in (
        ("patient_name", "name"),
        ("canonical_ars", "ars"),
        ("nss_snapshot", "nss"),
        ("cedula_snapshot", "cedula"),
        ("service_date", "service_date"),
        ("service_type", "service_type"),
    ):
        if row.get(source) not in (None, ""):
            payload[target] = row[source]


def _preserved_coverage(coverage, previous, payload, row):
    if previous != (payload.get("ars"), payload.get("nss")) or not row.get(
        "coverage_status"
    ):
        return coverage
    from admission_contract import CoverageAssessment

    previous_assessment = CoverageAssessment(
        row["coverage_status"], str(payload.get("ars") or ""), coverage.reason
    )
    return previous_assessment if previous_assessment.complete else coverage


def changed_demographic_patch(patient, fields, changed):
    keys = (
        "global_patient_id",
        "server_revision",
        *(field for field, audit_name in fields if audit_name in changed),
    )
    return {key: patient[key] for key in keys}
