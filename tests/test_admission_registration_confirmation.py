from itertools import product

import pytest

from admission_registration_confirmation import (
    needs_registration_confirmation,
    registration_confirmation,
    registration_warnings,
)


@pytest.mark.parametrize(
    "nss", ["", "SIN SEGURO", "N/S", "1", "1234567", "12345678", "123456789"]
)
@pytest.mark.parametrize("enabled", [False, True])
def test_nss_warning_retains_its_existing_boundary_and_preference(nss, enabled):
    warnings = registration_warnings(
        {"validation_warn_nss_incomplete": enabled}, nss, newborn=False
    )
    assert bool(warnings) is (enabled and nss in {"1", "1234567"})


@pytest.mark.parametrize("newborn,enabled", list(product([False, True], repeat=2)))
def test_newborn_warning_keeps_the_maternal_data_notice(newborn, enabled):
    warnings = registration_warnings({"rn_warn": enabled}, "", newborn=newborn)
    assert bool(warnings) is (newborn and enabled)
    if warnings:
        assert "RN-" in warnings[0] and "nombre de la madre" in warnings[0]


@pytest.mark.parametrize(
    "uninsured,confirmation,insurance_warning,other_warnings",
    list(product([False, True], repeat=4)),
)
def test_confirmation_preferences_remain_independent(
    uninsured, confirmation, insurance_warning, other_warnings
):
    result = needs_registration_confirmation(
        {
            "validation_confirm_before_generate": confirmation,
            "validation_warn_ars_sin_seguro": insurance_warning,
        },
        uninsured=uninsured,
        warnings=["Aviso"] if other_warnings else [],
    )
    assert result is (
        confirmation or (uninsured and (insurance_warning or other_warnings))
    )


def test_default_preferences_keep_the_confirmation_enabled():
    assert needs_registration_confirmation({}, uninsured=False, warnings=[])
    assert needs_registration_confirmation(
        {"validation_confirm_before_generate": False}, uninsured=True, warnings=[]
    )


@pytest.mark.parametrize("uninsured,reentry", list(product([False, True], repeat=2)))
def test_confirmation_combines_the_listing_warnings_and_reentry(uninsured, reentry):
    message = registration_confirmation(
        {"EsReingreso": reentry, "AtencionOrigenId": 17},
        uninsured=uninsured,
        warnings=["Primer aviso", "Segundo aviso"],
    )
    assert ("historial sin seguro" in message) is uninsured
    assert ("listado de Excel" in message) is uninsured
    assert ("Primer aviso" in message) is uninsured
    assert ("Segundo aviso" in message) is uninsured
    assert ("reingreso autorizado" in message) is reentry
    assert ("#17" in message) is reentry


def test_insured_confirmation_keeps_its_original_text():
    assert registration_confirmation({}, uninsured=False, warnings=[]) == (
        "¿Guardar esta atención y actualizar el listado?"
    )
