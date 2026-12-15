"""Per Windows profile, shared by the launcher and manual update check."""

import os
from pathlib import Path
from uuid import uuid4

CHANNELS = {"stable": "Estable", "beta": "Beta", "dev": "Desarrollo"}


def config_file() -> Path:
    return Path(os.getenv("LOCALAPPDATA") or Path.home()) / "SIGEH" / "update-channel"


def channel() -> str:
    try:
        selected = config_file().read_text("ascii").strip()
    except (OSError, UnicodeError):
        return "stable"
    return selected if selected in CHANNELS else "stable"


def save_channel(selected: str) -> None:
    if selected not in CHANNELS:
        raise ValueError("Canal no reconocido")
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temp.write_text(selected, "ascii")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def report_launcher(result: str) -> None:
    from sigeh_product import APP_VERSION

    path = config_file().with_name("launcher-status")
    text = f"{APP_VERSION} {result}"
    try:
        if not path.is_file() or path.read_text("utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8")
    except (OSError, UnicodeError):
        return


def launcher_status() -> tuple[str, str]:
    from re import fullmatch

    try:
        text = config_file().with_name("launcher-status").read_text("utf-8")
    except (OSError, UnicodeError):
        return "", ""
    match = fullmatch(
        r"([0-9]+[.][0-9]+[.][0-9]+) (OK|Consulta|Descarga|Instalación)", text
    )
    return (match[1], match[2]) if match else ("", "")
