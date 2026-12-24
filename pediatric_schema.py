"""Central tables of the Pediatrics area (see ``service_area``).

Only tables that belong to one turn or one attention are duplicated. A trigger
on the general table copies every paediatric attention into this schema, never
the other way round, so Pediatrics counts what the general system admits and
the general system never sees what Pediatrics admits. The copy runs on the
server and therefore also covers stations that have not been updated.
"""

from __future__ import annotations

import re
from typing import Any

from service_area import (
    PEDIATRIC_SCHEMA as S,
    RECEIPT_BELONGS_TO_GENERAL,
    ROLE_PEDIATRICS,
)

PEDIATRIC_SCHEMA_VERSION = 1

# Parents before children.
AREA_TABLES = (
    "admission_operational_identity",
    "admission_operational_sessions",
    "admission_operational_devices",
    "admission_operational_audit",
    "admission_operational_turn_intervals",
    "admission_sync_events",
    "admission_attention_projection",
    "admission_billing_claims",
    "admission_shift_inheritances",
    "admission_quick_list_dismissals",
    "admission_central_seeds",
    "billing_shift_closures",
    "billing_shift_closure_details",
    "billing_close_snapshots",
    "daily_reports",
    "report_history",
    "report_document_versions",
    "report_document_migration",
)

# The column default stamps every receipt with the area of the session that
# creates it, whichever module writes it.
RECEIPT_AREA_SQL = f"""
CREATE OR REPLACE FUNCTION public.sigeh_current_area() RETURNS TEXT
LANGUAGE sql STABLE AS
$$ SELECT CASE WHEN current_schema()='{S}' THEN 'PEDIATRIA' ELSE 'GENERAL' END $$;
ALTER TABLE public.recibos
  ADD COLUMN IF NOT EXISTS area TEXT NOT NULL DEFAULT public.sigeh_current_area();
CREATE INDEX IF NOT EXISTS idx_recibos_area_pediatria
  ON public.recibos(id) WHERE area='PEDIATRIA';
"""

_TABLES_SQL = (
    f"CREATE SCHEMA IF NOT EXISTS {S};\n"
    f"REVOKE ALL ON SCHEMA {S} FROM PUBLIC;\n"
    + "".join(
        f"CREATE TABLE IF NOT EXISTS {S}.{table} (LIKE public.{table} INCLUDING ALL);\n"
        f"ALTER TABLE {S}.{table} ENABLE ROW LEVEL SECURITY;\n"
        for table in AREA_TABLES
    )
    + f"""
CREATE SEQUENCE IF NOT EXISTS {S}.admission_sync_events_sequence_seq
  OWNED BY {S}.admission_sync_events.sequence;
ALTER TABLE {S}.admission_sync_events ALTER COLUMN sequence
  SET DEFAULT nextval('{S}.admission_sync_events_sequence_seq');
ALTER TABLE {S}.admission_attention_projection
  ADD COLUMN IF NOT EXISTS mirrored BOOLEAN NOT NULL DEFAULT FALSE;
CREATE TABLE IF NOT EXISTS {S}.mirror_errors(
  global_attention_id UUID PRIMARY KEY, error TEXT NOT NULL,
  failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
ALTER TABLE {S}.mirror_errors ENABLE ROW LEVEL SECURITY;
CREATE TABLE IF NOT EXISTS {S}.schema_version(
  singleton SMALLINT PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL);
ALTER TABLE {S}.schema_version ENABLE ROW LEVEL SECURITY;
INSERT INTO {S}.admission_operational_identity(singleton,operational_source_id)
  VALUES(1,gen_random_uuid()) ON CONFLICT DO NOTHING;

-- These events are never pruned; the patient directory stream is the shared one.
CREATE OR REPLACE VIEW {S}.admission_replication_event_floors
  WITH (security_invoker=true) AS
  SELECT stream_name,
         CASE WHEN stream_name='ATTENTION' THEN 0 ELSE minimum_available_sequence END
           AS minimum_available_sequence,
         CASE WHEN stream_name='ATTENTION' THEN 0 ELSE checkpoint_sequence END
           AS checkpoint_sequence,
         retention_days,updated_at,details_json
    FROM public.admission_replication_event_floors;

DO $$ BEGIN
  IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conname='pediatric_devices_session') THEN
    ALTER TABLE {S}.admission_operational_devices
      ADD CONSTRAINT pediatric_devices_session FOREIGN KEY(operational_session_id)
      REFERENCES {S}.admission_operational_sessions(operational_session_id) ON DELETE CASCADE;
    ALTER TABLE {S}.billing_shift_closure_details
      ADD CONSTRAINT pediatric_details_closure
      FOREIGN KEY(closure_source_instance_id,closure_turn_id)
      REFERENCES {S}.billing_shift_closures(source_instance_id,turn_id) ON DELETE RESTRICT;
  END IF;
END $$;
"""
)

