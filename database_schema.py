"""Database schema: the tables SIGEH creates and upgrades when it starts.

Moved out of CALCULOS_QT.py unchanged in behaviour: the base ``SCHEMA``, the
indexes that run after the column upgrades, the idempotent ``_apply_*``
migrations and ``db_init``, which runs them in order. They still use the
connection, paths, log and helpers that live in CALCULOS_QT and reach them as
``app.<name>``: CALCULOS_QT binds its own module object with
``bind_application`` before it imports these names. This module cannot simply
``import CALCULOS_QT``: the executable runs that file as ``__main__``, so the
import would load a second copy with its own connection pool and state. Going
through the module object also keeps tests that patch ``CALCULOS_QT.<name>``
effective here.
"""

import os
import sys
from pathlib import Path
from types import ModuleType

from service_area import PEDIATRIC_SCHEMA

app: ModuleType | None = None


def bind_application(module: ModuleType) -> None:
    """Give this module the CALCULOS_QT module whose helpers it calls."""
    global app
    app = module


SCHEMA = """
CREATE TABLE IF NOT EXISTS ars(
  id SERIAL PRIMARY KEY,
  nombre TEXT UNIQUE NOT NULL,
  sala_emergencia REAL NOT NULL DEFAULT 0,
  consulta_price REAL NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1,
  billing_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  suppress_honorarium_prompt BOOLEAN NOT NULL DEFAULT FALSE,
  honorarium_prompt_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  honorarium_prompt_updated_at TIMESTAMPTZ,
  honorarium_prompt_updated_by TEXT
);
CREATE TABLE IF NOT EXISTS universal_items(
  id SERIAL PRIMARY KEY,
  categoria TEXT CHECK(categoria IN ('Medicamentos','Materiales')) NOT NULL,
  nombre TEXT NOT NULL,
  precio REAL NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  UNIQUE(categoria, nombre)
);
CREATE TABLE IF NOT EXISTS ars_items(
  id SERIAL PRIMARY KEY,
  ars_id INTEGER NOT NULL REFERENCES ars(id) ON DELETE CASCADE,
  categoria TEXT CHECK(categoria IN ('Laboratorios','Imágenes','Procedimientos','Honorarios')) NOT NULL,
  nombre TEXT NOT NULL,
  precio REAL NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  UNIQUE(ars_id, categoria, nombre)
);
CREATE TABLE IF NOT EXISTS users(
  id SERIAL PRIMARY KEY,
  full_name TEXT NOT NULL,
  username TEXT UNIQUE NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('auxiliar','administrador','facturador de auditoria','auditoria medica y cuentas')) DEFAULT 'auxiliar',
  password_hash TEXT NOT NULL,
  password_salt TEXT NOT NULL,
  security_question TEXT NOT NULL,
  security_answer_hash TEXT NOT NULL,
  security_answer_salt TEXT NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  last_login TEXT
);
CREATE TABLE IF NOT EXISTS recibos(
  id SERIAL PRIMARY KEY,
  numero INTEGER NOT NULL UNIQUE,
  nombre TEXT,
  fecha TEXT,
  dx TEXT,
  ars TEXT,
  tipo_cobertura TEXT NOT NULL DEFAULT 'ASEGURADO',
  sala REAL NOT NULL DEFAULT 0,
  total REAL NOT NULL DEFAULT 0,
  pdf_filename TEXT,
  username TEXT,
  created_at TEXT,
  is_backdated INTEGER NOT NULL DEFAULT 0,
  pdf_synced INTEGER NOT NULL DEFAULT 0,
  pdf_sync_error TEXT,
  is_deleted INTEGER NOT NULL DEFAULT 0,
  deleted_at TEXT,
  deleted_by TEXT,
  deleted_reason TEXT,
  estado_facturacion TEXT NOT NULL DEFAULT 'SIN_CLASIFICAR',
  estado_facturacion_at TEXT,
  estado_facturacion_por TEXT,
  motivo_no_facturado TEXT,
  observacion_facturacion TEXT,
  referencia_facturacion TEXT,
  numero_autorizacion TEXT,
  autorizacion_at TEXT,
  autorizacion_por TEXT,
  estado_documento TEXT NOT NULL DEFAULT 'PRELIMINAR',
  review_status TEXT NOT NULL DEFAULT 'NOT_APPLICABLE',
  review_reason TEXT,
  motivo_no_facturado_codigo TEXT,
  auditoria_asignada_a TEXT,
  auditoria_asignada_at TEXT,
  auditoria_checklist_json TEXT,
  auditoria_preflight_json TEXT,
  auditoria_riesgo INTEGER NOT NULL DEFAULT 0,
  admission_atencion_id BIGINT,
  admission_paciente_id BIGINT,
  admission_nss_snapshot TEXT,
  admission_cedula_snapshot TEXT,
  admission_ars_snapshot TEXT,
  admission_linked_at TEXT,
  admission_linked_by TEXT,
  admission_source_updated_at TEXT,
  admission_source_instance_id TEXT,
  admission_global_attention_id UUID,
  admission_snapshot_hash TEXT,
  admission_coverage_status TEXT,
  admission_readiness TEXT,
  turno_origen_id BIGINT,
  turno_procesamiento_id BIGINT,
  herencia_estado TEXT,
  herencia_procesada_at TIMESTAMPTZ,
  herencia_procesada_por TEXT,
  service_type TEXT NOT NULL DEFAULT 'EMERGENCIA',
  specialty_snapshot TEXT,
  admission_username_snapshot TEXT,
  dedup_key TEXT,
  revision_version INTEGER NOT NULL DEFAULT 0,
  CHECK(estado_facturacion IN ('PENDIENTE','FACTURADO','NO_FACTURADO','SIN_CLASIFICAR')),
  CHECK(estado_documento IN ('PRELIMINAR','LISTO_AUDITORIA','FINAL'))
);
CREATE TABLE IF NOT EXISTS billing_pricing_settings(
  setting_key TEXT PRIMARY KEY,
  numeric_value NUMERIC(8,2) NOT NULL,
  version BIGINT NOT NULL DEFAULT 1,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_by TEXT
);
INSERT INTO billing_pricing_settings(setting_key,numeric_value,version,updated_at,updated_by)
VALUES('medication_markup_percent',35.00,1,NOW(),'Sistema')
ON CONFLICT(setting_key) DO NOTHING;
CREATE TABLE IF NOT EXISTS recibo_items(
  id SERIAL PRIMARY KEY,
  recibo_id INTEGER NOT NULL REFERENCES recibos(id) ON DELETE CASCADE,
  categoria TEXT NOT NULL,
  nombre TEXT NOT NULL,
  precio_unit REAL NOT NULL,
  cantidad INTEGER NOT NULL,
  total REAL NOT NULL,
  ars TEXT
);
CREATE TABLE IF NOT EXISTS action_history(
  id SERIAL PRIMARY KEY,
  username TEXT NOT NULL,
  action TEXT NOT NULL,
  details TEXT,
  role_snapshot TEXT,
  module TEXT,
  entity_type TEXT,
  entity_id TEXT,
  ars_name TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recibo_facturacion_history(
  id SERIAL PRIMARY KEY,
  recibo_id INTEGER NOT NULL REFERENCES recibos(id) ON DELETE CASCADE,
  estado_anterior TEXT,
  estado_nuevo TEXT NOT NULL,
  realizado_por TEXT NOT NULL,
  realizado_at TEXT NOT NULL,
  motivo TEXT,
  observacion TEXT,
  referencia TEXT,
  evento_tipo TEXT NOT NULL DEFAULT 'CAMBIO_ESTADO',
  motivo_codigo TEXT,
  checklist_json TEXT,
  preflight_json TEXT,
  riesgo INTEGER NOT NULL DEFAULT 0,
  total_al_momento REAL NOT NULL,
  ars_al_momento TEXT,
  recibo_version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS billing_batches(
  id SERIAL PRIMARY KEY,
  period_year INTEGER NOT NULL,
  period_month INTEGER NOT NULL CHECK(period_month BETWEEN 1 AND 12),
  ars TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'PENDIENTE'
    CHECK(status IN ('PENDIENTE','ENVIADO','BORRADOR','CERRADO','CANCELADO')),
  cutoff_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL,
  updated_at TEXT,
  updated_by TEXT,
  notes TEXT,
  ars_display_name TEXT,
  invoice_number TEXT,
  ncf TEXT,
  invoice_date TEXT,
  ncf_expiration_date TEXT,
  provider_code TEXT,
  provider_name TEXT,
  provider_rnc TEXT,
  ars_rnc TEXT,
  ars_address TEXT,
  ars_phone TEXT,
  ars_email TEXT,
  administrative_notes TEXT,
  director_name TEXT,
  director_title TEXT,
  service_description TEXT NOT NULL DEFAULT 'EMERGENCIA',
  specialty_default TEXT NOT NULL DEFAULT 'EMERGENCIOLOGÍA',
  discount REAL NOT NULL DEFAULT 0,
  itbis REAL NOT NULL DEFAULT 0,
  last_export_path TEXT,
  last_exported_at TEXT,
  last_export_signature TEXT,
  sent_at TEXT,
  sent_by TEXT,
  sent_receipt_count INTEGER,
  sent_total NUMERIC(14,2),
  sent_invoice_number TEXT,
  sent_ncf TEXT,
  sent_ars TEXT,
  sent_period_year INTEGER,
  sent_period_month INTEGER,
  UNIQUE(period_year, period_month, ars, version)
);
CREATE TABLE IF NOT EXISTS billing_batch_receipts(
  id BIGSERIAL PRIMARY KEY,
  batch_id INTEGER NOT NULL REFERENCES billing_batches(id) ON DELETE CASCADE,
  recibo_id INTEGER REFERENCES recibos(id) ON DELETE RESTRICT,
  admission_source_instance_id TEXT,
  admission_attention_id BIGINT,
  included INTEGER NOT NULL DEFAULT 1 CHECK(included IN (0,1)),
  patient_snapshot TEXT,
  nss_snapshot TEXT,
  cedula_snapshot TEXT,
  document_type_snapshot TEXT,
  document_number_snapshot TEXT,
  authorization_snapshot TEXT,
  service_date_snapshot TEXT,
  specialty_snapshot TEXT,
  ars_snapshot TEXT,
  comprobante_snapshot TEXT,
  billing_date_snapshot TEXT NOT NULL,
  total_snapshot REAL NOT NULL,
  added_at TEXT NOT NULL,
  added_by TEXT NOT NULL,
  removed_at TEXT,
  removed_by TEXT,
  removal_reason TEXT,
  last_edited_at TEXT,
  last_edited_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_billing_batch_receipts_active
ON billing_batch_receipts(batch_id, included);
CREATE TABLE IF NOT EXISTS billing_batch_events(
  id SERIAL PRIMARY KEY,
  batch_id INTEGER NOT NULL REFERENCES billing_batches(id) ON DELETE CASCADE,
  recibo_id INTEGER REFERENCES recibos(id) ON DELETE SET NULL,
  event_type TEXT NOT NULL,
  performed_at TEXT NOT NULL,
  performed_by TEXT NOT NULL,
  details TEXT
);
CREATE TABLE IF NOT EXISTS billing_ars_profiles(
  ars TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  ars_rnc TEXT,
  ars_address TEXT,
  ars_phone TEXT,
  ars_email TEXT,
  administrative_notes TEXT,
  provider_code TEXT,
  provider_name TEXT,
  provider_rnc TEXT,
  director_name TEXT,
  director_title TEXT,
  service_description TEXT NOT NULL DEFAULT 'EMERGENCIA',
  specialty_default TEXT NOT NULL DEFAULT 'EMERGENCIOLOGÍA',
  updated_at TEXT NOT NULL,
  updated_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admission_attention_projection(
  source_instance_id TEXT NOT NULL,
  attention_id BIGINT NOT NULL,
  patient_id BIGINT NOT NULL,
  turn_id BIGINT NOT NULL,
  service_date TEXT NOT NULL,
  service_time TEXT,
  patient_name TEXT NOT NULL,
  coverage_status TEXT NOT NULL,
  canonical_ars TEXT,
  nss_snapshot TEXT,
  cedula_snapshot TEXT,
  service_type TEXT NOT NULL DEFAULT 'EMERGENCIA',
  specialty TEXT,
  admission_username TEXT,
  authorization_snapshot TEXT,
  source_status TEXT NOT NULL DEFAULT 'ACTIVA',
  readiness TEXT NOT NULL,
  readiness_reasons TEXT,
  source_updated_at TEXT,
  snapshot_hash TEXT NOT NULL,
  contract_version INTEGER NOT NULL,
  synced_at TEXT NOT NULL,
  PRIMARY KEY(source_instance_id, attention_id)
);
CREATE TABLE IF NOT EXISTS admission_billing_claims(
  source_instance_id TEXT NOT NULL,
  attention_id BIGINT NOT NULL,
  claimed_by TEXT NOT NULL,
  session_id TEXT NOT NULL,
  station_id TEXT,
  turno_origen_id BIGINT,
  turno_procesamiento_id BIGINT,
  estado_herencia TEXT NOT NULL DEFAULT 'RESERVADA',
  processed_at TIMESTAMPTZ,
  receipt_id BIGINT,
  claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  expires_at TIMESTAMPTZ NOT NULL,
  PRIMARY KEY(source_instance_id, attention_id)
);
CREATE INDEX IF NOT EXISTS idx_admission_billing_claims_expiry
ON admission_billing_claims(expires_at);
CREATE TABLE IF NOT EXISTS admission_shift_inheritances(
  source_instance_id TEXT NOT NULL,
  attention_id BIGINT NOT NULL,
  turno_origen_id BIGINT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'PENDIENTE',
  turno_procesamiento_id BIGINT,
  processed_at TIMESTAMPTZ,
  processed_by TEXT,
  receipt_id BIGINT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY(source_instance_id,attention_id),
  CHECK(estado IN ('PENDIENTE','COMPLETADA'))
);
CREATE TABLE IF NOT EXISTS billing_shift_closures(
  source_instance_id TEXT NOT NULL,
  turn_id BIGINT NOT NULL,
  event_uuid TEXT NOT NULL UNIQUE,
  operational_day_id BIGINT NOT NULL,
  operational_date TEXT NOT NULL,
  started_at TEXT NOT NULL,
  scheduled_end_at TEXT,
  closed_at TEXT NOT NULL,
  representative TEXT NOT NULL,
  shift_type TEXT,
  actor TEXT,
  actor_role TEXT,
  admission_session_id TEXT,
  received_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING',
  generation_attempts INTEGER NOT NULL DEFAULT 0,
  claimed_at TEXT,
  claimed_by TEXT,
  generated_at TEXT,
  report_filename TEXT,
  totals_json TEXT,
  print_requested_at TEXT,
  printed_at TEXT,
  print_error TEXT,
  last_error TEXT,
  snapshot_created_at TEXT,
  closed_by TEXT,
  eligible_current INTEGER NOT NULL DEFAULT 0,
  authorized_current INTEGER NOT NULL DEFAULT 0,
  new_pending INTEGER NOT NULL DEFAULT 0,
  inherited_received INTEGER NOT NULL DEFAULT 0,
  inherited_authorized INTEGER NOT NULL DEFAULT 0,
  inherited_pending INTEGER NOT NULL DEFAULT 0,
  pending_next INTEGER NOT NULL DEFAULT 0,
  worked_applicable INTEGER NOT NULL DEFAULT 0,
  authorized_applicable INTEGER NOT NULL DEFAULT 0,
  authorization_rate REAL NOT NULL DEFAULT 0,
  pdf_status TEXT NOT NULL DEFAULT 'PENDIENTE',
  pdf_opened_at TEXT,
  pdf_open_error TEXT,
  PRIMARY KEY(source_instance_id, turn_id),
  CHECK(status IN ('PENDING','GENERATING','GENERATED','PRINT_REQUESTED','COMPLETED','PRINT_ERROR','ERROR'))
);
CREATE TABLE IF NOT EXISTS billing_shift_closure_details(
  global_attention_id UUID,
  closure_source_instance_id TEXT NOT NULL,
  closure_turn_id BIGINT NOT NULL,
  attention_source_instance_id TEXT NOT NULL,
  attention_id BIGINT NOT NULL,
  original_turn_id BIGINT NOT NULL,
  service_date TEXT,
  service_time TEXT,
  patient_name TEXT NOT NULL,
  ars TEXT NOT NULL,
  nss_snapshot TEXT,
  cedula_snapshot TEXT,
  receipt_id BIGINT,
  receipt_number BIGINT,
  authorization_number TEXT,
  classification TEXT NOT NULL,
  responsible_username TEXT,
  source_updated_at TEXT,
  inherited INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  PRIMARY KEY(
    closure_source_instance_id,closure_turn_id,
    attention_source_instance_id,attention_id
  ),
  FOREIGN KEY(closure_source_instance_id,closure_turn_id)
    REFERENCES billing_shift_closures(source_instance_id,turn_id) ON DELETE RESTRICT,
  CHECK(classification IN (
    'AUTORIZADA','PENDIENTE DE AUTORIZACIÓN',
    'HEREDADA AUTORIZADA','HEREDADA PENDIENTE'
  ))
);
CREATE INDEX IF NOT EXISTS idx_billing_shift_closures_status
ON billing_shift_closures(status, closed_at);
CREATE INDEX IF NOT EXISTS idx_billing_shift_closure_details_pending
ON billing_shift_closure_details(
  closure_source_instance_id,classification,closure_turn_id
);
CREATE INDEX IF NOT EXISTS idx_admission_projection_queue
ON admission_attention_projection(readiness, service_date);
CREATE TABLE IF NOT EXISTS admission_ars_crosswalk(
  source_value_key TEXT PRIMARY KEY,
  source_value TEXT NOT NULL,
  canonical_ars TEXT NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  updated_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session_control(
  username TEXT PRIMARY KEY,
  force_logout_at TEXT,
  requested_by TEXT,
  reason TEXT
);
CREATE TABLE IF NOT EXISTS active_sessions(
  username TEXT NOT NULL,
  session_id TEXT PRIMARY KEY,
  device_id TEXT,
  device_name TEXT,
  login_at TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  logout_at TEXT,
  logout_reason TEXT
);
CREATE SEQUENCE IF NOT EXISTS recibos_numero_seq;
CREATE TABLE IF NOT EXISTS daily_reports(
  id SERIAL PRIMARY KEY,
  report_date TEXT NOT NULL UNIQUE,
  generated_at TEXT NOT NULL,
  generated_by TEXT NOT NULL,
  filepath TEXT NOT NULL,
  totals_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS report_history(
  id SERIAL PRIMARY KEY,
  report_type TEXT NOT NULL,
  start_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  generated_at TEXT NOT NULL,
  generated_by TEXT NOT NULL,
  filepath TEXT NOT NULL,
  totals_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pdf_storage(
  filename TEXT PRIMARY KEY,
  file_data BYTEA NOT NULL
);
CREATE TABLE IF NOT EXISTS user_preferences(
username TEXT PRIMARY KEY,
   auto_add_guantes INTEGER NOT NULL DEFAULT 1,
   auto_print INTEGER NOT NULL DEFAULT 0,
   theme TEXT NOT NULL DEFAULT 'claro',
   auto_add_bajante_cateter INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS user_catalog_favorites(
  username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
  categoria TEXT NOT NULL,
  item_nombre TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(username, categoria, item_nombre)
);
CREATE INDEX IF NOT EXISTS idx_user_catalog_favorites_lookup
ON user_catalog_favorites(username, categoria);
"""


