"""Deactivating an account from its screen, on the full central schema."""

import pytest

import CALCULOS_QT as app
from tests import test_pediatric_area_postgres as area

server = area.server
central = area.central
clean = area.clean

ADMIN = {"username": "admin.qa", "role": app.ROLE_ADMIN, "is_active": 1}
USER = "auxiliar.qa"


@pytest.fixture
def screen(central, monkeypatch):
    toasts = []

    class Toast:
        def __init__(self, text, _parent, is_error=False):
            toasts.append((text, is_error))

        def show(self):
            pass

    monkeypatch.setattr(app, "FloatingToast", Toast)
    with central() as con:
        con.execute("TRUNCATE users,active_sessions,action_history CASCADE")
        for username, role in ((ADMIN["username"], app.ROLE_ADMIN), (USER, app.ROLE_AUX)):
            con.execute(
                """INSERT INTO users(full_name,username,role,password_hash,password_salt,
                     security_question,security_answer_hash,security_answer_salt,
                     is_active,created_at) VALUES(%s,%s,%s,'','','','','',1,'')""",
                (username.upper(), username, role),
            )
    dialog = app.UsersAdminDialog(ADMIN)
    dialog.toasts = toasts
    dialog.table.selectRow(shown(dialog).index(USER))
    yield dialog
    dialog.close()


def shown(dialog, column=0):
    return [dialog.table.item(row, column).text() for row in range(dialog.table.rowCount())]


@pytest.mark.parametrize("sessions", [0, 1, 2])
def test_the_account_is_deactivated_closed_logged_and_refreshed(central, screen, sessions):
    for number in range(sessions):
        app.register_active_session(
            USER, f"LOGIN-{number}", device_id=f"PC-{number}", device_name=f"PC-{number}"
        )
    app.register_active_session(ADMIN["username"], "LOGIN-ADMIN", device_id="PC-ADMIN")

    screen.toggle_active()

    assert app.get_user(USER)["is_active"] == 0
    assert shown(screen, 3)[shown(screen).index(USER)] == "Inactiva"
    assert screen.toasts == [("✅ Estado actualizado", False)]
    with central() as con:
        closed = con.execute(
            "SELECT is_active,logout_reason FROM active_sessions WHERE username=%s", (USER,)
        ).fetchall()
        logged = con.execute("SELECT username,action,details FROM action_history").fetchall()
    assert [tuple(row) for row in closed] == [(0, "Usuario desactivado")] * sessions
    assert [tuple(row) for row in logged] == [
        (ADMIN["username"], "Cambiar estado usuario", f"{USER} -> inactivo")
    ]
    assert list(app.get_active_sessions_map()) == [ADMIN["username"]]

    screen.toggle_active()

    assert app.get_user(USER)["is_active"] == 1
    assert shown(screen, 3)[shown(screen).index(USER)] == "Activa"


@pytest.mark.parametrize("which", [{}, {"close_all": True}, {"session_id": "LOGIN-9"}])
def test_closing_a_session_remotely_still_needs_one(screen, which):
    with pytest.raises(ValueError, match="no tiene una sesión activa"):
        app.request_remote_logout(USER, ADMIN["username"], **which)