# What Pediatrics may read: its own receipts and those the general system
# issued for a child it counts.
_RECEIPTS_VIEW_SQL = f"""
CREATE OR REPLACE VIEW {S}.recibos WITH (security_invoker=true) AS
  SELECT r.* FROM public.recibos r
   WHERE r.area='PEDIATRIA'
      OR EXISTS(SELECT 1 FROM {S}.admission_attention_projection p
                 WHERE p.global_attention_id=r.admission_global_attention_id AND p.mirrored);
"""

_TURN_SQL = f"""
CREATE OR REPLACE FUNCTION {S}.turn_day(moment TIMESTAMPTZ) RETURNS DATE
LANGUAGE sql STABLE AS
$$ SELECT ((moment AT TIME ZONE 'America/Santo_Domingo')-INTERVAL '8 hours')::DATE $$;

CREATE OR REPLACE FUNCTION {S}.turn_start(day DATE) RETURNS TIMESTAMPTZ
LANGUAGE sql STABLE AS
$$ SELECT (day+TIME '08:00') AT TIME ZONE 'America/Santo_Domingo' $$;

CREATE OR REPLACE FUNCTION {S}.turn_number(day DATE) RETURNS BIGINT
LANGUAGE sql IMMUTABLE AS
$$ SELECT (EXTRACT(YEAR FROM day)*10000+EXTRACT(MONTH FROM day)*100
           +EXTRACT(DAY FROM day))::BIGINT $$;

CREATE OR REPLACE FUNCTION {S}.copy_general_attention(attention UUID) RETURNS BOOLEAN
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE
  source public.admission_attention_projection%ROWTYPE;
  previous {S}.admission_attention_projection%ROWTYPE;
  target {S}.admission_attention_projection%ROWTYPE;
  belongs BOOLEAN; area_source UUID; session UUID; session_generation INTEGER;
  revision INTEGER; changes JSONB;
  ignored TEXT[] := ARRAY['server_revision','version','synced_at','latest_payload_json',
                          'operational_session_id','generation'];
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('sigeh-pediatric-copy:'||attention::TEXT));
  SELECT * INTO source FROM public.admission_attention_projection
   WHERE global_attention_id=attention;
  IF NOT FOUND THEN RETURN FALSE; END IF;
  SELECT * INTO previous FROM {S}.admission_attention_projection
   WHERE global_attention_id=attention;
  belongs := UPPER(COALESCE(source.specialty,'')) LIKE 'PED%';
  IF (previous.global_attention_id IS NULL AND NOT belongs)
     OR (previous.global_attention_id IS NOT NULL AND NOT previous.mirrored) THEN
    RETURN FALSE;
  END IF;
  SELECT operational_source_id INTO STRICT area_source
    FROM {S}.admission_operational_identity WHERE singleton=1;
  SELECT operational_session_id,generation INTO session,session_generation
    FROM {S}.admission_operational_sessions WHERE status='ACTIVE';
  changes := jsonb_build_object(
    'operational_source_id',area_source,
    'turn_id',{S}.turn_number({S}.turn_day(
      COALESCE(source.created_at_effective_utc,NOW()))),
    'operational_session_id',COALESCE(session,source.operational_session_id),
    'generation',COALESCE(session_generation,source.generation,1));
  IF NOT belongs THEN
    changes := changes || jsonb_build_object(
      'is_deleted',TRUE,'source_status','ANULADA',
      'deleted_at',NOW(),'delete_reason','Cambió de especialidad en el sistema general');
    IF previous.is_deleted THEN RETURN FALSE; END IF;
  END IF;
  target := jsonb_populate_record(
    NULL::{S}.admission_attention_projection,
    to_jsonb(source) || changes || jsonb_build_object('mirrored',TRUE));
  IF previous.global_attention_id IS NOT NULL
     AND to_jsonb(previous)-ignored = to_jsonb(target)-ignored THEN
    RETURN FALSE;
  END IF;
  revision := GREATEST(COALESCE(source.server_revision,1),
                       COALESCE(previous.server_revision,0)+1);
  target.server_revision := revision;
  target.version := revision;
  target.latest_payload_json := COALESCE(source.latest_payload_json,'{{}}'::JSONB)
    || changes || jsonb_build_object('registered_area','GENERAL','version',revision,
                                     'is_deleted',target.is_deleted);
  DELETE FROM {S}.admission_attention_projection WHERE global_attention_id=attention;
  INSERT INTO {S}.admission_attention_projection SELECT (target).*;
  INSERT INTO {S}.admission_sync_events(
    event_uuid,entity_type,entity_uuid,operation,payload_json,operational_session_id,
    generation,origin_device_id,base_version,resulting_version,operational_source_id,
    turn_id,origin_username,created_at_device,created_at_effective_utc,reconciliation_status)
  VALUES(gen_random_uuid(),'attention',attention,
    CASE WHEN target.is_deleted THEN 'DELETE' ELSE 'RECONCILE' END,
    target.latest_payload_json||jsonb_build_object(
      'global_attention_id',attention,'attention_id',target.attention_id,
      'legacy_attention_id',target.attention_id,'patient_id',target.patient_id,
      'legacy_patient_id',target.patient_id,
      'source_instance_id',target.source_instance_id,
      'legacy_source_instance_id',target.source_instance_id,
      'global_patient_id',COALESCE(target.global_patient_id::TEXT,''),
      'source_status',target.source_status,
      'deleted_at',target.deleted_at,'delete_reason',target.delete_reason),
    COALESCE(target.operational_session_id,gen_random_uuid()),
    COALESCE(target.generation,1),COALESCE(target.origin_device_id,'CENTRAL'),
    revision-1,revision,area_source,target.turn_id,target.admission_username,
    target.created_at_device,target.created_at_effective_utc,'DIRECT');
  RETURN TRUE;
END $$;

CREATE OR REPLACE FUNCTION {S}.mirror_general_attention() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF UPPER(COALESCE(NEW.specialty,'')) LIKE 'PED%' OR EXISTS(
    SELECT 1 FROM {S}.admission_attention_projection
     WHERE global_attention_id=NEW.global_attention_id) THEN
    PERFORM {S}.copy_general_attention(NEW.global_attention_id);
  END IF;
  RETURN NULL;
EXCEPTION WHEN OTHERS THEN
  -- The general admission must never fail because of this copy; the next
  -- turn opening retries it.
  INSERT INTO {S}.mirror_errors(global_attention_id,error)
    VALUES(NEW.global_attention_id,SQLSTATE||' '||SQLERRM)
    ON CONFLICT(global_attention_id) DO UPDATE SET error=EXCLUDED.error,failed_at=NOW();
  RETURN NULL;
END $$;

-- Deferred: one admission updates its row several times and only the state at
-- COMMIT matters.
DROP TRIGGER IF EXISTS sigeh_mirror_to_pediatrics ON public.admission_attention_projection;
CREATE CONSTRAINT TRIGGER sigeh_mirror_to_pediatrics
  AFTER INSERT OR UPDATE ON public.admission_attention_projection
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
  WHEN (NEW.global_attention_id IS NOT NULL)
  EXECUTE FUNCTION {S}.mirror_general_attention();

-- A copy only changes through copy_general_attention, which replaces the row.
CREATE OR REPLACE FUNCTION {S}.keep_general_copy() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END $$;
DROP TRIGGER IF EXISTS keep_general_copy ON {S}.admission_attention_projection;
CREATE TRIGGER keep_general_copy BEFORE UPDATE ON {S}.admission_attention_projection
  FOR EACH ROW WHEN (OLD.mirrored) EXECUTE FUNCTION {S}.keep_general_copy();

CREATE OR REPLACE FUNCTION {S}.copy_pending_attentions(since TIMESTAMPTZ) RETURNS INTEGER
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE item UUID; copied INTEGER := 0;
BEGIN
  FOR item IN
    SELECT p.global_attention_id FROM public.admission_attention_projection p
     WHERE p.global_attention_id IS NOT NULL AND p.created_at_effective_utc>=since
       AND UPPER(COALESCE(p.specialty,'')) LIKE 'PED%'
       AND NOT EXISTS(SELECT 1 FROM {S}.admission_attention_projection m
                       WHERE m.global_attention_id=p.global_attention_id)
    UNION SELECT global_attention_id FROM {S}.mirror_errors
  LOOP
    BEGIN
      IF {S}.copy_general_attention(item) THEN copied := copied+1; END IF;
      DELETE FROM {S}.mirror_errors WHERE global_attention_id=item;
    EXCEPTION WHEN OTHERS THEN
      UPDATE {S}.mirror_errors SET error=SQLSTATE||' '||SQLERRM,failed_at=NOW()
       WHERE global_attention_id=item;
    END;
  END LOOP;
  RETURN copied;
END $$;

-- Opens the day's turn and closes, at 8:00 exactly, every day left behind.
CREATE OR REPLACE FUNCTION {S}.open_turn(
  user_id TEXT, user_name TEXT, display_name TEXT,
  moment TIMESTAMPTZ DEFAULT NOW(), take_over BOOLEAN DEFAULT TRUE
) RETURNS BIGINT LANGUAGE plpgsql SET search_path={S},public,pg_temp AS $$
DECLARE
  current admission_operational_sessions%ROWTYPE;
  today DATE := turn_day(moment); open_day DATE; next_day DATE; closing TIMESTAMPTZ;
  transition UUID; holder_id TEXT; holder TEXT; holder_display TEXT;
BEGIN
  IF COALESCE(BTRIM(user_name),'')='' THEN RAISE EXCEPTION 'PEDIATRIC_USER_REQUIRED'; END IF;
  PERFORM pg_advisory_xact_lock(hashtext('admission-operational-session'));
  SELECT * INTO current FROM admission_operational_sessions
   WHERE status='ACTIVE' FOR UPDATE;
  IF current.operational_session_id IS NULL THEN
    PERFORM copy_pending_attentions(turn_start(today));
    INSERT INTO admission_operational_sessions(
      operational_session_id,active_username,active_user_id,active_user_display_name,
      primary_device_id,primary_login_session_id,turn_id,turn_code,turn_started_at,
      turn_ends_at,operational_source_id,status,generation,operational_revision)
    SELECT gen_random_uuid(),user_name,user_id,display_name,'','',turn_number(today),
           '8AM_8AM',turn_start(today),turn_start(today+1),operational_source_id,'ACTIVE',1,1
      FROM admission_operational_identity WHERE singleton=1
    RETURNING * INTO current;
    INSERT INTO admission_operational_turn_intervals(
      operational_session_id,generation,turn_id,active_user_id,active_username,
      started_at,nominal_ends_at,production_epoch_id)
    VALUES(current.operational_session_id,1,current.turn_id,user_id,user_name,
           turn_start(today),turn_start(today+1),current.production_epoch_id);
    RETURN current.turn_id;
  END IF;
  open_day := to_date(current.turn_id::TEXT,'YYYYMMDD');
  IF open_day>=today THEN
    -- Another paediatric biller signed in: same day, same turn, new operator.
    IF take_over AND current.active_username IS DISTINCT FROM user_name THEN
      UPDATE admission_operational_sessions SET
        active_user_id=user_id,active_username=user_name,
        active_user_display_name=display_name,changed_by=user_name,
        operational_revision=operational_revision+1,updated_at=NOW()
       WHERE operational_session_id=current.operational_session_id;
      UPDATE admission_operational_turn_intervals SET
        active_user_id=user_id,active_username=user_name
       WHERE operational_session_id=current.operational_session_id
         AND generation=current.generation;
    END IF;
    RETURN current.turn_id;
  END IF;
  PERFORM copy_pending_attentions(turn_start(open_day));
  WHILE open_day<today LOOP
    -- A day without a paediatric biller still has the children of the general
    -- system, so it gets its own closure; a long absence is not replayed.
    next_day := GREATEST(open_day+1,today-31);
    closing := turn_start(open_day+1);
    IF next_day=today THEN
      holder_id := user_id; holder := user_name; holder_display := display_name;
    ELSE
      holder_id := ''; holder := 'SIN FACTURADOR'; holder_display := 'SIN FACTURADOR';
    END IF;
    UPDATE admission_operational_turn_intervals SET ended_at=COALESCE(ended_at,closing)
     WHERE operational_session_id=current.operational_session_id
       AND generation=current.generation;
    INSERT INTO admission_operational_turn_intervals(
      operational_session_id,generation,turn_id,active_user_id,active_username,
      started_at,nominal_ends_at,production_epoch_id)
    VALUES(current.operational_session_id,current.generation+1,turn_number(next_day),
           holder_id,holder,turn_start(next_day),turn_start(next_day+1),
           current.production_epoch_id);
    transition := gen_random_uuid();
    INSERT INTO admission_operational_audit(
      operational_session_id,event_type,device_id,username,generation,transition_id,
      details_json)
    VALUES(current.operational_session_id,'TURN_HANDOFF_TRANSITION',
      current.primary_device_id,current.active_username,current.generation+1,transition,
      jsonb_build_object('status','COMMITTED',
        'request',jsonb_build_object('transition_id',transition,
          'transition_type','ADMIN_TURN_OVERRIDE','trigger','PEDIATRIC_DAILY_CUT',
          'operational_session_id',current.operational_session_id,
          'operational_source_id',current.operational_source_id,
          'previous_turn_id',current.turn_id,'previous_generation',current.generation),
        'result',jsonb_build_object('old_turn_id',current.turn_id,
          'new_turn_id',turn_number(next_day),'old_generation',current.generation,
          'new_generation',current.generation+1)));
    UPDATE admission_operational_sessions SET
      turn_id=turn_number(next_day),turn_code='8AM_8AM',
      turn_started_at=turn_start(next_day),turn_ends_at=turn_start(next_day+1),
      active_user_id=holder_id,active_username=holder,active_user_display_name=holder_display,
      generation=generation+1,operational_revision=operational_revision+1,
      changed_by=user_name,change_reason='Corte diario de Pediatría',updated_at=NOW()
     WHERE operational_session_id=current.operational_session_id
    RETURNING * INTO current;
    open_day := next_day;
  END LOOP;
  RETURN current.turn_id;
END $$;
"""