# Estos índices dependen de columnas agregadas a instalaciones antiguas.
# Deben ejecutarse únicamente después de completar los ALTER TABLE de db_init.
POST_MIGRATION_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_recibos_billing_status
ON recibos(estado_facturacion);
CREATE INDEX IF NOT EXISTS idx_recibos_billing_status_date
ON recibos(estado_facturacion, estado_facturacion_at);
CREATE INDEX IF NOT EXISTS idx_recibos_created_status
ON recibos(created_at, estado_facturacion);
CREATE INDEX IF NOT EXISTS idx_recibos_ars_status
ON recibos(ars, estado_facturacion);
CREATE INDEX IF NOT EXISTS idx_recibos_ars_service_billing
ON recibos(ars, fecha, estado_facturacion)
WHERE is_deleted=0;
CREATE INDEX IF NOT EXISTS idx_recibos_admission_attention_lookup
ON recibos(admission_atencion_id)
WHERE admission_atencion_id IS NOT NULL AND is_deleted=0;
CREATE INDEX IF NOT EXISTS idx_billing_batches_status_ars_period
ON billing_batches(status, ars, period_year, period_month);
CREATE INDEX IF NOT EXISTS idx_billing_batch_receipts_receipt_active
ON billing_batch_receipts(recibo_id, batch_id)
WHERE included=1;
CREATE INDEX IF NOT EXISTS idx_recibo_billing_history_receipt
ON recibo_facturacion_history(recibo_id, realizado_at);
CREATE INDEX IF NOT EXISTS idx_recibos_audit_queue
ON recibos(estado_facturacion, auditoria_asignada_a, created_at);
"""


def _apply_action_history_migration(con):
    """Amplía la auditoría existente sin crear un registro paralelo."""
    con.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("action-history-v2",))
    con.executescript(
        r"""
        ALTER TABLE action_history ADD COLUMN IF NOT EXISTS role_snapshot TEXT;
        ALTER TABLE action_history ADD COLUMN IF NOT EXISTS module TEXT;
        ALTER TABLE action_history ADD COLUMN IF NOT EXISTS entity_type TEXT;
        ALTER TABLE action_history ADD COLUMN IF NOT EXISTS entity_id TEXT;
        ALTER TABLE action_history ADD COLUMN IF NOT EXISTS ars_name TEXT;

        CREATE OR REPLACE FUNCTION enrich_action_history()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = public, pg_temp
        AS $$
        DECLARE
            action_text TEXT := lower(COALESCE(NEW.action, ''));
        BEGIN
            IF NULLIF(btrim(COALESCE(NEW.role_snapshot, '')), '') IS NULL THEN
                SELECT role INTO NEW.role_snapshot
                FROM public.users
                WHERE username=NEW.username
                LIMIT 1;
                NEW.role_snapshot := COALESCE(NEW.role_snapshot, 'Sistema');
            END IF;
            IF NULLIF(btrim(COALESCE(NEW.module, '')), '') IS NULL THEN
                NEW.module := CASE
                    WHEN action_text LIKE '%listado%' OR action_text LIKE '%ars%' THEN 'Listados ARS'
                    WHEN action_text LIKE '%recibo%' OR action_text LIKE '%factur%' THEN 'Facturación'
                    WHEN action_text LIKE '%usuario%' OR action_text LIKE '%sesión%' OR action_text LIKE '%login%' THEN 'Seguridad'
                    WHEN action_text LIKE '%admisión%' OR action_text LIKE '%paciente%' THEN 'Emergencias'
                    WHEN action_text LIKE '%reporte%' THEN 'Reportes'
                    ELSE 'General'
                END;
            END IF;
            IF NULLIF(btrim(COALESCE(NEW.entity_type, '')), '') IS NULL THEN
                NEW.entity_type := CASE
                    WHEN action_text LIKE '%listado%' THEN 'listado_ars'
                    WHEN action_text LIKE '%recibo%' OR action_text LIKE '%factur%' THEN 'recibo'
                    WHEN action_text LIKE '%usuario%' THEN 'usuario'
                    WHEN action_text LIKE '%sesión%' OR action_text LIKE '%login%' THEN 'sesion'
                    WHEN action_text LIKE '%reporte%' THEN 'reporte'
                    ELSE 'sistema'
                END;
            END IF;
            IF NULLIF(btrim(COALESCE(NEW.entity_id, '')), '') IS NULL THEN
                NEW.entity_id := CASE
                    WHEN NEW.entity_type='recibo' THEN substring(
                        COALESCE(NEW.details,'') FROM '(?i)recibo(?:\s+n[.º°]*)?(?:\s+id)?\s+([0-9]+)'
                    )
                    WHEN NEW.entity_type='listado_ars' THEN substring(
                        COALESCE(NEW.details,'') FROM '(?i)listado\s+([0-9]+)'
                    )
                    ELSE NEW.entity_id
                END;
            END IF;
            RETURN NEW;
        END
        $$;

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_trigger
                WHERE tgname='trg_action_history_enrich'
                  AND tgrelid='public.action_history'::regclass
                  AND NOT tgisinternal
            ) THEN
                CREATE TRIGGER trg_action_history_enrich
                BEFORE INSERT ON action_history
                FOR EACH ROW EXECUTE FUNCTION enrich_action_history();
            END IF;
        END
        $$;

        CREATE INDEX IF NOT EXISTS idx_action_history_created_at
            ON action_history(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_action_history_username_created
            ON action_history(username, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_action_history_module_created
            ON action_history(module, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_action_history_action_created
            ON action_history(action, created_at DESC);
        """
    )


def _apply_active_sessions_migration(con):
    """Permite dos dispositivos por usuario y uno activo por dispositivo."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("active-sessions-two-devices-v2",),
    )
    con.executescript(
        """
        ALTER TABLE active_sessions ADD COLUMN IF NOT EXISTS device_id TEXT;
        ALTER TABLE active_sessions ADD COLUMN IF NOT EXISTS device_name TEXT;
        ALTER TABLE active_sessions ADD COLUMN IF NOT EXISTS logout_reason TEXT;
        """
    )
    active_session_pk = [
        row[0]
        for row in con.execute(
            """SELECT a.attname
               FROM pg_index i
               JOIN pg_attribute a
                 ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey)
               WHERE i.indrelid='active_sessions'::regclass
                 AND i.indisprimary
               ORDER BY array_position(i.indkey,a.attnum)"""
        ).fetchall()
    ]
    if active_session_pk == ["username"]:
        con.execute(
            "ALTER TABLE active_sessions DROP CONSTRAINT active_sessions_pkey"
        )
        con.execute(
            "ALTER TABLE active_sessions ADD PRIMARY KEY(session_id)"
        )

    # Las filas antiguas sin dispositivo conservan su historial y reciben una
    # identidad estable derivada de la sesión, sin mezclarse con equipos reales.
    con.execute(
        """UPDATE active_sessions
           SET device_id='legacy-' || MD5(session_id)
           WHERE device_id IS NULL OR BTRIM(device_id)=''"""
    )

    duplicate_count = int(
        con.execute(
            """SELECT COALESCE(SUM(active_count - 1), 0)
               FROM (
                   SELECT COUNT(*) AS active_count
                   FROM active_sessions
                   WHERE is_active=1
                   GROUP BY LOWER(BTRIM(username)), device_id
                   HAVING COUNT(*)>1
               ) duplicated"""
        ).fetchone()[0]
        or 0
    )
    if duplicate_count:
        con.execute(
            """WITH ranked AS (
                   SELECT session_id,
                          ROW_NUMBER() OVER (
                              PARTITION BY LOWER(BTRIM(username)), device_id
                              ORDER BY last_seen DESC, login_at DESC, session_id DESC
                          ) AS position
                   FROM active_sessions
                   WHERE is_active=1
               )
               UPDATE active_sessions AS current_session
               SET is_active=0,
                   logout_at=%s,
                   logout_reason='MIGRATED_DUPLICATE'
               FROM ranked
               WHERE current_session.session_id=ranked.session_id
                 AND ranked.position>1""",
            (app.now_str(),),
        )
        app._insert_action_history(
            con,
            "Sistema",
            "Regularización de sesiones duplicadas",
            f"Sesiones duplicadas por dispositivo cerradas: {duplicate_count}",
            module="Seguridad",
            entity_type="sesion",
            entity_id="migracion-dos-dispositivos",
            role="Sistema",
        )
        app.write_runtime_log(
            "Migración de sesiones: se cerraron de forma controlada "
            f"{duplicate_count} sesiones activas duplicadas."
        )

    con.executescript(
        """
        DROP INDEX IF EXISTS idx_active_sessions_user_active;
        DROP INDEX IF EXISTS uq_active_sessions_username_active;
        CREATE UNIQUE INDEX IF NOT EXISTS uq_active_sessions_user_device_active
            ON active_sessions((LOWER(BTRIM(username))), device_id)
            WHERE is_active=1;
        CREATE INDEX IF NOT EXISTS idx_active_sessions_username_state
            ON active_sessions((LOWER(BTRIM(username))), is_active);
        CREATE INDEX IF NOT EXISTS idx_active_sessions_device_state
            ON active_sessions(device_id, is_active);
        CREATE INDEX IF NOT EXISTS idx_active_sessions_last_seen_active
            ON active_sessions(last_seen)
            WHERE is_active=1;
        """
    )


def _apply_sent_batch_reports_migration(con):
    """Congela listados enviados y refuerza su identidad sin borrar datos."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("billing-batches-sent-snapshot-v1",),
    )
    con.executescript(
        """
        ALTER TABLE billing_batches ADD COLUMN IF NOT EXISTS last_export_signature TEXT;
        ALTER TABLE billing_batches ADD COLUMN IF NOT EXISTS sent_receipt_count INTEGER;
        ALTER TABLE billing_batches ADD COLUMN IF NOT EXISTS sent_total NUMERIC(14,2);
        ALTER TABLE billing_batches ADD COLUMN IF NOT EXISTS sent_invoice_number TEXT;
        ALTER TABLE billing_batches ADD COLUMN IF NOT EXISTS sent_ncf TEXT;
        ALTER TABLE billing_batches ADD COLUMN IF NOT EXISTS sent_ars TEXT;
        ALTER TABLE billing_batches ADD COLUMN IF NOT EXISTS sent_period_year INTEGER;
        ALTER TABLE billing_batches ADD COLUMN IF NOT EXISTS sent_period_month INTEGER;

        UPDATE billing_batches SET status='ENVIADO' WHERE status='CERRADO';

        WITH totals AS (
            SELECT batch_id,
                   COUNT(*) FILTER (WHERE included=1) AS receipt_count,
                   COALESCE(SUM(total_snapshot) FILTER (WHERE included=1),0) AS total
            FROM billing_batch_receipts
            GROUP BY batch_id
        )
        UPDATE billing_batches b
        SET sent_receipt_count=COALESCE(b.sent_receipt_count,t.receipt_count,0),
            sent_total=COALESCE(b.sent_total,t.total,0),
            sent_invoice_number=COALESCE(b.sent_invoice_number,b.invoice_number,''),
            sent_ncf=COALESCE(b.sent_ncf,b.ncf,''),
            sent_ars=COALESCE(b.sent_ars,b.ars),
            sent_period_year=COALESCE(b.sent_period_year,b.period_year),
            sent_period_month=COALESCE(b.sent_period_month,b.period_month)
        FROM totals t
        WHERE b.id=t.batch_id AND b.status IN ('ENVIADO','CERRADO');

        UPDATE billing_batches b
        SET sent_receipt_count=COALESCE(b.sent_receipt_count,0),
            sent_total=COALESCE(b.sent_total,0),
            sent_invoice_number=COALESCE(b.sent_invoice_number,b.invoice_number,''),
            sent_ncf=COALESCE(b.sent_ncf,b.ncf,''),
            sent_ars=COALESCE(b.sent_ars,b.ars),
            sent_period_year=COALESCE(b.sent_period_year,b.period_year),
            sent_period_month=COALESCE(b.sent_period_month,b.period_month)
        WHERE b.status IN ('ENVIADO','CERRADO');

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname='billing_batches_sent_snapshot_check'
                  AND conrelid='public.billing_batches'::regclass
            ) THEN
                ALTER TABLE billing_batches
                    ADD CONSTRAINT billing_batches_sent_snapshot_check CHECK (
                        status NOT IN ('ENVIADO','CERRADO') OR (
                            sent_receipt_count IS NOT NULL AND sent_receipt_count >= 0
                            AND sent_total IS NOT NULL AND sent_total >= 0
                            AND sent_invoice_number IS NOT NULL
                            AND sent_ncf IS NOT NULL
                            AND NULLIF(TRIM(sent_ars),'') IS NOT NULL
                            AND sent_period_year IS NOT NULL
                            AND sent_period_month BETWEEN 1 AND 12
                        )
                    );
            END IF;
        END
        $$;

        CREATE INDEX IF NOT EXISTS idx_billing_batches_status_period
            ON billing_batches(status,period_year,period_month);
        CREATE INDEX IF NOT EXISTS idx_billing_batches_status_ars_period
            ON billing_batches(status,ars,period_year,period_month);
        CREATE INDEX IF NOT EXISTS idx_billing_batches_sent_at
            ON billing_batches(sent_at DESC) WHERE status='ENVIADO';

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM billing_batch_receipts
                WHERE included=1 AND recibo_id IS NOT NULL
                GROUP BY recibo_id HAVING COUNT(DISTINCT batch_id)>1
            ) THEN
                CREATE UNIQUE INDEX IF NOT EXISTS uq_billing_batch_receipts_receipt_global
                    ON billing_batch_receipts(recibo_id)
                    WHERE included=1 AND recibo_id IS NOT NULL;
            ELSE
                RAISE WARNING 'Listados ARS: hay recibos duplicados históricos; no se creó la restricción global por recibo';
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM billing_batch_receipts
                WHERE included=1 AND admission_attention_id IS NOT NULL
                GROUP BY admission_source_instance_id,admission_attention_id
                HAVING COUNT(DISTINCT batch_id)>1
            ) THEN
                CREATE UNIQUE INDEX IF NOT EXISTS uq_billing_batch_receipts_admission_global
                    ON billing_batch_receipts(admission_source_instance_id,admission_attention_id)
                    WHERE included=1 AND admission_attention_id IS NOT NULL;
            ELSE
                RAISE WARNING 'Listados ARS: hay atenciones duplicadas históricas; no se creó la restricción global por atención';
            END IF;
        END
        $$;
        """
    )


def _apply_admission_inheritance_migration(con):
    """Campos idempotentes para conservar origen y procesamiento de una atención."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("admission-inheritance-v1",),
    )
    con.executescript(
        """
        ALTER TABLE recibos ADD COLUMN IF NOT EXISTS turno_origen_id BIGINT;
        ALTER TABLE recibos ADD COLUMN IF NOT EXISTS turno_procesamiento_id BIGINT;
        ALTER TABLE recibos ADD COLUMN IF NOT EXISTS herencia_estado TEXT;
        ALTER TABLE recibos ADD COLUMN IF NOT EXISTS herencia_procesada_at TIMESTAMPTZ;
        ALTER TABLE recibos ADD COLUMN IF NOT EXISTS herencia_procesada_por TEXT;

        ALTER TABLE admission_billing_claims
            ADD COLUMN IF NOT EXISTS turno_origen_id BIGINT;
        ALTER TABLE admission_billing_claims
            ADD COLUMN IF NOT EXISTS turno_procesamiento_id BIGINT;
        ALTER TABLE admission_billing_claims
            ADD COLUMN IF NOT EXISTS estado_herencia TEXT NOT NULL DEFAULT 'RESERVADA';
        ALTER TABLE admission_billing_claims
            ADD COLUMN IF NOT EXISTS processed_at TIMESTAMPTZ;
        ALTER TABLE admission_billing_claims
            ADD COLUMN IF NOT EXISTS receipt_id BIGINT;

        CREATE TABLE IF NOT EXISTS admission_shift_inheritances(
            source_instance_id TEXT NOT NULL,
            attention_id BIGINT NOT NULL,
            turno_origen_id BIGINT NOT NULL,
            estado TEXT NOT NULL DEFAULT 'PENDIENTE',
            turno_procesamiento_id BIGINT,
            processed_at TIMESTAMPTZ,
            processed_by TEXT,
            receipt_id BIGINT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY(source_instance_id,attention_id),
            CHECK(estado IN ('PENDIENTE','COMPLETADA'))
        );

        CREATE INDEX IF NOT EXISTS idx_recibos_admission_turns
            ON recibos(turno_procesamiento_id,turno_origen_id)
            WHERE admission_atencion_id IS NOT NULL AND is_deleted=0;
        CREATE INDEX IF NOT EXISTS idx_admission_billing_claims_inheritance
            ON admission_billing_claims(
                turno_procesamiento_id,estado_herencia,turno_origen_id
            );
        CREATE INDEX IF NOT EXISTS idx_admission_inheritances_pending_origin
            ON admission_shift_inheritances(turno_origen_id,updated_at DESC)
            WHERE estado='PENDIENTE';
        CREATE INDEX IF NOT EXISTS idx_admission_inheritances_processed_turn
            ON admission_shift_inheritances(
                turno_procesamiento_id,processed_at DESC
            ) WHERE estado='COMPLETADA';
        """
    )
    con.execute(
        """INSERT INTO admission_shift_inheritances(
               source_instance_id,attention_id,turno_origen_id,estado,
               turno_procesamiento_id,processed_at,processed_by,receipt_id,updated_at
           )
           SELECT DISTINCT ON (
                      d.attention_source_instance_id,d.attention_id
                  )
                  d.attention_source_instance_id,d.attention_id,
                  d.original_turn_id,
                  CASE WHEN d.classification IN (
                            'PENDIENTE DE AUTORIZACIÓN','HEREDADA PENDIENTE','HISTÓRICA PENDIENTE'
                       ) THEN 'PENDIENTE' ELSE 'COMPLETADA' END,
                  CASE WHEN d.classification IN (
                            'PENDIENTE DE AUTORIZACIÓN','HEREDADA PENDIENTE','HISTÓRICA PENDIENTE'
                       ) THEN NULL ELSE d.closure_turn_id END,
                  CASE WHEN d.classification IN (
                            'PENDIENTE DE AUTORIZACIÓN','HEREDADA PENDIENTE','HISTÓRICA PENDIENTE'
                       ) THEN NULL ELSE NOW() END,
                  NULLIF(BTRIM(COALESCE(d.responsible_username,'')),''),
                  d.receipt_id,NOW()
           FROM billing_shift_closure_details d
           ORDER BY d.attention_source_instance_id,d.attention_id,
                    d.closure_turn_id DESC
           ON CONFLICT(source_instance_id,attention_id) DO NOTHING"""
    )
    con.execute(
        """INSERT INTO admission_shift_inheritances(
               source_instance_id,attention_id,turno_origen_id,estado,
               turno_procesamiento_id,processed_at,processed_by,receipt_id,updated_at
           )
           SELECT COALESCE(r.admission_source_instance_id,'LEGACY'),
                  r.admission_atencion_id,
                  r.turno_origen_id,'COMPLETADA',
                  r.turno_procesamiento_id,
                  COALESCE(r.herencia_procesada_at,NOW()),
                  r.herencia_procesada_por,r.id,NOW()
           FROM recibos r
           WHERE r.admission_atencion_id IS NOT NULL
             AND r.turno_origen_id IS NOT NULL
             AND r.is_deleted=0
           ON CONFLICT(source_instance_id,attention_id) DO UPDATE SET
               estado='COMPLETADA',
               turno_procesamiento_id=EXCLUDED.turno_procesamiento_id,
               processed_at=EXCLUDED.processed_at,
               processed_by=EXCLUDED.processed_by,
               receipt_id=EXCLUDED.receipt_id,
               updated_at=NOW()
           WHERE admission_shift_inheritances.estado<>'COMPLETADA'"""
    )


