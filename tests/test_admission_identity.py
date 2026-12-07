"""Patient identity rules, now in their own module and still exposed by V15."""

import pytest

import admission_identity as identity
from admission_v15_adapter import load_v15_application_module


@pytest.mark.parametrize(
    ("value", "valid"),
    [("00100000001", True), ("00000000000", False), ("0010000000", False),
     ("001-0000000-1", False), ("", False), (None, False)],
)
def test_cedula_key_needs_eleven_digits_not_all_zero(value, valid):
    assert identity.is_valid_cedula_key(value) is valid


@pytest.mark.parametrize(
    ("value", "valid"),
    [("190065476", True), ("123", True), ("12", False), ("000", False),
     ("SIN SEGURO", False), ("N/S", False), ("19A", False), ("", False)],
)
def test_nss_key_rules(value, valid):
    assert identity.is_valid_nss_key(value) is valid


def test_keys_prefer_nss_then_cedula_then_row():
    assert identity.get_patient_key(" 190065476 ", "00100000001") == "190065476"
    assert identity.get_patient_key("SIN SEGURO", " 00100000001 ") == "00100000001"
    assert identity.get_patient_key("", "") is None
    row = {"id": 7, "nss": "SIN SEGURO", "cedula": "00100000001"}
    assert identity.patient_identity_key_from_row(row) == ("CEDULA", "00100000001")
    assert identity.patient_identity_key_from_row({"id": 7}) == ("ROW", 7)


def test_names_and_newborn_prefix():
    assert identity.normalizar_nombre_clave("  ana   maria ") == "ANA MARIA"
    assert identity.nombre_tiene_prefijo_rn("RN- ANA") is True
    assert identity.nombre_tiene_prefijo_rn("ARNALDO") is False


def test_v15_module_reexports_the_same_functions():
    v15 = load_v15_application_module()
    for name in identity.__all__:
        assert getattr(v15, name) is getattr(identity, name)