def _function_definition(con: Any, name: str) -> str:
    row = con.execute(
        "SELECT pg_get_functiondef(to_regproc(%s))", (f"public.{name}",)
    ).fetchone()
    if not row or not row[0]:
        raise RuntimeError(f"Falta la función central {name}.")
    return str(row[0])


def _area_function(con: Any, name: str) -> str:
    """The same server function, reading the Pediatrics tables."""
    text = _function_definition(con, name)
    text, renamed = re.subn(
        rf"FUNCTION public\.{name}\(", f"FUNCTION {S}.{name}(", text, count=1
    )
    text, moved = re.subn(
        r"SET search_path TO '?public'?, '?pg_temp'?",
        f"SET search_path TO '{S}', 'public', 'pg_temp'",
        text,
        count=1,
    )
    if not renamed or not moved:
        raise RuntimeError(f"La función central {name} cambió de forma.")
    # The general closure leaves out the receipts this one must include.
    return text.replace("r.area<>'PEDIATRIA'", "TRUE")


def copy_area_function(con: Any, name: str) -> None:
    con.execute(_area_function(con, name).replace("%", "%%"), ())


def _missing_columns(con: Any) -> list:
    return con.execute(
        """SELECT a.attrelid::regclass::TEXT,quote_ident(a.attname),
                  format_type(a.atttypid,a.atttypmod),pg_get_expr(d.adbin,d.adrelid)
             FROM pg_attribute a
             LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
            WHERE a.attrelid=ANY(%s::TEXT[]::regclass[]) AND a.attnum>0
              AND NOT a.attisdropped AND a.attgenerated=''
              AND NOT EXISTS(
                SELECT 1 FROM pg_attribute b
                 WHERE b.attrelid=to_regclass(%s||a.attrelid::regclass::TEXT)
                   AND b.attname=a.attname AND NOT b.attisdropped)""",
        ([f"public.{table}" for table in AREA_TABLES], f"{S}."),
    ).fetchall()


