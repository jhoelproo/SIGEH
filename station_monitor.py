"""Optional health reporting. Every write runs outside the user transaction."""

import json
import logging
from collections.abc import Callable
from threading import Lock
from time import monotonic
from typing import Any

from psycopg2 import Error as DatabaseError

from sigeh_product import APP_VERSION
from station_metrics import measurements
from update_channel import channel, launcher_status
from updater import failed_update_marker

INTERVAL_SECONDS = 120
SCHEMA = """
CREATE TABLE IF NOT EXISTS public.sigeh_station_status(
    device_id TEXT PRIMARY KEY, name TEXT NOT NULL, version TEXT NOT NULL,
    channel TEXT NOT NULL, latency INT NOT NULL, pending INT,
    launcher TEXT, failure TEXT, metrics JSONB NOT NULL, seen TIMESTAMPTZ NOT NULL DEFAULT now(),
    version_since TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE public.sigeh_station_status ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sigeh_station_status FROM PUBLIC;
DO $$ BEGIN
    IF EXISTS(SELECT FROM pg_roles WHERE rolname='anon') THEN
        REVOKE ALL ON public.sigeh_station_status FROM anon;
    END IF;
    IF EXISTS(SELECT FROM pg_roles WHERE rolname='authenticated') THEN
        REVOKE ALL ON public.sigeh_station_status FROM authenticated;
    END IF;
END $$;
"""
WRITE = """
INSERT INTO public.sigeh_station_status AS s
(device_id,name,version,channel,latency,pending,launcher,failure,metrics)
VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
ON CONFLICT (device_id) DO UPDATE SET
    name=excluded.name, version=excluded.version, channel=excluded.channel,
    latency=excluded.latency, pending=excluded.pending, launcher=excluded.launcher, failure=excluded.failure,
    metrics=excluded.metrics, seen=now(),
    version_since=CASE WHEN s.version=excluded.version THEN s.version_since ELSE now() END
"""
READ = """
WITH known AS (
    SELECT DISTINCT ON(device_id) device_id,device_name,last_seen
    FROM public.active_sessions WHERE device_id IS NOT NULL AND device_id <> ''
    ORDER BY device_id,last_seen DESC
)
SELECT COALESCE(s.name,k.device_name,'Equipo') AS name,s.version,s.channel,
       s.latency,s.pending,s.launcher,s.failure,s.metrics,
       s.seen >= now()-interval '3 minutes' AS recent,
       COALESCE(to_char(s.seen AT TIME ZONE 'America/Santo_Domingo','YYYY-MM-DD HH24:MI:SS'),k.last_seen) AS last_seen,
       to_char(s.version_since AT TIME ZONE 'America/Santo_Domingo','YYYY-MM-DD HH24:MI') AS version_since
FROM public.sigeh_station_status s FULL JOIN known k USING(device_id)
ORDER BY name
"""


def list_stations(connect: Callable) -> list[dict]:
    with connect() as db:
        return [dict(row) for row in db.execute(READ).fetchall()]


def failure_status(stage: str) -> str | None:
    # Do not transmit exception text, paths, URLs or arbitrary marker values.
    if failed_update_marker().is_file():
        return "Instalación"
    return stage if stage and stage != "OK" else None


class Reporter:
    def __init__(self) -> None:
        self._lock = Lock()
        self._due = 0.0
        self.pending: int | None = None
        self._ready = False

    def update_pending(self, state: dict) -> None:
        value = state.get("pending_sync_count")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            self.pending = value

    def _prepare(self, db: Any) -> None:
        db.execute("SET LOCAL lock_timeout='500ms'")
        db.execute("SET LOCAL statement_timeout='2s'")
        if self._ready:
            return
        if not db.execute(
            "SELECT 1 WHERE to_regclass('public.sigeh_station_status') IS NOT NULL"
        ).fetchone():
            db.execute("SELECT pg_advisory_xact_lock(hashtext('sigeh-station-status'))")
            db.execute(SCHEMA)

    def publish(
        self,
        connect: Callable,
        identity: Callable,
        latency: float,
        *,
        now: float | None = None,
    ) -> None:
        stamp = monotonic() if now is None else now
        with self._lock:
            if stamp < self._due:
                return
            self._due = stamp + INTERVAL_SECONDS
        try:
            device, name = identity()
            launcher, stage = launcher_status()
            with connect() as db:
                self._prepare(db)
                db.execute(
                    WRITE,
                    (
                        device,
                        name,
                        APP_VERSION,
                        channel(),
                        round(latency),
                        self.pending,
                        launcher,
                        failure_status(stage),
                        json.dumps(measurements.snapshot()),
                    ),
                )
            self._ready = True
        except (DatabaseError, OSError, RuntimeError, ValueError, TypeError) as exc:
            self._ready = False
            logging.getLogger(__name__).warning("STATION_REPORT %s", type(exc).__name__)


reporter = Reporter()
