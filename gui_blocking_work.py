"""Run blocking I/O off the GUI thread while the window keeps responding.

The shift change used to run the backup, the central PostgreSQL handoff and
the SQLite billing closure on the GUI thread.  Any slow disk, busy SQLite lock
or slow network froze every window ("No responde") until it finished.

``run_without_freezing`` keeps the caller's sequential control flow: it runs
one function in a worker thread and waits in a nested Qt event loop, so the
caller still receives the return value or the original exception.  While the
work runs, an application-modal progress dialog blocks user input in every
window, exactly as the old freeze did, but the screen keeps repainting.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

FAST_WORK_SECONDS = 0.15
POLL_MS = 25


def _qt_parent(parent: Any):
    from PySide6.QtWidgets import QWidget

    return parent if isinstance(parent, QWidget) else None


def _busy_dialog(parent: Any, message: str):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QVBoxLayout

    class BusyDialog(QDialog):
        """Progress window the operator cannot dismiss while work runs."""

        def __init__(self):
            super().__init__(_qt_parent(parent))
            self.done_running = False
            self.setObjectName("SigehBlockingWorkDialog")
            self.setWindowTitle("Procesando")
            self.setWindowFlags(
                Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint
            )
            self.setWindowModality(Qt.ApplicationModal)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(24, 20, 24, 20)
            layout.setSpacing(12)
            label = QLabel(message)
            label.setObjectName("SigehBlockingWorkMessage")
            label.setWordWrap(True)
            bar = QProgressBar()
            bar.setRange(0, 0)
            bar.setTextVisible(False)
            layout.addWidget(label)
            layout.addWidget(bar)
            self.setMinimumWidth(360)

        def reject(self):
            if self.done_running:
                super().reject()

        def closeEvent(self, event):
            if self.done_running:
                event.accept()
            else:
                event.ignore()

        def finish(self):
            self.done_running = True
            self.close()
            self.deleteLater()

    return BusyDialog()


def run_without_freezing(
    parent: Any,
    message: str,
    function: Callable[[], Any],
    *,
    fast_seconds: float = FAST_WORK_SECONDS,
) -> Any:
    """Return ``function()`` computed in a worker thread; re-raise its errors.

    Without a running ``QApplication``, or when called off the GUI thread,
    the function runs inline: there is no window to keep alive.
    """
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    if (
        QApplication.instance() is None
        or threading.current_thread() is not threading.main_thread()
    ):
        return function()

    outcome: dict[str, Any] = {}
    finished = threading.Event()

    def work():
        try:
            outcome["value"] = function()
        except BaseException as exc:  # re-raised on the GUI thread
            outcome["error"] = exc
        finally:
            finished.set()

    worker = threading.Thread(target=work, name="sigeh-blocking-work", daemon=True)
    worker.start()
    # Quick work finishes without flashing a progress window.
    if not finished.wait(max(0.0, float(fast_seconds))):
        dialog = _busy_dialog(parent, message)
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(POLL_MS)
        timer.timeout.connect(lambda: finished.is_set() and loop.quit())
        timer.start()
        dialog.show()
        try:
            if not finished.is_set():
                loop.exec()
        finally:
            timer.stop()
            dialog.finish()
    worker.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")