def _apply_receipt_deduplication_migration(con):
    """Migración idempotente para deduplicar recibos activos por paciente y servicio."""
    con.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("receipt-dedup-v1",))
    con.executescript(
        r"""
        ALTER TABLE recibos ADD COLUMN IF NOT EXISTS dedup_key TEXT;

        CREATE OR REPLACE FUNCTION set_recibo_dedup_key()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = public, pg_temp
        AS $$
        DECLARE
            normalized_value TEXT;
            normalized_source TEXT;
        BEGIN
            normalized_source := regexp_replace(
                upper(translate(btrim(COALESCE(NEW.admission_source_instance_id, '')),
                    'áéíóúüñ', 'ÁÉÍÓÚÜÑ')),
                '\s+', ' ', 'g'
            );
            IF NEW.admission_atencion_id IS NOT NULL THEN
                NEW.dedup_key := 'A:'
                    || CASE WHEN normalized_source <> '' THEN normalized_source || ':' ELSE '' END
                    || NEW.admission_atencion_id::text;
            ELSIF btrim(COALESCE(NEW.admission_nss_snapshot, '')) <> '' THEN
                normalized_value := regexp_replace(
                    upper(translate(btrim(NEW.admission_nss_snapshot),
                        'áéíóúüñ', 'ÁÉÍÓÚÜÑ')), '\s+', ' ', 'g'
                );
                NEW.dedup_key := 'N:' || normalized_value;
            ELSIF btrim(COALESCE(NEW.admission_cedula_snapshot, '')) <> '' THEN
                normalized_value := regexp_replace(
                    upper(translate(btrim(NEW.admission_cedula_snapshot),
                        'áéíóúüñ', 'ÁÉÍÓÚÜÑ')), '\s+', ' ', 'g'
                );
                NEW.dedup_key := 'C:' || normalized_value;
            ELSIF btrim(COALESCE(NEW.nombre, '')) <> '' THEN
                normalized_value := regexp_replace(
                    upper(translate(btrim(NEW.nombre),
                        'áéíóúüñ', 'ÁÉÍÓÚÜÑ')), '\s+', ' ', 'g'
                );
                NEW.dedup_key := 'M:' || normalized_value;
            ELSE
                NEW.dedup_key := NULL;
            END IF;
            RETURN NEW;
        END
        $$;

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_trigger
                WHERE tgname='trg_recibos_set_dedup_key'
                  AND tgrelid='public.recibos'::regclass
                  AND NOT tgisinternal
            ) THEN
                CREATE TRIGGER trg_recibos_set_dedup_key
                BEFORE INSERT OR UPDATE OF admission_atencion_id,
                    admission_source_instance_id, admission_nss_snapshot,
                    admission_cedula_snapshot, nombre
                ON recibos
                FOR EACH ROW
                EXECUTE FUNCTION set_recibo_dedup_key();
            END IF;
        END
        $$;
        """
    )
    duplicate_groups = int(
        con.execute(
            """SELECT COUNT(*) FROM (
                   SELECT fecha, dedup_key
                   FROM recibos
                   WHERE is_deleted=0
                     AND NULLIF(BTRIM(COALESCE(fecha,'')),'') IS NOT NULL
                     AND NULLIF(dedup_key,'') IS NOT NULL
                   GROUP BY fecha, dedup_key
                   HAVING COUNT(*) > 1
               ) duplicates"""
        ).fetchone()[0]
        or 0
    )
    if duplicate_groups:
        app.write_runtime_log(
            "Migración de recibos: se detectaron "
            f"{duplicate_groups} grupo(s) duplicado(s) histórico(s); "
            "no se creó el índice único y no se eliminó ningún recibo."
        )
    else:
        con.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS uq_recibos_active_patient_service_date
               ON recibos(fecha, dedup_key)
               WHERE is_deleted=0
                 AND NULLIF(BTRIM(COALESCE(fecha,'')),'') IS NOT NULL
                 AND NULLIF(dedup_key,'') IS NOT NULL"""
        )


def _apply_receipt_history_performance_migration(con):
    """Índices idempotentes y no redundantes para historial y papelera."""
    con.execute(
        """CREATE INDEX IF NOT EXISTS idx_recibos_history_active_id
           ON recibos(id DESC) WHERE is_deleted=0"""
    )
    con.execute(
        """CREATE INDEX IF NOT EXISTS idx_recibos_history_created
           ON recibos(created_at DESC,id DESC) WHERE is_deleted=0"""
    )
    con.execute(
        """CREATE INDEX IF NOT EXISTS idx_recibos_history_service
           ON recibos(fecha,id DESC) WHERE is_deleted=0"""
    )
    con.execute(
        """CREATE INDEX IF NOT EXISTS idx_recibos_history_status
           ON recibos(estado_facturacion,id DESC) WHERE is_deleted=0"""
    )
    con.execute(
        """CREATE INDEX IF NOT EXISTS idx_recibos_history_user
           ON recibos(LOWER(BTRIM(COALESCE(username,''))),id DESC)
           WHERE is_deleted=0"""
    )
    con.execute(
        """CREATE INDEX IF NOT EXISTS idx_recibos_history_ars
           ON recibos(LOWER(BTRIM(COALESCE(ars,''))),id DESC)
           WHERE is_deleted=0"""
    )
    con.execute(
        """CREATE INDEX IF NOT EXISTS idx_recibos_history_nss_prefix
           ON recibos(LOWER(COALESCE(admission_nss_snapshot,'')) text_pattern_ops)
           WHERE is_deleted=0"""
    )
    con.execute(
        """CREATE INDEX IF NOT EXISTS idx_recibos_history_cedula_prefix
           ON recibos(LOWER(COALESCE(admission_cedula_snapshot,'')) text_pattern_ops)
           WHERE is_deleted=0"""
    )
    con.execute("SAVEPOINT receipt_history_trgm")
    try:
        con.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        con.execute(
            """CREATE INDEX IF NOT EXISTS idx_recibos_history_name_trgm
               ON recibos USING GIN(LOWER(COALESCE(nombre,'')) gin_trgm_ops)
               WHERE is_deleted=0"""
        )
    except Exception:
        con.execute("ROLLBACK TO SAVEPOINT receipt_history_trgm")
        app.write_runtime_log("Historial: pg_trgm no disponible; se mantienen los índices B-tree")
    finally:
        con.execute("RELEASE SAVEPOINT receipt_history_trgm")


def _apply_billing_shift_closure_snapshot_migration(con):
    """Estructura idempotente para cierres inmutables de Facturación."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("billing-shift-closure-snapshot-v1",),
    )
    con.executescript(
        """
        ALTER TABLE admission_attention_projection
            ADD COLUMN IF NOT EXISTS authorization_snapshot TEXT;

        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS snapshot_created_at TEXT;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS closed_by TEXT;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS eligible_current INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS authorized_current INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS new_pending INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS inherited_received INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS inherited_authorized INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS inherited_pending INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS pending_next INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS worked_applicable INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS authorized_applicable INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS authorization_rate REAL NOT NULL DEFAULT 0;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS pdf_status TEXT NOT NULL DEFAULT 'PENDIENTE';
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS pdf_opened_at TEXT;
        ALTER TABLE billing_shift_closures ADD COLUMN IF NOT EXISTS pdf_open_error TEXT;

        CREATE TABLE IF NOT EXISTS billing_shift_closure_details(
          closure_source_instance_id TEXT NOT NULL,
          closure_turn_id BIGINT NOT NULL,
          attention_source_instance_id TEXT NOT NULL,
          attention_id BIGINT NOT NULL,
          original_turn_id BIGINT NOT NULL,
          service_date TEXT,
          service_time TEXT,
          patient_name TEXT NOT NULL,
          ars TEXT NOT NULL,
          nss_snapshot TEXT,
          cedula_snapshot TEXT,
          receipt_id BIGINT,
          receipt_number BIGINT,
          authorization_number TEXT,
          classification TEXT NOT NULL,
          responsible_username TEXT,
          source_updated_at TEXT,
          inherited INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL,
          PRIMARY KEY(
            closure_source_instance_id,closure_turn_id,
            attention_source_instance_id,attention_id
          ),
          FOREIGN KEY(closure_source_instance_id,closure_turn_id)
            REFERENCES billing_shift_closures(source_instance_id,turn_id) ON DELETE RESTRICT,
          CHECK(classification IN (
            'AUTORIZADA','PENDIENTE DE AUTORIZACIÓN',
            'HEREDADA AUTORIZADA','HEREDADA PENDIENTE'
          ))
        );
        CREATE INDEX IF NOT EXISTS idx_billing_shift_closure_details_pending
          ON billing_shift_closure_details(
            closure_source_instance_id,classification,closure_turn_id
          );
        CREATE INDEX IF NOT EXISTS idx_billing_shift_closure_details_attention
          ON billing_shift_closure_details(
            attention_source_instance_id,attention_id
          );
        ALTER TABLE billing_shift_closure_details ADD COLUMN IF NOT EXISTS nss_snapshot TEXT;
        ALTER TABLE billing_shift_closure_details ADD COLUMN IF NOT EXISTS cedula_snapshot TEXT;
        ALTER TABLE billing_shift_closure_details ADD COLUMN IF NOT EXISTS global_attention_id UUID;
        """
    )
    from billing_closure_categories import install_closure_categories

    install_closure_categories(con)


