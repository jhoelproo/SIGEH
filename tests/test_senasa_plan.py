"""Plan amounts follow the example authorization shown by SENASA."""

from decimal import Decimal

import pytest

from senasa_plan import (
    insurer_has_plan,
    plan_change_details,
    plan_line_name,
    plan_total,
    validate_plan_lines,
    without_plan,
)

PENSIONED = "SENASA PENSIONADOS"


def line(category, name, price, quantity=1):
    return (category, name, price, quantity, price * quantity, "")


HEMOGRAM = line("Laboratorios", "HEMOGRAMA", 86.94)
HEMOGRAM_PLAN = line("Laboratorios", plan_line_name("HEMOGRAMA"), 113.42)


@pytest.mark.parametrize(
    "ars,coverage,expected",
    [
        ("SENASA PENSIONADOS", "ASEGURADO", True),
        ("SENASA CONTRIBUTIVO", "ASEGURADO", True),
        ("HUMANO", "ASEGURADO", False),
        ("SENASA SUBSIDIADO", "ASEGURADO", False),
        ("", "ASEGURADO", False),
        # Direct payments use the Contributivo tariff but have no plan.
        ("SENASA CONTRIBUTIVO", "NO_ASEGURADO", False),
        ("SENASA CONTRIBUTIVO", "EXTRANJERO", False),
    ],
)
def test_only_insured_senasa_patients_have_a_plan(ars, coverage, expected):
    assert insurer_has_plan(ars, coverage) is expected


def test_valid_amounts_for_room_services_and_groups():
    validate_plan_lines(
        PENSIONED,
        "ASEGURADO",
        460,
        [
            HEMOGRAM,
            HEMOGRAM_PLAN,
            line("Medicamentos", "DICLOFENAC", 10, 2),
            line("Medicamentos", plan_line_name("Medicamentos"), 5),
            line("Procedimientos", plan_line_name("Sala"), 40),
        ],
    )


@pytest.mark.parametrize(
    "ars,coverage,room,items",
    [
        ("HUMANO", "ASEGURADO", 0, [HEMOGRAM, HEMOGRAM_PLAN]),
        ("SENASA CONTRIBUTIVO", "NO_ASEGURADO", 0, [HEMOGRAM, HEMOGRAM_PLAN]),
        (PENSIONED, "ASEGURADO", 460, [HEMOGRAM_PLAN]),
        (PENSIONED, "ASEGURADO", 0, [HEMOGRAM, HEMOGRAM_PLAN, HEMOGRAM_PLAN]),
        (
            PENSIONED,
            "ASEGURADO",
            0,
            [HEMOGRAM, line("Laboratorios", plan_line_name("HEMOGRAMA"), 1, 2)],
        ),
        (
            PENSIONED,
            "ASEGURADO",
            0,
            [HEMOGRAM, line("Laboratorios", plan_line_name("HEMOGRAMA"), 0)],
        ),
        (
            PENSIONED,
            "ASEGURADO",
            0,
            [HEMOGRAM, line("Procedimientos", plan_line_name("Sala"), 40)],
        ),
    ],
)
def test_amounts_without_plan_or_charge_are_rejected(ars, coverage, room, items):
    with pytest.raises(ValueError):
        validate_plan_lines(ars, coverage, room, items)


def test_receipts_without_plan_are_not_restricted():
    validate_plan_lines("HUMANO", "ASEGURADO", 0, [HEMOGRAM])


def test_plan_is_separated_from_the_tariff():
    items = [HEMOGRAM, HEMOGRAM_PLAN]
    assert without_plan(items) == [HEMOGRAM]
    assert plan_total(items) == Decimal("113.42")


def test_history_details_only_when_amounts_change():
    stored = {("Laboratorios", plan_line_name("HEMOGRAMA")): Decimal("113.42")}
    assert plan_change_details(stored, [HEMOGRAM, HEMOGRAM_PLAN]) == ""
    assert plan_change_details({}, [HEMOGRAM]) == ""
    assert "HEMOGRAMA RD$ 113.42" in plan_change_details({}, [HEMOGRAM, HEMOGRAM_PLAN])
    assert "plan nuevo RD$ 0.00" in plan_change_details(stored, [HEMOGRAM])
