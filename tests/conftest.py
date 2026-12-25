import os

import psycopg2
from psycopg2.extensions import parse_dsn
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
import pytest

# On a development PC resolve_database_url() finds the real hospital database,
# so a test that forgets to replace a query would reach production. This runs
# before any test module imports CALCULOS_QT.
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
blocked_connections = []

# libpq sends every connection to this address whatever host it names, so child
# processes, which do not load this file, cannot leave the computer either.
os.environ["PGHOSTADDR"] = "127.0.0.1"

# On a linked station these name the real Gynecology system. Dropped unread, so
# neither a test nor its child processes can send anything there.
for _name in [name for name in os.environ if name.upper().startswith("GINECO")]:
    del os.environ[_name]

_open_connection = psycopg2._connect


def _open_local_connection(dsn, *args, **kwargs):
    """Stand below psycopg2.connect, which the pools and every caller go through."""
    target = parse_dsn(dsn)
    hosts = target.get("host", "").split(",")
    hosts += target.get("hostaddr", "127.0.0.1").split(",")
    if "service" in target or not LOCAL_HOSTS.issuperset(hosts):
        blocked_connections.append(
            os.environ.get("PYTEST_CURRENT_TEST", "fuera de una prueba")
        )
        raise RuntimeError(
            "Conexión PostgreSQL bloqueada: el servidor no es local. "
            "Las pruebas nunca deben usar la base real."
        )
    return _open_connection(dsn, *args, **kwargs)


psycopg2._connect = _open_local_connection


def pytest_terminal_summary(terminalreporter):
    """Name the blocked attempts: the application often swallows the error."""
    if blocked_connections:
        terminalreporter.section("conexiones PostgreSQL externas bloqueadas")
        for test in sorted(set(blocked_connections)):
            terminalreporter.line(test)


@pytest.fixture(scope="session", autouse=True)
def qt_application():
    """Keep Qt alive across modules that share native event queues."""
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def isolated_program_data(tmp_path_factory, monkeypatch):
    """The launcher keeps a station copy under %PROGRAMDATA%; never the real one."""
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path_factory.mktemp("programdata")))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item):
    yield
    if QApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(scope="module", autouse=True)
def release_module_widgets(qt_application):
    """Delete the windows, pages and dialogs a test module leaves behind.

    Many tests build pages without deleting them. Across a combined run
    thousands of hidden widgets piled up, so an application-wide
    setStyleSheet repolished all of them (minutes per teardown) and the run
    could end in an access violation. Only widgets created during the module
    are released, after its own fixtures; deleteLater skips closeEvent
    prompts.
    """
    import shiboken6

    def key(widget):
        return shiboken6.getCppPointer(widget)[0]

    before = {key(widget) for widget in QApplication.topLevelWidgets()}
    yield
    for widget in QApplication.topLevelWidgets():
        if shiboken6.isValid(widget) and key(widget) not in before:
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
