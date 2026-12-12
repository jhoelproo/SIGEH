"""What a SENASA plan pays on top of the PDSS tariff.

Each amount is stored as one more receipt line, named after the charge it
complements. Totals, monthly lists, offline receipts and stations that still
run an older version therefore add it up without knowing about it.
"""

from admission_contract import canonicalize_ars
from billing_money import money, sum_money
from self_pay_billing import is_self_pay

PLAN_INSURERS = ("SENASA PENSIONADOS", "SENASA CONTRIBUTIVO")
PLAN_PREFIX = "Plan SENASA: "
ROOM_CONCEPT = "Sala"
ROOM_CATEGORY = "Procedimientos"
# SENASA shows one line for all the medicines and another for all the materials.
GROUPED_CATEGORIES = ("Medicamentos", "Materiales")


def insurer_has_plan(ars, coverage) -> bool:
    return not is_self_pay(coverage) and canonicalize_ars(ars) in PLAN_INSURERS


def is_plan_line(name) -> bool:
    return str(name or "").startswith(PLAN_PREFIX)


def plan_line_name(concept) -> str:
    return PLAN_PREFIX + str(concept)


def without_plan(items) -> list:
    return [item for item in items if not is_plan_line(item[1])]


def plan_total(items):
    return sum_money(item[4] for item in items if is_plan_line(item[1]))


def validate_plan_lines(ars, coverage, room, items) -> None:
    """Reject plan amounts without a plan insurer or without their charge."""
    lines = [item for item in items if is_plan_line(item[1])]
    if not lines:
        return
    if not insurer_has_plan(ars, coverage):
        raise ValueError(
            "Los montos del plan solo aplican a SENASA Pensionados y SENASA Contributivo."
        )
    charges = _charges(room, items)
    seen = set()
    for category, name, price, quantity, _total, *_rest in lines:
        concept = name[len(PLAN_PREFIX) :]
        if (category, concept) not in charges:
            raise ValueError(
                f"El monto del plan de «{concept}» ya no tiene su cargo en el recibo. "
                "Abra «Montos del plan» y aplique los montos de nuevo."
            )
        if (category, concept) in seen or int(quantity) != 1 or money(price) <= 0:
            raise ValueError(f"El monto del plan de «{concept}» no es válido.")
        seen.add((category, concept))


def _charges(room, items):
    charges = {
        (item[0], item[0] if item[0] in GROUPED_CATEGORIES else item[1])
        for item in without_plan(items)
    }
    if money(room) > 0:
        charges.add((ROOM_CATEGORY, ROOM_CONCEPT))
    return charges


def stored_plan_amounts(connection, receipt_id) -> dict:
    rows = connection.execute(
        "SELECT categoria,nombre,total FROM recibo_items WHERE recibo_id=%s",
        (int(receipt_id),),
    ).fetchall()
    return {
        (row["categoria"], row["nombre"]): money(row["total"])
        for row in rows
        if is_plan_line(row["nombre"])
    }


def plan_change_details(previous, items) -> str:
    """Describe the new amounts for the action history; empty if unchanged."""
    current = {
        (item[0], item[1]): money(item[4]) for item in items if is_plan_line(item[1])
    }
    if current == previous:
        return ""
    amounts = "; ".join(
        f"{name[len(PLAN_PREFIX) :]} RD$ {amount:,.2f}"
        for (_category, name), amount in current.items()
    )
    return (
        f"plan anterior RD$ {sum_money(previous.values()):,.2f}; "
        f"plan nuevo RD$ {sum_money(current.values()):,.2f}"
        + (f" ({amounts})" if amounts else "")
    )
