"""The relief after a logout, on the real SQL and unique indexes.

Disposable PostgreSQL from the existing fixture; synthetic data; never production.
"""

import psycopg2
import pytest
from psycopg2.extras import DictCursor

from admission_hybrid import (
    POSTGRES_HYBRID_SCHEMA,
    AdmissionWriteBlocked,
    OperationalSessionService,
    StationRole,
)
from tests import test_billing_consistency_postgres as pg

server = pg.server
OUTGOING = {"id": 8, "username": "saliente", "role": "auxiliar"}
INCOMING = {"id": 9, "username": "entrante", "role": "auxiliar"}


class Connection(pg.Connection):
    def execute(self, sql, params=()):
        cursor = self.raw.cursor(cursor_factory=DictCursor)
        cursor.execute(sql, params)
        return cursor


@pytest.fixture
def central(server):
    with Connection(server) as con:
        con.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        con.execute(
            "CREATE TABLE active_sessions(session_id TEXT PRIMARY KEY,"
            "username TEXT,device_id TEXT,is_active INTEGER)"
        )
        for table in ("admission_attention_projection", "admission_sync_events"):
            con.execute(f"CREATE TABLE {table}(turn_id BIGINT)")
        for statement in POSTGRES_HYBRID_SCHEMA.split(";"):
            # Only the station and turn tables; the rest needs the V15 schema.
            if "admission_operational_" in statement:
                con.execute(statement)
    service = OperationalSessionService(lambda: Connection(server))
    admin = {"id": 1, "username": "admin", "role": "administrador"}
    attach(service, admin, "PC-A", "LOGIN-0")
    with Connection(server) as con:
        con.execute(
            "UPDATE admission_operational_sessions SET active_user_id='8',"
            "active_username='saliente',turn_id=500,turn_code='8AM_8PM'"
        )
    attach(service, OUTGOING, "PC-A", "LOGIN-A")
    return service


def attach(service, user, device, login):
    with service.connection_factory() as con:
        con.execute(
            "INSERT INTO active_sessions VALUES(%s,%s,%s,1)",
            (login, user["username"], device),
        )
    return service.attach_device(
        login_username=user["username"], login_user_id=user["id"],
        login_role=user["role"], device_id=device, login_session_id=login,
    )


def state(service, user, device, login):
    return service.resolve_operational_state(
        current_user=user, current_session_id=login, current_device_id=device
    )


def claim(service, device="PC-B"):
    return service.claim_available_primary(
        current_user=INCOMING, device_id=device, login_session_id="LOGIN-B"
    )


@pytest.mark.parametrize("device", ["PC-A", "PC-B"])
def test_relief_after_logout(central, device):
    assert state(central, OUTGOING, "PC-A", "LOGIN-A").device_role is StationRole.PRIMARY
    central.release_login_session(device_id="PC-A", login_session_id="LOGIN-A")
    attach(central, INCOMING, device, "LOGIN-B")
    assert state(central, INCOMING, device, "LOGIN-B").primary_available

    claimed = claim(central, device)
    assert (claimed.active_username, claimed.turn_id) == ("saliente", 500)
    ready = state(central, INCOMING, device, "LOGIN-B")
    assert ready.device_role is StationRole.PRIMARY and ready.can_change_turn

    result = central.transition_primary_user(
        operational_session_id=claimed.operational_session_id,
        primary_device_id=device, new_login_session_id="LOGIN-B",
        new_user=INCOMING, new_turn_id=None, allocate_central_turn_id=True,
        new_turn_code="8PM_8AM", expected_generation=claimed.generation,
        expected_previous_turn_id=500,
        invalidate_only_previous_user_secondaries=True,
    )
    assert result.committed and result.operational_session.turn_id > 500
    assert state(central, INCOMING, device, "LOGIN-B").write_allowed


def test_only_a_silent_primary_can_be_claimed(central):
    attach(central, INCOMING, "PC-B", "LOGIN-B")
    assert not state(central, INCOMING, "PC-B", "LOGIN-B").primary_available
    with pytest.raises(AdmissionWriteBlocked, match="Otra estación"):
        claim(central)

    with central.connection_factory() as con:
        con.execute(
            "UPDATE admission_operational_sessions "
            "SET primary_last_seen=NOW()-INTERVAL '31 minutes'"
        )
    assert state(central, INCOMING, "PC-B", "LOGIN-B").primary_available
    assert claim(central).primary_device_id == "PC-B"
    # The previous station reconnects as secondary and can keep working.
    attach(central, OUTGOING, "PC-A", "LOGIN-A2")
    returned = state(central, OUTGOING, "PC-A", "LOGIN-A2")
    assert returned.device_role is StationRole.SECONDARY and returned.write_allowed
