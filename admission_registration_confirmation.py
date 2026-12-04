"""Warnings and confirmation text for admission registration."""

import re
from collections.abc import Mapping, Sequence


def registration_warnings(
    preferences: Mapping[str, object], nss: str, *, newborn: bool
) -> list[str]:
    warnings = []
    if preferences.get("validation_warn_nss_incomplete", True):
        digits = re.sub(r"\D", "", nss)
        if digits and len(digits) < 8:
            warnings.append("El NSS parece incompleto o demasiado corto.")
    if preferences.get("rn_warn", True) and newborn:
        warnings.append(
            "El historial y el PDF mostrarán RN- seguido del nombre de la madre. "
            "Autocompletar conservará el nombre de la madre."
        )
    return warnings


def registration_confirmation(
    data: Mapping[str, object], *, uninsured: bool, warnings: Sequence[str]
) -> str:
    uninsured_notice = (
        "Este paciente será registrado como SIN SEGURO.\n\n"
        "Se guardará en el historial sin seguro, se agregará al listado de Excel "
        "y quedará disponible para facturación."
    )
    message = (
        uninsured_notice
        if uninsured
        else "¿Guardar esta atención y actualizar el listado?"
    )
    if data.get("EsReingreso"):
        message = (
            "Se registrará un reingreso autorizado y se conservará la referencia "
            f"a la atención #{data.get('AtencionOrigenId')}.\n\n¿Desea continuar?"
        )
        if uninsured:
            message += "\n\n" + uninsured_notice
    if uninsured and warnings:
        message += "\n\nRevise estos datos:\n- " + "\n- ".join(warnings)
    return message


def needs_registration_confirmation(
    preferences: Mapping[str, object], *, uninsured: bool, warnings: Sequence[str]
) -> bool:
    if preferences.get("validation_confirm_before_generate", True):
        return True
    return uninsured and (
        bool(preferences.get("validation_warn_ars_sin_seguro", True)) or bool(warnings)
    )
