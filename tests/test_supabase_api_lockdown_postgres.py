"""ops/supabase scripts close the public API without breaking SIGEH (disposable PostgreSQL)."""

from __future__ import annotations

from pathlib import Path

import psycopg2
import pytest

from tests.test_billing_consistency_postgres import server as server  # noqa: F401

SCRIPTS = Path(__file__).resolve().parents[1] / "ops" / "supabase"
OWNER = "sigeh_owner_test"


def _run(dsn, sql, params=None):
    # No params: the scripts' format('%I') must reach PostgreSQL untouched.
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall() if cursor.description else None
    connection.close()
    return rows


@pytest.fixture
def supabase_like(server):
    """A non-superuser owner, Supabase's API roles and their default grants."""
    _run(
        server,
        f"""DROP SCHEMA public CASCADE; CREATE SCHEMA public;
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon; END IF;
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated; END IF;
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='other_owner_test') THEN CREATE ROLE other_owner_test; END IF;
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{OWNER}') THEN CREATE ROLE {OWNER} LOGIN; END IF;
        END $$;
        GRANT ALL ON SCHEMA public TO {OWNER}, other_owner_test;
        GRANT USAGE ON SCHEMA public TO anon, authenticated;""",
    )
    owner = server.replace("user=tester", f"user={OWNER}")
    _run(
        owner,
        """ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated;
        ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated;
        CREATE TABLE recibos(id SERIAL PRIMARY KEY, patient_name TEXT);
        INSERT INTO recibos(patient_name) VALUES ('PACIENTE SINTETICA');
        CREATE VIEW recibos_resumen AS SELECT count(*) AS total FROM recibos;
        CREATE FUNCTION enviar_derivacion() RETURNS INTEGER LANGUAGE sql
            SECURITY DEFINER AS 'SELECT count(*)::INTEGER FROM recibos';
        GRANT EXECUTE ON FUNCTION enviar_derivacion() TO anon, authenticated;""",
    )
    _run(
        server,
        "CREATE TABLE ajena(id INTEGER); ALTER TABLE ajena OWNER TO other_owner_test;"
        "GRANT SELECT ON ajena TO anon;",
    )
    return owner


def _privileges(dsn, role, relation):
    return _run(
        dsn,
        """SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p
            WHERE has_table_privilege(%s, %s, p)""",
        (role, relation),
    )


def test_audit_reports_the_exposure_and_changes_nothing(supabase_like):
    audit = (SCRIPTS / "01_auditar_accesos.sql").read_text(encoding="utf-8")
    with psycopg2.connect(supabase_like) as connection, connection.cursor() as cursor:
        cursor.execute(audit.split("-- 3.")[1].split("-- 4.")[0].split("\n", 1)[1])
        exposed, total = cursor.fetchone()
    connection.close()
    assert (exposed, total) == (2, 2)
    _run(supabase_like, audit)  # whole script runs end to end
    assert _privileges(supabase_like, "anon", "recibos")


def test_lockdown_closes_the_api_and_keeps_sigeh_working(server, supabase_like):
    lockdown = (SCRIPTS / "02_cerrar_api_publica.sql").read_text(encoding="utf-8")
    _run(supabase_like, lockdown)
    _run(supabase_like, lockdown)  # idempotent

    for role in ("anon", "authenticated"):
        assert _privileges(server, role, "recibos") == []
        assert _privileges(server, role, "recibos_resumen") == []
        assert _run(
            server,
            "SELECT has_sequence_privilege(%s,'recibos_id_seq','USAGE')",
            (role,),
        ) == [(False,)]
        # The RPC used by Ginecología keeps working.
        assert _run(
            server,
            "SELECT has_function_privilege(%s,'enviar_derivacion()','EXECUTE')",
            (role,),
        ) == [(True,)]
    assert _run(
        server, "SELECT relrowsecurity FROM pg_class WHERE oid='recibos'::regclass"
    ) == [(True,)]

    # Another owner's table is reported, not changed.
    assert _privileges(server, "anon", "ajena") == [("SELECT",)]

    # SIGEH, as the owner, still reads, writes and evolves its schema.
    _run(
        supabase_like,
        "INSERT INTO recibos(patient_name) VALUES ('OTRA');"
        "ALTER TABLE recibos ADD COLUMN IF NOT EXISTS nota TEXT;",
    )
    assert _run(supabase_like, "SELECT count(*) FROM recibos") == [(2,)]
    assert _run(supabase_like, "SELECT enviar_derivacion()") == [(2,)]

    # A table created later is not opened to the API again ...
    _run(supabase_like, "CREATE TABLE nueva(id INTEGER)")
    assert _privileges(server, "anon", "nueva") == []

    # ... and a grant added by mistake still shows no rows (RLS).
    _run(supabase_like, "GRANT SELECT ON recibos TO anon")
    assert _run(server, "SET ROLE anon; SELECT count(*) FROM recibos") == [(0,)]
