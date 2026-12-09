from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
import pytest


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
