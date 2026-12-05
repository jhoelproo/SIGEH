from contextlib import closing
from pathlib import Path

import psycopg2

from tests.test_billing_consistency_postgres import server as server


def test_billing_indexes_are_idempotent_and_used_without_changing_results(server):
    migration = (
        Path(__file__).resolve().parents[1]
        / "supabase/migrations/20261205132044_reduce_billing_disk_io.sql"
    ).read_text(encoding="utf8")
    audit = """
        SELECT id FROM admission_operational_audit
        WHERE operational_session_id='synthetic'
          AND details_json->'result'->>'old_turn_id'='7'
          AND event_type='TURN_HANDOFF_TRANSITION'
          AND details_json->>'status'='COMMITTED'
        ORDER BY id DESC LIMIT 1
    """
    receipt = "SELECT id FROM recibo_items WHERE recibo_id=7 ORDER BY id"
    with (
        closing(psycopg2.connect(server)) as connection,
        connection,
        connection.cursor() as cursor,
    ):
        cursor.execute("""
            CREATE TABLE public.admission_operational_audit (
                id bigint, operational_session_id text, event_type text, details_json jsonb
            );
            CREATE TABLE public.recibo_items (id bigint, recibo_id bigint);
            INSERT INTO public.admission_operational_audit
            SELECT n, 'synthetic', CASE WHEN n % 20 = 0 THEN 'TURN_HANDOFF_TRANSITION'
                   ELSE 'OTHER' END,
                   jsonb_build_object('status','COMMITTED','result',
                                      jsonb_build_object('old_turn_id',(n / 20)::text))
            FROM generate_series(1, 6000) n;
            INSERT INTO public.recibo_items
            SELECT n, (n - 1) / 4 + 1 FROM generate_series(1, 40000) n;
        """)
        for sql, expected in [
            (audit, [(140,)]),
            (receipt, [(25,), (26,), (27,), (28,)]),
        ]:
            cursor.execute(sql)
            assert cursor.fetchall() == expected

        for _ in range(2):
            cursor.execute(migration)
        cursor.execute("ANALYZE admission_operational_audit; ANALYZE recibo_items")

        for sql, expected, index in [
            (audit, [(140,)], "idx_admission_audit_committed_handoff_turn"),
            (receipt, [(25,), (26,), (27,), (28,)], "idx_recibo_items_recibo_id"),
        ]:
            cursor.execute("EXPLAIN (COSTS OFF) " + sql)
            assert any(index in row[0] for row in cursor.fetchall())
            cursor.execute(sql)
            assert cursor.fetchall() == expected
