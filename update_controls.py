"""Non-blocking manual checks using the same channel as the startup launcher."""

import logging
from threading import Thread

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QMessageBox, QPushButton

from sigeh_product import APP_VERSION
from sigeh_update import get_latest_release, is_newer, resolve_release_payload
from app_icons import APP_ICONS

LOGGER = logging.getLogger("sigeh.update")


def failure_code(error: BaseException) -> str:
    """Stable cause of a failed check; the error text itself is never shown."""
    code = getattr(error, "code", "")
    if isinstance(code, str) and code:
        return code
    from network_trust import classify_network_error

    return classify_network_error(error)


class UpdateCheckWorker(QObject):
    checked = Signal(str, bool)
    failed = Signal(str)
    finished = Signal()

    def start(self):
        Thread(target=self.run, name="SIGEH-update-check", daemon=True).start()

    def run(self):
        try:
            release = get_latest_release(timeout=6)
            available = is_newer(release.version, APP_VERSION)
            if available:
                resolve_release_payload(release, timeout=6)
            self.checked.emit(release.version, available)
        except Exception as error:
            code = failure_code(error)
            # Logged so the next "no se pudieron comprobar" can be diagnosed.
            LOGGER.warning(
                "UPDATE_CHECK_FAILED code=%s error_type=%s", code, type(error).__name__
            )
            self.failed.emit(code)
        finally:
            self.finished.emit()


class UpdateCheckControl(QObject):
    def __init__(self, parent, log=None):
        super().__init__(parent)
        self.log = log
        self.button = QPushButton(parent)
        self.button.setObjectName("CheckUpdatesButton")
        self.button.setProperty("semanticIcon", "refresh")
        self.button.setProperty("semanticIconColor", "#FFFFFF")
        self.button.setIcon(APP_ICONS.icon("refresh", color="#FFFFFF"))
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.setStyleSheet(
            "QPushButton {background:#1267B2;color:#FFFFFF;border:1px solid #398AD1;"
            "border-radius:6px;padding:0;}"
            "QPushButton:hover {background:#187ACB;}"
            "QPushButton:disabled {background:#334B62;border-color:#52677B;}"
        )
        self.button.setAccessibleName("Buscar actualizaciones")
        self.button.setToolTip("Buscar actualizaciones de SIGEH")
        self.button.setFixedSize(36, 36)
        self.button.clicked.connect(self.start)
        self.worker = None

    def start(self):
        if self.worker is not None:
            return
        self.button.setEnabled(False)
        self.button.setToolTip("Buscando actualizaciones…")
        self.worker = UpdateCheckWorker()
        self.worker.checked.connect(self._checked)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.start()

    def _checked(self, version, available):
        if available:
            message = (
                f"SIGEH {version} está disponible.\n\n"
                "Guarda tu trabajo y cierra el sistema. Al volver a abrir SIGEH.exe, "
                "se descargará e instalará la actualización."
            )
        else:
            message = f"SIGEH {APP_VERSION} está actualizado."
        QMessageBox.information(self.parent(), "Actualizaciones de SIGEH", message)

    def _failed(self, code=""):
        from network_trust import user_hint

        hint = user_hint(code)
        if callable(self.log):
            self.log(f"UPDATE_CHECK_FAILED code={code or 'UNKNOWN'}")
        QMessageBox.information(
            self.parent(),
            "Actualizaciones de SIGEH",
            "No se pudieron comprobar las actualizaciones. Puedes seguir trabajando "
            "y volver a intentarlo cuando haya conexión."
            + (f"\n\n{hint}" if hint else "")
            + (f"\n\nCódigo: {code}" if code else ""),
        )

    def _finished(self):
        self.worker = None
        self.button.setEnabled(True)
        self.button.setToolTip("Buscar actualizaciones de SIGEH")
