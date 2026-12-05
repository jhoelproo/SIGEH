SET LOCAL lock_timeout = '750ms';
SET LOCAL statement_timeout = '5s';

CREATE INDEX IF NOT EXISTS idx_admission_audit_committed_handoff_turn
ON public.admission_operational_audit (
    operational_session_id, (details_json->'result'->>'old_turn_id'), id DESC
)
WHERE event_type = 'TURN_HANDOFF_TRANSITION'
  AND details_json->>'status' = 'COMMITTED';

CREATE INDEX IF NOT EXISTS idx_recibo_items_recibo_id
ON public.recibo_items (recibo_id);
