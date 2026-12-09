"""«Exportar diagnóstico»: one ZIP with the version, recent error codes and logs.

The logs are cut to their most recent part and cleaned before they leave the
PC: connection secrets, passwords, tokens, e-mail addresses, long numbers
(cédula, NSS, teléfono) and the values of patient fields are replaced.  The
local database and the sealed configuration are never included.
"""

from __future__ import annotations

import os
import platform
import re
import sys
import zipfile
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path

MAX_LOG_BYTES = 512 * 1024
MAX_ERROR_CODES = 30

_DATABASE_URL = re.compile(r"(?i)\bpostgres(?:ql)?://\S+")
_SECRET_VALUE = re.compile(
    r"(?i)\b(password|passwd|pwd|passphrase|token|secret|api[_-]?key|authorization)"
    r"(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Cédula (001-0000000-1), teléfono (809-555-0101) and any run of 7+ digits.
_DOCUMENT = re.compile(
    r"(?<!\d)(?:\d{3}-\d{7}-\d|\d{3}-\d{3}-\d{4}|\d{7,})(?!\d)"
)
_PATIENT_FIELD = re.compile(
    r"(?i)\b(nombre|name|patient_name|paciente|cedula|cédula|nss|telefono|teléfono"
    r"|phone|direccion|dirección|address|fecha_nacimiento|birth_date)"
    r"(\s*[=:]\s*)"
    r"(\"[^\"]*\"|'[^']*'|[^\s,;|]+(?: (?![^\s=:]+[=:])[^\s,;|]+)*)"
)
_ERROR_CODE = re.compile(
    r"\b(?:code=([A-Z][A-Z0-9_]{2,})|([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_(?:FAILED|ERROR)))\b"
)


def redact(text: str) -> str:
    """Remove secrets and patient identifiers, keeping the diagnostic shape."""
    text = _DATABASE_URL.sub("[CONEXION]", str(text or ""))
    text = _SECRET_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}[OCULTO]", text)
    text = _EMAIL.sub("[CORREO]", text)
    text = _PATIENT_FIELD.sub(lambda m: f"{m.group(1)}{m.group(2)}[PACIENTE]", text)
    return _DOCUMENT.sub("[NUMERO]", text)


def _tail(path: Path, limit: int = MAX_LOG_BYTES) -> str:
    with path.open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        stream.seek(max(0, size - limit))
        data = stream.read()
    text = data.decode("utf-8", errors="replace")
    if size > limit:
        # Drop the partial first line.
        text = text.split("\n", 1)[-1]
    return text


def default_log_sources(
    app_dir: os.PathLike[str] | str,
    *,
    environment: Mapping[str, str] | None = None,
) -> list[tuple[str, Path]]:
    """Every SIGEH log this PC may have, as (name in the ZIP, path)."""
    env = os.environ if environment is None else environment
    root = Path(app_dir)
    admission_data = Path(
        str(env.get("EMERGENCIAS_DATA_DIR") or "").strip()
        or root / "_internal" / "data"
    )
    programdata = Path(str(env.get("PROGRAMDATA") or r"C:\ProgramData"))
    sources = [
        ("lanzador_log.txt", root / "lanzador_log.txt"),
        ("app_error.log", root / "app_error.log"),
        ("pdf_performance.log", root / "pdf_performance.log"),
        ("main_app.log", programdata / "Hospital" / "LOGS" / "main_app.log"),
    ]
    for folder, prefix in ((root / "logs", "logs"), (admission_data / "LOGS", "admision")):
        if folder.is_dir():
            sources.extend(
                (f"{prefix}/{item.name}", item)
                for item in sorted(folder.glob("*.log"))
                if item.is_file()
            )
    return sources


def _error_codes(texts: Iterable[str]) -> list[str]:
    found: list[str] = []
    for text in texts:
        for line in text.splitlines():
            for match in _ERROR_CODE.finditer(line):
                found.append(match.group(1) or match.group(2))
    return found[-MAX_ERROR_CODES:]