def _apply_admission_validation_history_migration(con):
    """Extiende la proyección central y la trazabilidad sin tocar Admisión."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("admission-validation-history-v1",),
    )
    migration_path = Path(app.APP_DIR) / "migrations" / "20260801_admission_validation_history.sql"
    if getattr(sys, "frozen", False):
        migration_path = Path(app.BUNDLE_DIR) / "migrations" / migration_path.name
    if not migration_path.exists():
        raise RuntimeError(
            "No se encontró la migración central de validación de Admisión."
        )
    con.executescript(migration_path.read_text(encoding="utf-8"))


def _apply_billing_admission_bridge_identity_migration(con):
    """Install the global receipt identity even on an already-marked schema."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("billing-admission-bridge-identity-v1",),
    )
    migration_path = (
        Path(app.APP_DIR)
        / "migrations"
        / "20260828_billing_admission_bridge_identity.sql"
    )
    if getattr(sys, "frozen", False):
        migration_path = Path(app.BUNDLE_DIR) / "migrations" / migration_path.name
    if not migration_path.exists():
        raise RuntimeError(
            "No se encontró la migración de identidad Admisión-Facturación."
        )
    con.executescript(migration_path.read_text(encoding="utf-8"))


def _apply_billing_bypass_authorization_review_migration(con):
    """Add review flags without changing receipts, attention identity or turns."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("billing-bypass-authorization-review-v1",),
    )
    migration_path = (
        Path(app.APP_DIR)
        / "migrations"
        / "20260830_billing_bypass_authorization_review.sql"
    )
    if getattr(sys, "frozen", False):
        migration_path = Path(app.BUNDLE_DIR) / "migrations" / migration_path.name
    if not migration_path.exists():
        raise RuntimeError(
            "No se encontró la migración de revisión de autorización bypass."
        )
    con.executescript(migration_path.read_text(encoding="utf-8"))


def _apply_admission_hybrid_migration(con):
    """Añade coordinación central y eventos sin alterar atenciones legacy."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("admission-hybrid-v1",),
    )
    app.install_central_hybrid_schema(con)


