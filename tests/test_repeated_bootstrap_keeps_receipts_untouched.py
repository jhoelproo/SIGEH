"""Repeating the central migration must not rewrite stored receipts."""

import CALCULOS_QT as app
from tests import test_integral_emergency_to_monthly_list as integration


def _row_versions():
    with app.db_connect() as con:
        return [
            tuple(row)
            for row in con.execute(
                "SELECT numero,dedup_key,ctid::TEXT,xmin::TEXT FROM recibos ORDER BY numero"
            ).fetchall()
        ]


def test_second_bootstrap_does_not_rewrite_receipts_without_key():
    fixture = integration.IntegralEmergencyToMonthlyListTests(
        "test_emergency_to_audit_to_monthly_ars_list"
    )
    fixture.setUp()
    try:
        with app.db_connect() as con:
            for number, name in ((1, ""), (2, "PACIENTE SINTETICO")):
                con.execute(
                    """INSERT INTO recibos(numero,fecha,nombre,ars,total,created_at)
                       VALUES(%s,'2026-12-01',%s,'HUMANO',0,'2026-12-01 08:00:00')""",
                    (number, name),
                )
        # The first repetition may normalize the synthetic rows.
        app.db_init()
        before = _row_versions()
        assert [row[1] is None for row in before] == [True, False]

        app.db_init()

        assert _row_versions() == before
    finally:
        fixture.tearDown()