def export_diagnostics(
    destination: os.PathLike[str] | str,
    *,
    sources: Iterable[tuple[str, Path]],
    version: str,
    now: datetime | None = None,
) -> Path:
    """Write the ZIP and return its path; missing logs are listed, not fatal."""
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    moment = now or datetime.now()
    included: list[str] = []
    missing: list[str] = []
    cleaned: dict[str, str] = {}
    for name, path in sources:
        try:
            if not Path(path).is_file():
                missing.append(name)
                continue
            cleaned[name] = redact(_tail(Path(path)))
            included.append(name)
        except OSError as error:
            missing.append(f"{name} (no se pudo leer: {type(error).__name__})")
    codes = _error_codes(cleaned.values())
    summary = "\n".join(
        [
            "SIGEH - diagnóstico",
            f"Versión: {version}",
            f"Generado: {moment.strftime('%Y-%m-%d %H:%M:%S')}",
            f"Windows: {platform.platform()}",
            f"Python: {platform.python_version()}",
            f"Ejecutable empaquetado: {'sí' if getattr(sys, 'frozen', False) else 'no'}",
            "",
            "Últimos códigos de error (el más reciente al final):",
            *(f"  {code}" for code in codes),
            *([] if codes else ["  (ninguno)"]),
            "",
            "Registros incluidos (solo la parte más reciente, sin datos de pacientes):",
            *(f"  {name}" for name in included),
            *([] if included else ["  (ninguno)"]),
            "",
            "Registros no encontrados en esta PC:",
            *(f"  {name}" for name in missing),
            *([] if missing else ["  (ninguno)"]),
            "",
        ]
    )
    temporary = target.with_name(target.name + ".tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("resumen.txt", summary)
        for name, text in cleaned.items():
            archive.writestr(f"registros/{name}", text)
    os.replace(temporary, target)
    return target


def default_file_name(now: datetime | None = None) -> str:
    return f"SIGEH_diagnostico_{(now or datetime.now()).strftime('%Y%m%d_%H%M')}.zip"


def export_diagnostics_interactive(parent, *, app_dir, version) -> Path | None:
    """Ask where to save, write the ZIP and tell the user what to do with it."""
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    suggested = Path.home() / "Desktop" / default_file_name()
    chosen, _filter = QFileDialog.getSaveFileName(
        parent,
        "Exportar diagnóstico de SIGEH",
        str(suggested),
        "Archivo ZIP (*.zip)",
    )
    if not chosen:
        return None
    if not chosen.lower().endswith(".zip"):
        chosen += ".zip"
    try:
        path = export_diagnostics(
            chosen, sources=default_log_sources(app_dir), version=version
        )
    except OSError as error:
        QMessageBox.warning(
            parent,
            "Exportar diagnóstico",
            "No se pudo guardar el diagnóstico en esa carpeta. Elija otra ubicación.\n\n"
            f"Código: DIAGNOSTIC_EXPORT_{type(error).__name__.upper()}",
        )
        return None
    QMessageBox.information(
        parent,
        "Exportar diagnóstico",
        "Diagnóstico guardado en:\n"
        f"{path}\n\n"
        "Envíe este archivo a soporte. No contiene contraseñas, la base de datos "
        "ni los números de cédula, NSS o teléfono.",
    )
    return path


def create_diagnostic_button(parent, *, app_dir, version):
    """Square header button, styled like «Buscar actualizaciones»."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton

    from app_icons import APP_ICONS

    button = QPushButton(parent)
    button.setObjectName("ExportDiagnosticsButton")
    button.setProperty("semanticIcon", "export")
    button.setProperty("semanticIconColor", "#FFFFFF")
    button.setIcon(APP_ICONS.icon("export", color="#FFFFFF"))
    button.setCursor(Qt.PointingHandCursor)
    button.setStyleSheet(
        "QPushButton {background:#1267B2;color:#FFFFFF;border:1px solid #398AD1;"
        "border-radius:6px;padding:0;}"
        "QPushButton:hover {background:#187ACB;}"
    )
    button.setAccessibleName("Exportar diagnóstico")
    button.setToolTip("Exportar diagnóstico para soporte")
    button.setFixedSize(36, 36)
    button.clicked.connect(
        lambda: export_diagnostics_interactive(parent, app_dir=app_dir, version=version)
    )
    return button