def add_admission_history_index(con) -> list[str]:
    """Let the history read its newest rows instead of sorting every attention.

    PostgreSQL uses the index only while its expression and its condition match
    the ones in ``load_admission_history_batch``. Servers already installed skip
    the migrations, so every start looks for it, by content: the Pediatrics
    tables copy it under another name. Returns the areas that lacked it.
    """
    lacking = con.execute(
        """SELECT n.nspname FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
            WHERE t.relname='admission_attention_projection' AND n.nspname=ANY(%s)
              AND NOT EXISTS(
                SELECT 1 FROM pg_index i WHERE i.indrelid=t.oid
                   AND position(%s IN pg_get_indexdef(i.indexrelid))>0)
            ORDER BY n.nspname""",
        (["public", PEDIATRIC_SCHEMA], "(COALESCE(created_at_effective_utc,"),
    ).fetchall()
    areas = [row[0] for row in lacking]
    if areas:
        con.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            ("admission-history-index-v1",),
        )
    # General first, the order in which a new attention locks both tables.
    for area in areas:
        con.execute(
            f"""CREATE INDEX IF NOT EXISTS idx_admission_projection_recent
                ON {area}.admission_attention_projection(
                  (COALESCE(created_at_effective_utc,TO_TIMESTAMP(0))) DESC)
                WHERE COALESCE(is_deleted,FALSE)=FALSE"""
        )
    return areas