def _copy_missing_columns(con: Any) -> None:
    for table, column, kind, default in _missing_columns(con):
        name = str(table).rpartition(".")[2]
        con.execute(
            f"ALTER TABLE {S}.{name} ADD COLUMN IF NOT EXISTS {column} {kind}"
            + (f" DEFAULT {default}" if default else "")
        )


def _install_triggers(con: Any) -> None:
    for name in ("sigeh_capture_billing_close", "trash_receipt_for_cancelled_admission"):
        copy_area_function(con, name)
    con.execute(
        f"""
DROP TRIGGER IF EXISTS sigeh_capture_billing_close ON {S}.admission_operational_audit;
CREATE TRIGGER sigeh_capture_billing_close AFTER INSERT OR UPDATE
  ON {S}.admission_operational_audit FOR EACH ROW
  EXECUTE FUNCTION {S}.sigeh_capture_billing_close();
DROP TRIGGER IF EXISTS sigeh_keep_billing_close_immutable ON {S}.billing_close_snapshots;
CREATE TRIGGER sigeh_keep_billing_close_immutable BEFORE UPDATE OR DELETE
  ON {S}.billing_close_snapshots FOR EACH ROW
  EXECUTE FUNCTION public.sigeh_keep_billing_close_immutable();
-- Whatever screen asks for it, Pediatrics only reads the receipts of general.
CREATE OR REPLACE FUNCTION {S}.keep_general_receipt() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '{RECEIPT_BELONGS_TO_GENERAL}';
END $$;
DROP TRIGGER IF EXISTS trg_pediatrics_keeps_general_receipt ON public.recibos;
CREATE TRIGGER trg_pediatrics_keeps_general_receipt BEFORE UPDATE OR DELETE
  ON public.recibos FOR EACH ROW
  WHEN (OLD.area<>'PEDIATRIA' AND public.sigeh_current_area()='PEDIATRIA')
  EXECUTE FUNCTION {S}.keep_general_receipt();
DROP TRIGGER IF EXISTS trg_report_document_version_immutable
  ON {S}.report_document_versions;
CREATE TRIGGER trg_report_document_version_immutable BEFORE UPDATE OR DELETE
  ON {S}.report_document_versions FOR EACH ROW
  EXECUTE FUNCTION public.enforce_report_document_version_immutable();
DROP TRIGGER IF EXISTS trg_admission_cancellation_receipt_trash
  ON {S}.admission_attention_projection;
-- Not for copies: the general system decides about their receipts.
CREATE TRIGGER trg_admission_cancellation_receipt_trash AFTER INSERT OR UPDATE
  ON {S}.admission_attention_projection FOR EACH ROW WHEN (NOT NEW.mirrored)
  EXECUTE FUNCTION {S}.trash_receipt_for_cancelled_admission();
DROP TRIGGER IF EXISTS trg_sigeh_bind_active_epoch ON {S}.admission_operational_sessions;
CREATE TRIGGER trg_sigeh_bind_active_epoch BEFORE INSERT OR UPDATE OF status
  ON {S}.admission_operational_sessions FOR EACH ROW
  EXECUTE FUNCTION public.sigeh_bind_active_operational_epoch();
DROP TRIGGER IF EXISTS trg_admission_sync_events_commit_order ON {S}.admission_sync_events;
CREATE CONSTRAINT TRIGGER trg_admission_sync_events_commit_order
  AFTER INSERT ON {S}.admission_sync_events DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION public.sigeh_commit_ordered_event_sequence();
"""
    )


