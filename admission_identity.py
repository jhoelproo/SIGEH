"""Patient identity rules shared by Admission: which documents identify a patient.

Moved out of ``ADMISION_PYSIDE6_V15/facturacion_tabs_pyside6.py`` unchanged;
that module re-exports every name, so existing callers keep working.
"""

from __future__ import annotations

import re

__all__ = [
    "get_patient_key",
    "is_all_zeros",
    "is_valid_cedula_key",
    "is_valid_nss_key",
    "nombre_tiene_prefijo_rn",
    "normalizar_nombre_clave",
    "patient_identity_key_from_row",
]


def nombre_tiene_prefijo_rn(nombre: str) -> bool:
    return bool(re.match(r"^\s*RN\s*[-–—:]\s*", str(nombre or ""), flags=re.IGNORECASE))


def is_all_zeros(s: str) -> bool:
    s = (s or "").strip()
    return len(s) > 0 and set(s) == {"0"}


def is_valid_nss_key(nss: str) -> bool:
    if not nss:
        return False
    nss = nss.strip().upper()
    if nss in ["N/S", r"N\\S", "NS", "NO", "SIN SEGURO", ""]:
        return False
    if not nss.isdigit():
        return False
    if is_all_zeros(nss):
        return False
    if len(nss) < 3:
        return False
    return True


def is_valid_cedula_key(cedula: str) -> bool:
    if not cedula:
        return False
    ced = cedula.strip()
    return ced.isdigit() and len(ced) == 11 and not is_all_zeros(ced)


def normalizar_nombre_clave(nombre: str) -> str:
    return re.sub(r"\s+", " ", str(nombre or "").strip()).upper()


def get_patient_key(nss: str, cedula: str):
    if is_valid_nss_key(nss):
        return nss.strip().upper()
    if is_valid_cedula_key(cedula):
        return cedula.strip()
    return None


def patient_identity_key_from_row(row: dict):
    nss = (row.get("nss") or "").strip().upper()
    cedula = (row.get("cedula") or "").strip()
    if is_valid_nss_key(nss):
        return ("NSS", nss)
    if is_valid_cedula_key(cedula):
        return ("CEDULA", cedula)
    return ("ROW", row.get("id"))