def _apply_admission_cancellation_receipt_trash_migration(con):
    """Mantiene Facturación coherente con tombstones centrales de Admisión."""
    con.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        ("admission-cancellation-receipt-trash-v1",),
    )
    con.executescript(
        r"""
        ALTER TABLE recibos
          ADD COLUMN IF NOT EXISTS admission_global_attention_id UUID;
        CREATE INDEX IF NOT EXISTS idx_recibos_admission_global_attention
          ON recibos(admission_global_attention_id)
          WHERE admission_global_attention_id IS NOT NULL;

        UPDATE recibos r
           SET admission_global_attention_id=p.global_attention_id
          FROM admission_attention_projection p
         WHERE r.admission_global_attention_id IS NULL
           AND r.admission_atencion_id=p.attention_id
           AND COALESCE(r.admission_source_instance_id,'LEGACY')=
               COALESCE(NULLIF(p.source_instance_id,''),'LEGACY');

        CREATE OR REPLACE FUNCTION trash_receipt_for_cancelled_admission()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = public, pg_temp
        AS $$
        DECLARE
            trashed_count INTEGER := 0;
            actor_name TEXT;
        BEGIN
            IF NOT (
                COALESCE(NEW.is_deleted,FALSE)
                OR UPPER(BTRIM(COALESCE(NEW.source_status,'')))='ANULADA'
            ) THEN
                RETURN NEW;
            END IF;
            IF TG_OP='UPDATE'
               AND (
                    COALESCE(OLD.is_deleted,FALSE)
                    OR UPPER(BTRIM(COALESCE(OLD.source_status,'')))='ANULADA'
               ) THEN
                RETURN NEW;
            END IF;

            actor_name := COALESCE(
                NULLIF(BTRIM(NEW.deleted_by_user_id),''),
                NULLIF(BTRIM(NEW.admission_username),''),
                'ADMISION'
            );

            DELETE FROM admission_billing_claims
             WHERE source_instance_id=NEW.source_instance_id
               AND attention_id=NEW.attention_id;

            UPDATE recibos
               SET is_deleted=1,
                   deleted_at=COALESCE(
                       NULLIF(NEW.deleted_at::TEXT,''),NOW()::TEXT
                   ),
                   deleted_by=actor_name,
                   deleted_reason=COALESCE(
                       NULLIF(BTRIM(NEW.delete_reason),''),
                       'Atención anulada en Admisión'
                   )
             WHERE is_deleted=0
               AND (
                    (
                        NEW.global_attention_id IS NOT NULL
                        AND admission_global_attention_id=NEW.global_attention_id
                    )
                    OR (
                        admission_atencion_id=NEW.attention_id
                        AND COALESCE(admission_source_instance_id,'LEGACY')=
                            COALESCE(NULLIF(NEW.source_instance_id,''),'LEGACY')
                    )
               );
            GET DIAGNOSTICS trashed_count = ROW_COUNT;

            IF trashed_count > 0 THEN
                INSERT INTO action_history(
                    username,action,details,module,entity_type,entity_id,created_at
                ) VALUES(
                    actor_name,
                    'RECEIPT_TRASHED_BY_ADMISSION_CANCELLATION',
                    'Recibos enviados a papelera: ' || trashed_count::TEXT,
                    'Facturación','admission_attention',
                    COALESCE(NEW.global_attention_id::TEXT,
                             NEW.source_instance_id || ':' || NEW.attention_id::TEXT),
                    NOW()::TEXT
                );
            END IF;
            RETURN NEW;
        END
        $$;

        DROP TRIGGER IF EXISTS trg_admission_cancellation_receipt_trash
            ON admission_attention_projection;
        CREATE TRIGGER trg_admission_cancellation_receipt_trash
        AFTER INSERT OR UPDATE
        ON admission_attention_projection
        FOR EACH ROW
        EXECUTE FUNCTION trash_receipt_for_cancelled_admission();

        UPDATE recibos r
           SET is_deleted=1,
               deleted_at=COALESCE(NULLIF(p.deleted_at::TEXT,''),NOW()::TEXT),
               deleted_by=COALESCE(
                   NULLIF(BTRIM(p.deleted_by_user_id),''),
                   NULLIF(BTRIM(p.admission_username),''),
                   'ADMISION'
               ),
               deleted_reason=COALESCE(
                   NULLIF(BTRIM(p.delete_reason),''),
                   'Atención anulada en Admisión'
               )
          FROM admission_attention_projection p
         WHERE r.is_deleted=0
           AND (
                (
                    p.global_attention_id IS NOT NULL
                    AND r.admission_global_attention_id=p.global_attention_id
                )
                OR (
                    r.admission_atencion_id=p.attention_id
                    AND COALESCE(r.admission_source_instance_id,'LEGACY')=
                        COALESCE(NULLIF(p.source_instance_id,''),'LEGACY')
                )
           )
           AND (
               COALESCE(p.is_deleted,FALSE)
               OR UPPER(BTRIM(COALESCE(p.source_status,'')))='ANULADA'
           );
        """
    )


def _apply_admission_data_lifecycle_migrations(con):
    """Instala la cascada anulación→papelera sin alterar datos existentes."""
    _apply_admission_cancellation_receipt_trash_migration(con)


