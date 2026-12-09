"""Birth date parsing and the age it produces (Días / Meses / Años)."""

from __future__ import annotations

from datetime import date

import pytest

from patient_birth_date import (
    BirthDateError,
    age_at,
    display_birth_date,
    parse_birth_date,
    stored_birth_date,
)

TODAY = date(2026, 12, 7)


@pytest.mark.parametrize(
    "typed",
    ["05/03/1990", "5/3/1990", "05-03-1990", "05.03.1990", "05031990", " 05/03/1990 ", "1990-03-05"],
)
def test_typed_formats_are_accepted(typed):
    assert parse_birth_date(typed, today=TODAY) == date(1990, 3, 5)


def test_empty_means_not_provided():
    assert parse_birth_date("", today=TODAY) is None
    assert parse_birth_date(None, today=TODAY) is None


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ("31/02/2020", "no existe"),
        ("29/02/2023", "no existe"),
        ("08/12/2026", "posterior a hoy"),
        ("01/01/1890", "más de 130 años"),
        ("1990", "DD/MM/AAAA"),
        ("05/03/90", "DD/MM/AAAA"),
        ("hoy", "DD/MM/AAAA"),
    ],
)
def test_wrong_dates_are_explained(typed, message):
    with pytest.raises(BirthDateError, match=message):
        parse_birth_date(typed, today=TODAY)


@pytest.mark.parametrize(
    ("born", "expected"),
    [
        (date(2026, 12, 7), (0, "Días")),
        (date(2026, 11, 20), (17, "Días")),
        (date(2026, 11, 7), (1, "Meses")),
        (date(2026, 1, 8), (10, "Meses")),
        (date(2025, 12, 8), (11, "Meses")),
        (date(2025, 12, 7), (1, "Años")),
        (date(1990, 12, 7), (36, "Años")),
        (date(1990, 12, 8), (35, "Años")),
    ],
)
def test_age_uses_the_units_of_the_admission_sheets(born, expected):
    assert age_at(born, TODAY) == expected


def test_leap_day_birthdays_turn_a_year_older_on_march_first():
    born = date(2024, 2, 29)
    assert age_at(born, date(2025, 2, 28)) == (11, "Meses")
    assert age_at(born, date(2025, 3, 1)) == (1, "Años")


def test_month_ends_do_not_skip_a_month():
    assert age_at(date(2026, 1, 31), date(2026, 2, 28)) == (28, "Días")
    assert age_at(date(2026, 1, 31), date(2026, 3, 1)) == (1, "Meses")


def test_storage_and_display_round_trip():
    assert stored_birth_date("05/03/1990") == "1990-03-05"
    assert stored_birth_date(date(1990, 3, 5)) == "1990-03-05"
    assert display_birth_date("1990-03-05") == "05/03/1990"
    assert display_birth_date("1990-03-05T00:00:00") == "05/03/1990"


@pytest.mark.parametrize("value", ["", None, "basura", "2099-01-01", "31/02/2020"])
def test_unusable_synchronized_values_are_dropped_not_raised(value):
    assert stored_birth_date(value) == ""
    assert display_birth_date(value) == ""
