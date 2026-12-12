SET LOCAL lock_timeout = '750ms';
SET LOCAL statement_timeout = '30s';

CREATE INDEX IF NOT EXISTS idx_admission_sync_events_turn
ON public.admission_sync_events (turn_id);