def db_init():
    os.makedirs(app.REPORTS_DIR, exist_ok=True)
    os.makedirs(app.PDFS_DIR, exist_ok=True)

    with app.db_connect() as con:
        con.executescript(SCHEMA)
        from billing_item_rule_store import SCHEMA_SQL as billing_item_rules_schema

        con.executescript(billing_item_rules_schema)
        from receipt_command_sync import RECEIPT_SYNC_SCHEMA
        con.executescript(RECEIPT_SYNC_SCHEMA)
        from monthly_receipt_fields import ensure_receipt_insurance_schema

        ensure_receipt_insurance_schema(con)
        app.apply_receipt_document_migration(con)
        app.apply_report_document_migration(con)
        _apply_action_history_migration(con)
        _apply_active_sessions_migration(con)
        _apply_billing_shift_closure_snapshot_migration(con)
        from billing_closure_recovery import install_closure_dispatch_schema

        install_closure_dispatch_schema(con)
        _apply_admission_validation_history_migration(con)
        # The bridge indexes require columns installed by the hybrid schema.
        _apply_admission_hybrid_migration(con)
        _apply_billing_admission_bridge_identity_migration(con)
        _apply_billing_bypass_authorization_review_migration(con)
        from user_permissions import SCHEMA_SQL as permission_schema

        con.execute(permission_schema)
        from self_pay_billing import install_schema as install_self_pay_schema

        install_self_pay_schema(con)
        from billing_close_store import install_close_snapshot_schema

        install_close_snapshot_schema(con)
        from billing_money import install_money_storage

        install_money_storage(con)

        projection_columns = {
            row[0]
            for row in con.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name='admission_attention_projection'"
            ).fetchall()
        }
        if projection_columns and "turn_id" not in projection_columns:
            con.execute(
                "ALTER TABLE admission_attention_projection "
                "ADD COLUMN turn_id BIGINT"
            )

        try:
            con.execute("ALTER TABLE ars_items DROP CONSTRAINT IF EXISTS ars_items_categoria_check")
            con.execute("ALTER TABLE ars_items ADD CONSTRAINT ars_items_categoria_check CHECK(categoria IN ('Laboratorios','Imágenes','Procedimientos','Honorarios'))")
        except Exception:
            pass

        try:
            con.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check")
            con.execute(
                "ALTER TABLE users ADD CONSTRAINT users_role_check "
                "CHECK(role IN ('auxiliar','administrador','facturador de auditoria',"
                "'auditoria medica y cuentas','facturacion de pediatria'))"
            )
        except Exception:
            pass

        cur = con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'recibos'")
        recibos_cols = {row[0] for row in cur.fetchall()}
        if "username" not in recibos_cols:
            con.execute("ALTER TABLE recibos ADD COLUMN username TEXT")
        if "created_at" not in recibos_cols:
            con.execute("ALTER TABLE recibos ADD COLUMN created_at TEXT")
        if "is_backdated" not in recibos_cols:
            con.execute("ALTER TABLE recibos ADD COLUMN is_backdated INTEGER NOT NULL DEFAULT 0")
        if "pdf_synced" not in recibos_cols:
            con.execute("ALTER TABLE recibos ADD COLUMN pdf_synced INTEGER NOT NULL DEFAULT 0")
        if "pdf_sync_error" not in recibos_cols:
            con.execute("ALTER TABLE recibos ADD COLUMN pdf_sync_error TEXT")
        if "is_deleted" not in recibos_cols:
            con.execute("ALTER TABLE recibos ADD COLUMN is_deleted INTEGER NOT NULL DEFAULT 0")
        if "deleted_at" not in recibos_cols:
            con.execute("ALTER TABLE recibos ADD COLUMN deleted_at TEXT")
        if "tipo_cobertura" not in recibos_cols:
            con.execute("ALTER TABLE recibos ADD COLUMN tipo_cobertura TEXT NOT NULL DEFAULT 'ASEGURADO'")
            con.execute(
                "UPDATE recibos SET tipo_cobertura=CASE WHEN COALESCE(ars, '')='' "
                "THEN 'NO_ASEGURADO' ELSE 'ASEGURADO' END"
            )
        billing_columns = {
            "service_type": "TEXT NOT NULL DEFAULT 'EMERGENCIA'",
            "specialty_snapshot": "TEXT",
            "admission_username_snapshot": "TEXT",
            "dedup_key": "TEXT",
            "deleted_by": "TEXT",
            "deleted_reason": "TEXT",
            "estado_facturacion": "TEXT NOT NULL DEFAULT 'SIN_CLASIFICAR'",
            "estado_facturacion_at": "TEXT",
            "estado_facturacion_por": "TEXT",
            "motivo_no_facturado": "TEXT",
            "observacion_facturacion": "TEXT",
            "referencia_facturacion": "TEXT",
            "numero_autorizacion": "TEXT",
            "autorizacion_at": "TEXT",
            "autorizacion_por": "TEXT",
            "estado_documento": "TEXT NOT NULL DEFAULT 'PRELIMINAR'",
            "review_status": "TEXT NOT NULL DEFAULT 'NOT_APPLICABLE'",
            "review_reason": "TEXT",
            "motivo_no_facturado_codigo": "TEXT",
            "auditoria_asignada_a": "TEXT",
            "auditoria_asignada_at": "TEXT",
            "auditoria_checklist_json": "TEXT",
            "auditoria_preflight_json": "TEXT",
            "auditoria_riesgo": "INTEGER NOT NULL DEFAULT 0",
            "admission_atencion_id": "BIGINT",
            "admission_paciente_id": "BIGINT",
            "admission_nss_snapshot": "TEXT",
            "admission_cedula_snapshot": "TEXT",
            "admission_ars_snapshot": "TEXT",
            "admission_linked_at": "TEXT",
            "admission_linked_by": "TEXT",
            "admission_source_updated_at": "TEXT",
            "admission_source_instance_id": "TEXT",
            "admission_global_attention_id": "UUID",
            "admission_snapshot_hash": "TEXT",
            "admission_coverage_status": "TEXT",
            "admission_readiness": "TEXT",
            "revision_version": "INTEGER NOT NULL DEFAULT 0",
        }
        for column_name, column_definition in billing_columns.items():
            if column_name not in recibos_cols:
                con.execute(
                    f"ALTER TABLE recibos ADD COLUMN {column_name} {column_definition}"
                )
        _apply_admission_inheritance_migration(con)
        _apply_receipt_deduplication_migration(con)
        ars_columns = {
            row[0]
            for row in con.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name='ars'"
            ).fetchall()
        }
        if "consulta_price" not in ars_columns:
            con.execute("ALTER TABLE ars ADD COLUMN consulta_price REAL NOT NULL DEFAULT 0")
        if "billing_enabled" not in ars_columns:
            con.execute(
                "ALTER TABLE ars ADD COLUMN billing_enabled BOOLEAN NOT NULL DEFAULT TRUE"
            )
        if "honorarium_prompt_updated_at" not in ars_columns:
            con.execute(
                "ALTER TABLE ars ADD COLUMN honorarium_prompt_updated_at TIMESTAMPTZ"
            )
        if "honorarium_prompt_updated_by" not in ars_columns:
            con.execute(
                "ALTER TABLE ars ADD COLUMN honorarium_prompt_updated_by TEXT"
            )
        if "suppress_honorarium_prompt" not in ars_columns:
            con.execute(
                "ALTER TABLE ars ADD COLUMN suppress_honorarium_prompt "
                "BOOLEAN NOT NULL DEFAULT FALSE"
            )
            if "honorarium_prompt_enabled" in ars_columns:
                con.execute(
                    """UPDATE ars
                          SET suppress_honorarium_prompt=CASE
                                WHEN honorarium_prompt_updated_at IS NOT NULL
                                THEN NOT honorarium_prompt_enabled
                                ELSE FALSE
                              END"""
                )
        if "honorarium_prompt_enabled" not in ars_columns:
            con.execute(
                "ALTER TABLE ars ADD COLUMN honorarium_prompt_enabled "
                "BOOLEAN NOT NULL DEFAULT TRUE"
            )
        con.execute(
            "ALTER TABLE ars ALTER COLUMN honorarium_prompt_enabled SET DEFAULT TRUE"
        )
        con.execute(
            "UPDATE ars SET honorarium_prompt_enabled=NOT suppress_honorarium_prompt"
        )
        con.execute(
            """UPDATE ars SET billing_enabled=FALSE
               WHERE UPPER(REGEXP_REPLACE(COALESCE(nombre,''), '[^A-Za-z0-9]+', '', 'g'))
                     ~ '^SENASASUB'"""
        )
        profile_columns = {
            row[0]
            for row in con.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name='billing_ars_profiles'"
            ).fetchall()
        }
        for column_name in ("ars_phone", "ars_email", "administrative_notes"):
            if profile_columns and column_name not in profile_columns:
                con.execute(
                    f"ALTER TABLE billing_ars_profiles ADD COLUMN {column_name} TEXT"
                )
        projection_definitions = {
            "service_type": "TEXT NOT NULL DEFAULT 'EMERGENCIA'",
            "specialty": "TEXT",
            "admission_username": "TEXT",
            "authorization_snapshot": "TEXT",
            "service_time": "TEXT",
            "source_status": "TEXT NOT NULL DEFAULT 'ACTIVA'",
        }
        projection_columns = {
            row[0]
            for row in con.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name='admission_attention_projection'"
            ).fetchall()
        }
        for column_name, definition in projection_definitions.items():
            if column_name not in projection_columns:
                con.execute(
                    f"ALTER TABLE admission_attention_projection ADD COLUMN {column_name} {definition}"
                )
        con.execute("UPDATE admission_attention_projection SET service_type='EMERGENCIA' WHERE service_type IS NULL OR TRIM(service_type)=''")
        _apply_admission_data_lifecycle_migrations(con)
        batch_receipt_columns = {
            row[0]
            for row in con.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name='billing_batch_receipts'"
            ).fetchall()
        }
        batch_receipt_definitions = {
            "id": "BIGSERIAL",
            "comprobante_snapshot": "TEXT",
            "cedula_snapshot": "TEXT",
            "document_type_snapshot": "TEXT",
            "document_number_snapshot": "TEXT",
            "authorization_snapshot": "TEXT",
            "service_date_snapshot": "TEXT",
            "specialty_snapshot": "TEXT",
            "last_edited_at": "TEXT",
            "last_edited_by": "TEXT",
            "admission_source_instance_id": "TEXT",
            "admission_attention_id": "BIGINT",
        }
        for column_name, definition in batch_receipt_definitions.items():
            if batch_receipt_columns and column_name not in batch_receipt_columns:
                con.execute(
                    "ALTER TABLE billing_batch_receipts "
                    f"ADD COLUMN {column_name} {definition}"
                )
        con.execute(
            "ALTER TABLE billing_batch_receipts "
            "DROP CONSTRAINT IF EXISTS billing_batch_receipts_pkey"
        )
        con.execute(
            "ALTER TABLE billing_batch_receipts ALTER COLUMN recibo_id DROP NOT NULL"
        )
        con.execute(
            "ALTER TABLE billing_batch_receipts "
            "ADD CONSTRAINT billing_batch_receipts_pkey PRIMARY KEY(id)"
        )
        con.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS uq_billing_batch_receipts_receipt
               ON billing_batch_receipts(batch_id,recibo_id)
               WHERE recibo_id IS NOT NULL"""
        )
        con.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS uq_billing_batch_receipts_admission
               ON billing_batch_receipts(
                   batch_id,admission_source_instance_id,admission_attention_id
               ) WHERE admission_attention_id IS NOT NULL"""
        )
        con.execute(
            """CREATE INDEX IF NOT EXISTS idx_billing_batch_receipts_admission_sent
               ON billing_batch_receipts(
                   admission_source_instance_id,admission_attention_id,batch_id
               ) WHERE included=1 AND admission_attention_id IS NOT NULL"""
        )
        batch_columns = {
            row[0]
            for row in con.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name='billing_batches'"
            ).fetchall()
        }
        batch_definitions = {
            "ars_display_name": "TEXT",
            "invoice_number": "TEXT",
            "ncf": "TEXT",
            "invoice_date": "TEXT",
            "ncf_expiration_date": "TEXT",
            "provider_code": "TEXT",
            "provider_name": "TEXT",
            "provider_rnc": "TEXT",
            "ars_rnc": "TEXT",
            "ars_address": "TEXT",
            "ars_phone": "TEXT",
            "ars_email": "TEXT",
            "administrative_notes": "TEXT",
            "director_name": "TEXT",
            "director_title": "TEXT",
            "service_description": "TEXT NOT NULL DEFAULT 'EMERGENCIA'",
            "specialty_default": "TEXT NOT NULL DEFAULT 'EMERGENCIOLOGÍA'",
            "discount": "REAL NOT NULL DEFAULT 0",
            "itbis": "REAL NOT NULL DEFAULT 0",
            "last_export_path": "TEXT",
            "last_exported_at": "TEXT",
            "last_export_signature": "TEXT",
            "sent_at": "TEXT",
            "sent_by": "TEXT",
            "sent_receipt_count": "INTEGER",
            "sent_total": "NUMERIC(14,2)",
            "sent_invoice_number": "TEXT",
            "sent_ncf": "TEXT",
            "sent_ars": "TEXT",
            "sent_period_year": "INTEGER",
            "sent_period_month": "INTEGER",
        }
        for column_name, definition in batch_definitions.items():
            if batch_columns and column_name not in batch_columns:
                con.execute(
                    f"ALTER TABLE billing_batches ADD COLUMN {column_name} {definition}"
                )
        con.execute(
            "ALTER TABLE billing_batches ALTER COLUMN status SET DEFAULT 'PENDIENTE'"
        )
        con.execute(
            "ALTER TABLE billing_batches DROP CONSTRAINT IF EXISTS billing_batches_status_check"
        )
        con.execute(
            "ALTER TABLE billing_batches ADD CONSTRAINT billing_batches_status_check "
            "CHECK(status IN ('PENDIENTE','ENVIADO','BORRADOR','CERRADO','CANCELADO'))"
        )
        con.execute(
            "UPDATE billing_batches SET status='PENDIENTE' WHERE status='BORRADOR'"
        )
        con.execute(
            """UPDATE billing_batches
               SET sent_at=COALESCE(sent_at,last_exported_at,updated_at),
                   sent_by=COALESCE(sent_by,updated_by)
               WHERE status IN ('ENVIADO','CERRADO')"""
        )
        duplicate_receipts = con.execute(
            """SELECT recibo_id,COUNT(DISTINCT batch_id) AS batches
               FROM billing_batch_receipts
               WHERE included=1 AND recibo_id IS NOT NULL
               GROUP BY recibo_id
               HAVING COUNT(DISTINCT batch_id)>1
               LIMIT 20"""
        ).fetchall()
        duplicate_admissions = con.execute(
            """SELECT admission_source_instance_id,admission_attention_id,
                      COUNT(DISTINCT batch_id) AS batches
               FROM billing_batch_receipts
               WHERE included=1 AND admission_attention_id IS NOT NULL
               GROUP BY admission_source_instance_id,admission_attention_id
               HAVING COUNT(DISTINCT batch_id)>1
               LIMIT 20"""
        ).fetchall()
        if duplicate_receipts or duplicate_admissions:
            app.write_runtime_log(
                "Listados ARS: se detectaron relaciones duplicadas existentes; "
                "no se crearon restricciones globales hasta corregirlas."
            )
        else:
            con.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS
                   uq_billing_batch_receipts_receipt_global
                   ON billing_batch_receipts(recibo_id)
                   WHERE included=1 AND recibo_id IS NOT NULL"""
            )
            con.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS
                   uq_billing_batch_receipts_admission_global
                   ON billing_batch_receipts(
                       admission_source_instance_id,admission_attention_id
                   ) WHERE included=1 AND admission_attention_id IS NOT NULL"""
            )
        con.execute("ALTER TABLE billing_batches ENABLE ROW LEVEL SECURITY")
        con.execute("ALTER TABLE billing_batch_receipts ENABLE ROW LEVEL SECURITY")
        con.execute(
            """UPDATE billing_batch_receipts AS br
               SET cedula_snapshot=COALESCE(
                       NULLIF(TRIM(COALESCE(br.cedula_snapshot,'')),''),
                       NULLIF(TRIM(COALESCE(r.admission_cedula_snapshot,'')),'')
                   ),
                   document_type_snapshot=COALESCE(
                       NULLIF(TRIM(COALESCE(br.document_type_snapshot,'')),''),
                       CASE
                           WHEN NULLIF(TRIM(COALESCE(br.nss_snapshot,'')),'') IS NOT NULL
                                OR NULLIF(TRIM(COALESCE(r.admission_nss_snapshot,'')),'') IS NOT NULL
                           THEN 'NSS'
                           ELSE 'CÉDULA'
                       END
                   ),
                   document_number_snapshot=COALESCE(
                       NULLIF(TRIM(COALESCE(br.document_number_snapshot,'')),''),
                       NULLIF(TRIM(COALESCE(br.nss_snapshot,'')),''),
                       NULLIF(TRIM(COALESCE(r.admission_nss_snapshot,'')),''),
                       NULLIF(TRIM(COALESCE(r.admission_cedula_snapshot,'')),'')
                   ),
                   authorization_snapshot=COALESCE(
                       NULLIF(TRIM(COALESCE(br.authorization_snapshot,'')),''),
                       NULLIF(TRIM(COALESCE(r.numero_autorizacion,'')),''),
                       r.numero::TEXT
                   ),
                   service_date_snapshot=COALESCE(
                       NULLIF(TRIM(COALESCE(br.service_date_snapshot,'')),''),
                       NULLIF(TRIM(COALESCE(r.fecha,'')),'')
                   ),
                   specialty_snapshot=COALESCE(
                       NULLIF(TRIM(COALESCE(br.specialty_snapshot,'')),''),
                       'EMERGENCIOLOGÍA'
                   )
               FROM recibos AS r
               WHERE r.id=br.recibo_id
                 AND br.last_edited_at IS NULL"""
        )
        con.execute(
            "UPDATE recibos SET estado_facturacion='SIN_CLASIFICAR' "
            "WHERE estado_facturacion IS NULL OR TRIM(estado_facturacion)=''"
        )
        con.execute(
            "ALTER TABLE recibos ALTER COLUMN estado_facturacion SET DEFAULT 'PENDIENTE'"
        )
        con.execute(
            "ALTER TABLE recibos ALTER COLUMN estado_facturacion SET NOT NULL"
        )
        con.execute(
            """UPDATE recibos
               SET estado_documento=CASE
                   WHEN estado_facturacion='FACTURADO' THEN 'FINAL'
                   WHEN NULLIF(TRIM(COALESCE(numero_autorizacion,'')),'') IS NOT NULL
                       THEN 'LISTO_AUDITORIA'
                   ELSE 'PRELIMINAR'
               END
               WHERE estado_documento IS NULL OR TRIM(estado_documento)=''"""
        )
        con.execute(
            "UPDATE recibos SET estado_documento='FINAL' "
            "WHERE estado_facturacion='FACTURADO' AND estado_documento<>'FINAL'"
        )
        con.execute(
            """UPDATE recibos SET estado_documento='LISTO_AUDITORIA'
               WHERE estado_facturacion IN ('PENDIENTE','SIN_CLASIFICAR')
                 AND estado_documento='PRELIMINAR'
                 AND (COALESCE(tipo_cobertura,'ASEGURADO')='NO_ASEGURADO'
                      OR NULLIF(TRIM(COALESCE(numero_autorizacion,'')),'') IS NOT NULL)"""
        )
        con.execute(
            """UPDATE recibos
               SET auditoria_asignada_a=NULL, auditoria_asignada_at=NULL
               WHERE estado_documento='PRELIMINAR'
                 AND auditoria_asignada_a IS NOT NULL"""
        )
        con.execute(
            "ALTER TABLE recibos ALTER COLUMN estado_documento SET DEFAULT 'PRELIMINAR'"
        )
        con.execute(
            "ALTER TABLE recibos ALTER COLUMN estado_documento SET NOT NULL"
        )
        con.execute(
            "ALTER TABLE recibos DROP CONSTRAINT IF EXISTS recibos_estado_documento_check"
        )
        con.execute(
            "ALTER TABLE recibos ADD CONSTRAINT recibos_estado_documento_check "
            "CHECK(estado_documento IN ('PRELIMINAR','LISTO_AUDITORIA','FINAL'))"
        )
        con.execute(
            "ALTER TABLE recibos DROP CONSTRAINT IF EXISTS recibos_estado_facturacion_check"
        )
        con.execute(
            "ALTER TABLE recibos ADD CONSTRAINT recibos_estado_facturacion_check "
            "CHECK(estado_facturacion IN ('PENDIENTE','FACTURADO','NO_FACTURADO','SIN_CLASIFICAR'))"
        )
        history_columns = {
            "evento_tipo": "TEXT NOT NULL DEFAULT 'CAMBIO_ESTADO'",
            "motivo_codigo": "TEXT",
            "checklist_json": "TEXT",
            "preflight_json": "TEXT",
            "riesgo": "INTEGER NOT NULL DEFAULT 0",
        }
        history_cursor = con.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name='recibo_facturacion_history'"
        )
        history_existing = {row[0] for row in history_cursor.fetchall()}
        for column_name, column_definition in history_columns.items():
            if column_name not in history_existing:
                con.execute(
                    f"ALTER TABLE recibo_facturacion_history ADD COLUMN "
                    f"{column_name} {column_definition}"
                )
        con.executescript(POST_MIGRATION_INDEXES)
        _apply_receipt_history_performance_migration(con)
        con.execute(
            "DROP INDEX IF EXISTS uq_recibos_admission_attention_active"
        )
        con.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "uq_recibos_admission_source_attention_active "
            "ON recibos(COALESCE(admission_source_instance_id,'LEGACY'), "
            "admission_atencion_id) "
            "WHERE admission_atencion_id IS NOT NULL AND is_deleted=0"
        )

        con.execute(
            """UPDATE recibos r SET pdf_synced=1, pdf_sync_error=NULL
               WHERE r.pdf_synced=0
                 AND EXISTS (
                     SELECT 1 FROM pdf_storage p
                     WHERE p.filename=r.pdf_filename
                 )"""
        )

        # Alinea la secuencia una sola vez sin retrocederla ni duplicar números.
        con.execute("CREATE SEQUENCE IF NOT EXISTS recibos_numero_seq")
        max_numero = int(
            con.execute("SELECT COALESCE(MAX(numero), 0) FROM recibos").fetchone()[0]
        )
        sequence_row = con.execute(
            "SELECT last_value, is_called FROM recibos_numero_seq"
        ).fetchone()
        sequence_value = int(sequence_row[0]) if bool(sequence_row[1]) else 0
        sequence_target = max(max_numero, sequence_value)
        con.execute(
            "SELECT setval('recibos_numero_seq', %s, %s)",
            (max(sequence_target, 1), sequence_target > 0),
        )

        cur = con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'ars'")
        ars_cols = {row[0] for row in cur.fetchall()}
        if "is_active" not in ars_cols:
            con.execute("ALTER TABLE ars ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")

        cur = con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'universal_items'")
        univ_cols = {row[0] for row in cur.fetchall()}
        if "is_active" not in univ_cols:
            con.execute("ALTER TABLE universal_items ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")

        cur = con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'ars_items'")
        ars_items_cols = {row[0] for row in cur.fetchall()}
        if "is_active" not in ars_items_cols:
            con.execute("ALTER TABLE ars_items ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")

        cur = con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'user_preferences'")
        prefs_cols = {row[0] for row in cur.fetchall()}
        if "auto_add_bajante_cateter" not in prefs_cols:
            con.execute("ALTER TABLE user_preferences ADD COLUMN auto_add_bajante_cateter INTEGER NOT NULL DEFAULT 1")

        _apply_sent_batch_reports_migration(con)

    with app.db_connect() as con:
        from diagnosis_recommendation_schema import SCHEMA_SQL as recommendation_schema

        con.executescript(recommendation_schema)
        cur = con.execute("SELECT COUNT(*) AS c FROM users WHERE role=%s", (app.ROLE_ADMIN,))
        has_admin = int(cur.fetchone()["c"]) > 0
        if not has_admin:
            pwd_hash, pwd_salt = app.hash_secret("admin123", compatible=True)
            ans_hash, ans_salt = app.hash_secret("admin", compatible=True)
            con.execute(
                """
                INSERT INTO users(
                    full_name, username, role, password_hash, password_salt,
                    security_question, security_answer_hash, security_answer_salt,
                    is_active, created_at
                ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                ("Administrador del sistema", "admin", app.ROLE_ADMIN, pwd_hash, pwd_salt, "Respuesta temporal", ans_hash, ans_salt, 1, app.now_str())
            )
