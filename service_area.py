"""Which care area this session works in: the general system or Pediatrics.

Pediatrics keeps its own turns, attentions and closures in the PostgreSQL schema
``sigeh_pediatria``. Its sessions put that schema first in ``search_path``, so
the existing queries read its tables and everything else (users, catalogue,
ARS, patient directory) stays shared. General sessions send no extra SQL.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, time
import os
from pathlib import Path
import re
import threading
from typing import Any, Mapping
import unicodedata

GENERAL = "GENERAL"
PEDIATRICS = "PEDIATRIA"
ROLE_PEDIATRICS = "facturacion de pediatria"
PEDIATRIC_SCHEMA = "sigeh_pediatria"
# Last age, in months, that still gets the paediatric sheet: 15 years.
PEDIATRIC_MAX_MONTHS = 180
# Pediatrics admits from 8:00 a. m. to 5:00 p. m.; later the general system does.
PEDIATRIC_OPENS, PEDIATRIC_CLOSES = time(8), time(17)
AGE_IS_GENERAL = (
    "Esta edad es para General: pasa de 15 años y no se puede generar en Pediatría."
)
REGISTER_IN_GENERAL = (
    "Pediatría registra de 8:00 a. m. a 5:00 p. m. "
    "Fuera de ese horario el paciente entra por el sistema general."
)
_ROLES_OF_BOTH_AREAS = frozenset(
    {"administrador", "facturador de auditoria", "auditoria medica y cuentas"}
)
NO_BILLER = "SIN FACTURADOR"  # Holder of a paediatric day nobody worked.
RECEIPT_BELONGS_TO_GENERAL = (
    "Este recibo se hizo en el sistema general: en Pediatría solo se consulta."
)
BELONGS_TO_GENERAL = (
    "Esta atención se registró en el sistema general: en Pediatría solo se consulta."
)

# The pooler runs each transaction on any server connection, so the path is set
# per transaction. LOCAL keeps it from reaching the next station.
PEDIATRIC_PATH_SQL = f"SET LOCAL search_path = {PEDIATRIC_SCHEMA}, public; "

_DDL = re.compile(
    r"\b(?:CREATE|ALTER|DROP)\s+(?:OR\s+REPLACE\s+|UNIQUE\s+|CONSTRAINT\s+)*"
    r"(?:TABLE|INDEX|TRIGGER|FUNCTION|SEQUENCE|VIEW|SCHEMA)\b",
    re.IGNORECASE,
)
_session_area = GENERAL
_area_fixed = False
_thread = threading.local()


def _plain_role(user: Any) -> str:
    value = user.get("role", user.get("rol")) if isinstance(user, Mapping) else user
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return text.strip().casefold()


def is_pediatric_role(user: Any) -> bool:
    return _plain_role(user) == ROLE_PEDIATRICS


def area_for_user(user: Any, requested: str = GENERAL) -> str:
    """Area this user works in; only administration and audit may choose it."""
    if is_pediatric_role(user):
        return PEDIATRICS
    if requested == PEDIATRICS and _plain_role(user) not in _ROLES_OF_BOTH_AREAS:
        raise PermissionError("Su usuario no tiene acceso al área de Pediatría.")
    return requested


def attention_types_for_sheet(sheet: Any) -> tuple[str, ...]:
    """Urgencies exist only on the general sheet; Gynecology and Pediatrics do not use them."""
    if str(sheet or "").strip().upper() == GENERAL:
        return ("EMERGENCIA", "URGENCIA", "CONSULTA")
    return ("EMERGENCIA", "CONSULTA")


def attention_type_for_sheet(kind: Any, sheet: Any) -> str:
    """The type an attention gets on this sheet; anything else counts as an emergency."""
    kind = str(kind or "").strip().upper()
    return kind if kind in attention_types_for_sheet(sheet) else "EMERGENCIA"


def current_area() -> str:
    return getattr(_thread, "area", None) or _session_area


def is_pediatric() -> bool:
    return current_area() == PEDIATRICS


def session_area() -> str:
    """Area of the signed-in user, whatever scope this thread is using."""
    return _session_area


def use_session_area(area: str) -> None:
    """Set the area of the signed-in user for every thread of this process."""
    global _session_area
    if area not in (GENERAL, PEDIATRICS):
        raise ValueError(f"Área desconocida: {area}")
    _session_area = area


def claim_process_area(area: str, general_data_root: Path) -> bool:
    """Give this process to one area; False when it already serves the other.

    Background threads of a closed session can outlive it, and the admission
    module fixes its local paths when it is imported, so one process must never
    serve both areas.
    """
    global _area_fixed
    if _area_fixed:
        return area == _session_area
    use_session_area(area)
    if area == PEDIATRICS:
        # The local replica is kept apart on a computer used by both areas.
        root = os.environ.get("EMERGENCIAS_DATA_DIR", "").strip() or general_data_root
        os.environ["EMERGENCIAS_DATA_DIR"] = str(Path(root) / PEDIATRICS)
    _area_fixed = True
    return True


@contextmanager
def area_scope(area: str):
    """Use another area in this thread only, for shared schema work or reports."""
    if area not in (GENERAL, PEDIATRICS):
        raise ValueError(f"Área desconocida: {area}")
    previous = getattr(_thread, "area", None)
    _thread.area = area
    try:
        yield
    finally:
        _thread.area = previous


def scoped_sql(query: Any, *, transaction_open: bool):
    """Prefix the first statement of a Pediatrics transaction with its path.

    Schema changes always run on the shared path: ``CREATE TABLE IF NOT EXISTS``
    would otherwise create an empty copy inside the Pediatrics schema.
    """
    if transaction_open or not is_pediatric():
        return query
    if isinstance(query, bytes):  # psycopg2.extras.execute_values
        return PEDIATRIC_PATH_SQL.encode("ascii") + query
    if not isinstance(query, str):
        raise TypeError("Pediatría necesita la consulta como texto.")
    return query if _DDL.search(query) else PEDIATRIC_PATH_SQL + query


def receipt_area_sql(alias: str = "") -> str:
    """Receipts the current area counts. Monthly ARS lists do not use it."""
    if is_pediatric():
        return "TRUE"  # The view in its schema already chooses them.
    return f"{alias + '.' if alias else ''}area<>'{PEDIATRICS}'"


def area_title(title: str) -> str:
    """Printed title that says which area a report belongs to."""
    return f"{title} · PEDIATRÍA" if is_pediatric() else title


def billable_attention_sql(alias: str) -> str:
    """Pediatrics counts the children of the general system but never bills them."""
    return f"NOT {alias}.mirrored" if is_pediatric() else "TRUE"


def age_in_months(age: Any, unit: Any) -> float | None:
    """Age as the admission form stores it: a number and D, M or years."""
    try:
        number = int(str(age).strip())
    except (TypeError, ValueError):
        return None
    if number < 0:
        return None
    letter = str(unit or "A").strip().upper()[:1]
    return number / 30 if letter == "D" else float(number if letter == "M" else number * 12)


def is_pediatric_age(age: Any, unit: Any) -> bool | None:
    months = age_in_months(age, unit)
    return None if months is None else months <= PEDIATRIC_MAX_MONTHS


def pediatric_age_problem(age: Any, unit: Any) -> str:
    """Why Pediatrics cannot take this age, or an empty text."""
    if not is_pediatric():
        return ""
    allowed = is_pediatric_age(age, unit)
    if allowed is None:
        return "La edad es obligatoria para registrar en Pediatría."
    return "" if allowed else AGE_IS_GENERAL


def pediatric_hours_problem(now: datetime | None = None) -> str:
    """Why Pediatrics cannot register a patient now, or an empty text."""
    moment = (now or datetime.now()).time()
    if not is_pediatric() or PEDIATRIC_OPENS <= moment < PEDIATRIC_CLOSES:
        return ""
    return REGISTER_IN_GENERAL
