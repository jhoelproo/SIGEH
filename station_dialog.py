"""Administrative view for station versions, update status and local preferences."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_blocking_work import run_without_freezing
from sigeh_product import APP_VERSION
from station_metrics import TARGETS
from station_monitor import DatabaseError, list_stations
from update_channel import CHANNELS, channel, save_channel

NAMES = {
    "login": "Inicio de sesión",
    "history": "Historial",
    "validation": "Validación",
    "receipt": "Recibo",
    "pdf": "PDF",
    "shift": "Cambio de turno",
    "database": "Consulta de sesión",
}


def describe(row: dict) -> str:
    if not row.get("version"):
        return "Sin informe"
    if row.get("failure"):
        return "Error de actualización"
    if not row.get("recent"):
        return "Sin señal reciente"
    return "Al día" if row["version"] == APP_VERSION else "Versión distinta"


def performance_text(row: dict) -> str:
    lines = []
    metrics = row.get("metrics") or {}
    for key, label in NAMES.items():
        if key in metrics:
            item = metrics[key]
            mark = " (sobre el objetivo)" if item["p95"] > TARGETS[key] else ""
            lines.append(
                f"{label}  {item['p95']} ms · {item['samples']} muestras{mark}"
            )
    return "   /   ".join(lines) or "Sin mediciones disponibles para esta estación."


class StationDialog(QDialog):
    def __init__(self, parent: QWidget | None, connect: Callable):
        super().__init__(parent)
        self.connect_db = connect
        self.rows: list[dict] = []
        self.setWindowTitle("Estado de estaciones")
        self.resize(1100, 580)
        self.resize(
            self.size().boundedTo(self.screen().availableGeometry().size() * 0.92)
        )
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        header.addWidget(self.summary, 1)
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(self.reload)
        header.addWidget(refresh)
        layout.addLayout(header)
        headings = [
            "Estación",
            "Estado",
            "SIGEH",
            "Canal",
            "Última señal",
            "Base de datos",
            "Pendientes",
            "Lanzador",
            "Versión desde",
            "Último error",
        ]
        self.table = QTableWidget(0, len(headings))
        self.table.setHorizontalHeaderLabels(headings)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.currentCellChanged.connect(self.show_metrics)
        layout.addWidget(self.table, 1)
        layout.addWidget(
            QLabel(
                "Tiempo de respuesta · percentil 95 de las últimas 64 muestras por operación"
            )
        )
        self.details = QLabel()
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Canal para este perfil de Windows"))
        self.choice = QComboBox()
        for key, label in CHANNELS.items():
            self.choice.addItem(label, key)
        self.choice.setCurrentIndex(self.choice.findData(channel()))
        controls.addWidget(self.choice)
        save = QPushButton("Guardar canal")
        save.clicked.connect(self.save)
        controls.addWidget(save)
        controls.addStretch()
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        controls.addWidget(close)
        layout.addLayout(controls)
        self.notice = QLabel(
            "Los cambios se aplican en la próxima búsqueda. Volver a Estable no instala versiones anteriores."
        )
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.reload()

    def reload(self) -> None:
        self.table.setRowCount(0)
        self.details.clear()
        self.rows = []
        try:
            self.rows = run_without_freezing(
                self, "Consultando estaciones…", lambda: list_stations(self.connect_db)
            )
        except (DatabaseError, OSError, RuntimeError):
            self.summary.setText(
                "No se pudo consultar el estado. Reintenta al recuperar la conexión."
            )
            return
        self.summary.setText(
            f"{len(self.rows)} estaciones conocidas · Referencia local {APP_VERSION} · Señal reciente en los últimos 3 minutos"
        )
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows):
            self.fill_row(index, row)
        if self.rows:
            self.table.setCurrentCell(0, 0)

    def fill_row(self, index: int, row: dict) -> None:
        latency = row.get("latency")
        cells = (
            row["name"],
            describe(row),
            row.get("version"),
            CHANNELS.get(row.get("channel", "")),
            row.get("last_seen"),
            f"{latency} ms" if latency is not None else None,
            row.get("pending"),
            row.get("launcher"),
            row.get("version_since"),
            row.get("failure"),
        )
        for column, value in enumerate(cells):
            item = QTableWidgetItem("—" if value is None or value == "" else str(value))
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
            )
            self.table.setItem(index, column, item)

    def show_metrics(self, index: int) -> None:
        if 0 <= index < len(self.rows):
            self.details.setText(performance_text(self.rows[index]))

    def save(self) -> None:
        selected = self.choice.currentData()
        if selected != "stable":
            answer = QMessageBox.question(
                self,
                "Canal de prueba",
                "Este perfil podrá instalar versiones preliminares. ¿Es un equipo de prueba?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.choice.setCurrentIndex(self.choice.findData(channel()))
                return
        try:
            save_channel(selected)
            self.notice.setText(
                f"Canal {CHANNELS[selected]} guardado para este perfil. Se aplicará en la próxima búsqueda."
            )
        except OSError:
            self.notice.setText(
                "No se pudo guardar el canal. Comprueba los permisos de este perfil."
            )
