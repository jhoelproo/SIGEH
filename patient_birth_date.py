"""Patient birth date: parsing, storage format and age at the time of care.

Age used to be typed at every visit, so it went stale between visits. The
birth date is stored once per patient and the age is derived from it.

Stored as ISO ``YYYY-MM-DD``; shown and typed as ``DD/MM/AAAA``. The age keeps
the units the admission sheets already use: Días under one month, Meses under
one year, Años from then on.
"""

from __future__ import annotations

import re
from datetime import date

MAX_AGE_YEARS = 130
_TYPED = re.compile(r"^\s*(\d{1,2})[/\-. ](\d{1,2})[/\-. ](\d{4})\s*$")
_DIGITS = re.compile(r"^\s*(\d{2})(\d{2})(\d{4})\s*$")
_ISO = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")


class BirthDateError(ValueError):
    """The typed birth date cannot be used; the message is shown to staff."""


def parse_birth_date(text: object, *, today: date | None = None) -> date | None:
    """Typed DD/MM/AAAA (or stored ISO) to a date; None when empty.

    Raises BirthDateError with a Spanish message for a wrong or impossible date.
    """
    value = str(text or "").strip()
    if not value:
        return None
    match = _TYPED.match(value) or _DIGITS.match(value)
    if match:
        day, month, year = (int(part) for part in match.groups())
    else:
        iso = _ISO.match(value)
        if not iso:
            raise BirthDateError(
                "Escriba la fecha de nacimiento como DD/MM/AAAA, por ejemplo 05/03/1990."
            )
        year, month, day = (int(part) for part in iso.groups())
    try:
        born = date(year, month, day)
    except ValueError:
        raise BirthDateError("La fecha de nacimiento no existe en el calendario.") from None
    reference = today or date.today()
    if born > reference:
        raise BirthDateError("La fecha de nacimiento no puede ser posterior a hoy.")
    if age_parts(born, reference)[0] > MAX_AGE_YEARS:
        raise BirthDateError(
            f"La fecha de nacimiento indica más de {MAX_AGE_YEARS} años; revísela."
        )
    return born


def stored_birth_date(value: object) -> str:
    """ISO text for storage, or "" when the value is empty or unusable.

    Never raises: synchronized data from other stations must not stop an
    attention from being applied.
    """
    if isinstance(value, date):
        return value.isoformat()
    try:
        born = parse_birth_date(value)
    except BirthDateError:
        return ""
    return born.isoformat() if born else ""


def display_birth_date(value: object) -> str:
    """DD/MM/AAAA for the form, or "" when there is no usable date."""
    iso = stored_birth_date(value)
    if not iso:
        return ""
    year, month, day = iso.split("-")
    return f"{day}/{month}/{year}"


def age_parts(born: date, today: date) -> tuple[int, int, int]:
    """Completed (years, months, days) between two dates."""
    years = today.year - born.year
    months = today.month - born.month
    days = today.day - born.day
    if days < 0:
        months -= 1
        previous_month = today.month - 1 or 12
        previous_year = today.year if today.month != 1 else today.year - 1
        days += _days_in_month(previous_year, previous_month)
    if months < 0:
        years -= 1
        months += 12
    return years, months, days


def age_at(born: date, today: date | None = None) -> tuple[int, str]:
    """Age and unit as the admission sheets record them (Días/Meses/Años)."""
    reference = today or date.today()
    years, months, _days = age_parts(born, reference)
    if years >= 1:
        return years, "Años"
    if months >= 1:
        return months, "Meses"
    return (reference - born).days, "Días"


def _days_in_month(year: int, month: int) -> int:
    following = date(year + (month == 12), month % 12 + 1, 1)
    return (following - date(year, month, 1)).days
