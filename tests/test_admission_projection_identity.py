"""The identity filter must match exactly what the former text comparison matched."""

from uuid import uuid4

import pytest

import receipt_ars_correction
import receipt_patient_correction
from admission_projection_identity import projection_identity_filter

GLOBAL = "0b6f1c9e-5f0a-4c59-9d53-2f8b7a61c3de"


def test_central_identity_compares_the_uuid_column_itself():
    assert projection_identity_filter(GLOBAL, 7, "SOURCE") == (
        "global_attention_id=%s::uuid",
        (GLOBAL,),
    )


@pytest.mark.parametrize("empty", ["", None])
def test_legacy_identity_uses_the_local_number_and_its_source(empty):
    assert projection_identity_filter(empty, 7, "SOURCE") == (
        "attention_id=%s AND source_instance_id=%s",
        (7, "SOURCE"),
    )


@pytest.mark.parametrize(
    "other_spelling",
    [
        GLOBAL.upper(),
        GLOBAL.replace("-", ""),
        "{" + GLOBAL + "}",
        "urn:uuid:" + GLOBAL,
        " " + GLOBAL,
        "no-es-un-uuid",
        "0",
        "ñ",
    ],
)
def test_text_that_postgresql_would_never_print_matches_nothing(other_spelling):
    assert projection_identity_filter(other_spelling, 7, "SOURCE") is None


class Connection:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((" ".join(sql.split()), tuple(params)))
        return self

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None


def test_patient_correction_reads_the_attention_through_its_unique_index():
    attention = {
        "global_attention_id": GLOBAL,
        "attention_id": 7,
        "source_instance_id": "SOURCE",
    }
    receipt = {
        "nombre": "PACIENTE SINTETICO",
        "admission_global_attention_id": GLOBAL,
        "admission_atencion_id": 7,
        "admission_source_instance_id": "SOURCE",
    }
    connection = Connection([receipt, attention, attention])

    assert receipt_patient_correction.lock_metadata_attention(connection, 1) == attention

    lookup_sql, lookup_params = connection.calls[1]
    assert lookup_sql.endswith(
        "FROM admission_attention_projection WHERE global_attention_id=%s::uuid"
    )
    assert lookup_params == (GLOBAL,)
    assert "::TEXT" not in lookup_sql.upper()


def test_patient_correction_keeps_its_answer_for_an_unreadable_identity():
    receipt = {
        "nombre": "PACIENTE SINTETICO",
        "admission_global_attention_id": "no-es-un-uuid",
        "admission_atencion_id": 7,
        "admission_source_instance_id": "SOURCE",
    }
    connection = Connection([receipt])
    assert receipt_patient_correction.lock_metadata_attention(connection, 1) is None
    assert len(connection.calls) == 1

    connection = Connection([receipt])
    with pytest.raises(ValueError, match="Corrige primero la identidad"):
        receipt_patient_correction.lock_name_attention(connection, 1, "OTRO NOMBRE")


def test_ars_correction_locks_the_attention_through_its_unique_index():
    attention = {
        "global_attention_id": GLOBAL,
        "global_patient_id": str(uuid4()),
    }
    previous = {
        "admission_global_attention_id": GLOBAL,
        "admission_atencion_id": 7,
        "admission_source_instance_id": "SOURCE",
    }
    connection = Connection([attention])

    row = receipt_ars_correction._locked_linked_attention(
        connection, previous, {"global_attention_id": GLOBAL}
    )

    assert row == attention
    assert connection.calls == [
        (
            "SELECT * FROM admission_attention_projection "
            "WHERE global_attention_id=%s::uuid FOR UPDATE",
            (GLOBAL,),
        )
    ]


def test_ars_correction_keeps_its_refusal_for_an_unreadable_identity():
    previous = {
        "admission_global_attention_id": GLOBAL.upper(),
        "admission_atencion_id": 7,
        "admission_source_instance_id": "SOURCE",
    }
    connection = Connection()
    with pytest.raises(ValueError, match="carece de identidad central"):
        receipt_ars_correction._locked_linked_attention(
            connection, previous, {"global_attention_id": GLOBAL.upper()}
        )
    assert connection.calls == []