def _allow_role(con: Any) -> None:
    con.execute("ALTER TABLE public.users DROP CONSTRAINT IF EXISTS users_role_check")
    con.execute(
        "ALTER TABLE public.users ADD CONSTRAINT users_role_check CHECK(role IN ("
        "'auxiliar','administrador','facturador de auditoria',"
        f"'auditoria medica y cuentas','{ROLE_PEDIATRICS}'))"
    )


def installed_version(con: Any) -> int:
    row = con.execute("SELECT to_regclass(%s)", (f"{S}.schema_version",)).fetchone()
    if not row or not row[0]:
        return 0
    row = con.execute(f"SELECT version FROM {S}.schema_version").fetchone()
    return int(row[0]) if row else 0


def is_current(con: Any) -> bool:
    """A later update may add columns to the general tables: copy them too."""
    if installed_version(con) < PEDIATRIC_SCHEMA_VERSION or _missing_columns(con):
        return False
    row = con.execute(
        """SELECT COUNT(*) FILTER (WHERE attrelid='public.recibos'::regclass)
                  =COUNT(*) FILTER (WHERE attrelid=to_regclass(%s))
             FROM pg_attribute
            WHERE attrelid IN ('public.recibos'::regclass,to_regclass(%s))
              AND attnum>0 AND NOT attisdropped""",
        (f"{S}.recibos", f"{S}.recibos"),
    ).fetchone()
    return bool(row[0])


def install(con: Any) -> None:
    """Create or bring up to date the area, in the caller's transaction."""
    from billing_close_store import install_close_snapshot_schema

    install_close_snapshot_schema(con)
    con.execute(_TABLES_SQL)
    _copy_missing_columns(con)
    con.execute(_RECEIPTS_VIEW_SQL)
    con.execute(_TURN_SQL)
    _install_triggers(con)
    _allow_role(con)
    con.execute(
        f"INSERT INTO {S}.schema_version VALUES(1,%s) "
        "ON CONFLICT(singleton) DO UPDATE SET version=EXCLUDED.version",
        (PEDIATRIC_SCHEMA_VERSION,),
    )
