"""Aplica de forma externa una actualizacion completa de la distribucion onedir."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sigeh_product import PRODUCT_ID

WAIT_SECONDS = 60
HEALTH_RESULT_WAIT_SECONDS = 15.0
HEALTH_RESULT_POLL_SECONDS = 0.05
LEGACY_ROLLBACK_MAX_AGE_SECONDS = 600
# A failed install reopens the previous version once; within this window the
# launcher opens the local version instead of retrying the same update.
UPDATE_RETRY_COOLDOWN_SECONDS = 3600
FAILED_UPDATE_MARKER = "ultimo_fallo.json"
# The launcher or an antivirus may hold a file briefly after the launcher exits.
INSTALL_UNLOCK_WAIT_SECONDS = 30.0
UPDATER_TEMP_MAX_AGE_SECONDS = 24 * 3600
PRESERVE_NAMES = ("recibos", "reportes", "respaldos")
PRESERVE_FILES = ("lanzador_log.txt", "pdf_performance.log")
PRESERVE_RELATIVE_DIRECTORIES = (Path("_internal") / "data", Path("data"))
PRESERVE_RELATIVE_FILES = (
    Path(".env"),
    Path("_internal") / ".env",
    Path("database_url.protected"),
    Path("database_url.bundle"),
    Path("_internal") / "database_url.protected",
    Path("_internal") / "database_url.bundle",
    *(
        Path(folder) / filename
        for folder in (".", "_internal")
        for filename in (
            "settings.json",
            "app_settings.json",
            "turnos_config.json",
            "security.json",
            "ars_catalogo.json",
            "logo.jpg",
        )
    ),
    Path("assets") / "logo.jpg",
    Path("_internal") / "assets" / "logo.jpg",
)
UPDATE_PRESERVE_PATHS = (
    *(Path(name) for name in PRESERVE_NAMES),
    *PRESERVE_RELATIVE_DIRECTORIES,
    *(Path(name) for name in PRESERVE_FILES),
    *PRESERVE_RELATIVE_FILES,
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_preserved_local_state(install_dir: Path) -> dict[str, str]:
    """Fingerprint operational data that an update must preserve byte for byte."""
    candidates = set()
    for relative in UPDATE_PRESERVE_PATHS:
        path = Path(install_dir) / relative
        if path.is_file():
            candidates.add(path)
        elif path.is_dir():
            candidates.update(child for child in path.rglob("*") if child.is_file())
    return {
        path.relative_to(install_dir).as_posix(): _sha256_file(path)
        for path in sorted(candidates)
    }


def verify_preserved_local_state(expected: dict[str, str], install_dir: Path) -> None:
    actual = {
        relative: _sha256_file(Path(install_dir) / Path(relative))
        for relative in expected
        if (Path(install_dir) / Path(relative)).is_file()
    }
    if actual != expected:
        raise RuntimeError(
            "La actualización no conservó exactamente el estado local; se restaurará "
            "la instalación anterior."
        )


def _recent_rollback(candidate: Path, prefix: str, now: float) -> bool:
    try:
        age = now - int(candidate.name.removeprefix(prefix))
    except ValueError:
        return False
    if candidate.resolve() != candidate:
        return False
    complete = all(
        (candidate / name).is_file()
        for name in ("SIGEH.exe", "CALCULOS_QT.exe", "SIGEH_Updater.exe")
    )
    if complete and not 0 <= age <= LEGACY_ROLLBACK_MAX_AGE_SECONDS:
        raise RuntimeError(
            "Respaldo fuera del intervalo seguro; se cancela la actualización."
        )
    return complete


def restore_legacy_update_state(install_dir: Path, *, now: float | None = None) -> int:
    """Recover extended settings while the previous updater retains its rollback.

    Called only by the launcher's installation health check. Failure propagates
    so the previous updater restores its complete original installation.
    """
    install_dir = install_dir.resolve()
    prefix = f".{install_dir.name}-rollback-"
    timestamp = time.time() if now is None else now
    candidates = [
        path
        for path in install_dir.parent.glob(prefix + "*")
        if _recent_rollback(path, prefix, timestamp)
    ]
    if len(candidates) > 1:
        raise RuntimeError(
            "Recuperación de configuración ambigua; se cancela la actualización."
        )
    if not candidates:
        return 0
    original = candidates[0]
    expected = snapshot_preserved_local_state(original)
    merge_preserved(original, install_dir)
    verify_preserved_local_state(expected, install_dir)
    return len(expected)


def write_log(log_path: Path, message: str) -> None:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
    except Exception:
        pass


def wait_for_process(pid: int, timeout: int = WAIT_SECONDS) -> None:
    if pid <= 0:
        return
    if sys.platform.startswith("win"):
        synchronize = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(synchronize, False, pid)
        if handle:
            try:
                ctypes.windll.kernel32.WaitForSingleObject(handle, timeout * 1000)
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        return

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.25)


def merge_preserved(backup_dir: Path, install_dir: Path) -> None:
    for name in PRESERVE_NAMES:
        source = backup_dir / name
        if source.is_dir():
            shutil.copytree(source, install_dir / name, dirs_exist_ok=True)
    for name in PRESERVE_FILES:
        source = backup_dir / name
        target = install_dir / name
        if source.is_file() and not target.exists():
            shutil.copy2(source, target)
    for relative in PRESERVE_RELATIVE_DIRECTORIES:
        source = backup_dir / relative
        if source.is_dir():
            shutil.copytree(source, install_dir / relative, dirs_exist_ok=True)
    for relative in PRESERVE_RELATIVE_FILES:
        source = backup_dir / relative
        target = install_dir / relative
        if source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def start_launcher(install_dir: Path) -> None:
    launcher = install_dir / "SIGEH.exe"
    if not launcher.is_file():
        raise FileNotFoundError(f"No existe el nuevo lanzador: {launcher}")
    creationflags = 0
    if sys.platform.startswith("win"):
        creationflags = (
            subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        )
    subprocess.Popen(
        [str(launcher)],
        cwd=str(install_dir),
        close_fds=True,
        creationflags=creationflags,
    )


def update_storage_root() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())
    return base / PRODUCT_ID / "updates"


def failed_update_marker(storage_root: Path | None = None) -> Path:
    return Path(storage_root or update_storage_root()) / FAILED_UPDATE_MARKER


def recent_failed_update(
    version: str, *, storage_root: Path | None = None, now: float | None = None
) -> dict | None:
    """The last failure of ``version`` when it happened inside the cooldown."""
    try:
        marker = json.loads(failed_update_marker(storage_root).read_text(encoding="utf-8"))
        age = (time.time() if now is None else now) - float(marker["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if str(marker.get("version")) != str(version):
        return None
    return marker if 0 <= age <= UPDATE_RETRY_COOLDOWN_SECONDS else None


def _record_failed_update(storage_root: Path, version: str, reason: str) -> bool:
    """Persist the failure; True when it is the first one inside the cooldown."""
    previous = recent_failed_update(version, storage_root=storage_root)
    attempts = int(previous.get("attempts", 1)) + 1 if previous else 1
    marker = failed_update_marker(storage_root)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(
            json.dumps(
                {"version": version, "at": time.time(), "attempts": attempts, "reason": reason}
            ),
            encoding="utf-8",
        )
    except OSError:
        pass
    return previous is None


def _clear_failed_update(storage_root: Path) -> None:
    try:
        failed_update_marker(storage_root).unlink(missing_ok=True)
    except OSError:
        pass


def _move_install_aside(install_dir: Path, rollback_dir: Path, timeout: float) -> None:
    """Rename the installation, retrying while a file inside it is still open."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            os.replace(install_dir, rollback_dir)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1.0)


def _skip_operational_data(root: Path):
    """copytree filter: patient PDFs and reports stay in the install, not in backups."""
    root = Path(root)

    def ignore(directory, names):
        if Path(directory) != root:
            return []
        return [name for name in names if name in PRESERVE_NAMES]

    return ignore


def prune_update_backups(backup_root: Path, keep: str) -> None:
    """Keep only the backup of the version that just passed its health check."""
    if not backup_root.is_dir():
        return
    for candidate in backup_root.iterdir():
        if candidate.name != keep and candidate.is_dir() and not candidate.is_symlink():
            shutil.rmtree(candidate, ignore_errors=True)


def prune_updater_temp_dirs(
    root: Path, *, max_age: float = UPDATER_TEMP_MAX_AGE_SECONDS, now: float | None = None
) -> None:
    """Remove old copies of the updater left in %TEMP%; a running one stays locked."""
    if not root.is_dir():
        return
    timestamp = time.time() if now is None else now
    for candidate in root.iterdir():
        try:
            if candidate.is_dir() and not candidate.is_symlink():
                if timestamp - candidate.stat().st_mtime > max_age:
                    shutil.rmtree(candidate, ignore_errors=True)
        except OSError:
            continue


def _read_health_result_when_ready(
    result_path: Path,
    *,
    timeout: float = HEALTH_RESULT_WAIT_SECONDS,
) -> dict | None:
    """Wait briefly for the PyInstaller GUI child to finish its result file."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            if result_path.is_file():
                return json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            # A GUI child may still be flushing the file after its bootstrap exits.
            pass
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(HEALTH_RESULT_POLL_SECONDS, remaining))


def health_check_install(install_dir: Path) -> bool:
    """Verify the new launcher and the packaged Admisión bootstrap without login."""
    launcher = install_dir / "SIGEH.exe"
    main_app = install_dir / "CALCULOS_QT.exe"
    updater = install_dir / "SIGEH_Updater.exe"
    internal = install_dir / "_internal"
    if not all(path.exists() for path in (launcher, main_app, updater, internal)):
        return False
    flags = subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0
    try:
        launcher_result = subprocess.run(
            [str(launcher), "--self-test"],
            cwd=str(install_dir),
            timeout=30,
            check=False,
            creationflags=flags,
        )
        if launcher_result.returncode != 0:
            return False
        environment = os.environ.copy()
        environment["QT_QPA_PLATFORM"] = "offscreen"
        for attempt in range(2):
            with tempfile.TemporaryDirectory(prefix="sigeh-health-") as temp_dir:
                result_path = Path(temp_dir) / "v15.json"
                main_result = subprocess.run(
                    [str(main_app), "--check-v15-package", str(result_path)],
                    cwd=str(install_dir),
                    env=environment,
                    timeout=60,
                    check=False,
                    creationflags=flags,
                )
                payload = _read_health_result_when_ready(result_path)
                if payload is None:
                    return False
                if (
                    main_result.returncode == 0
                    and str(payload.get("status") or "").upper() == "PASS"
                ):
                    return True
                transient_cleanup_error = (
                    attempt == 0
                    and str(payload.get("exception_type") or "") == "PermissionError"
                )
                if not transient_cleanup_error:
                    return False
        return False
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        return False


def apply_update(manifest_path: Path, wait_pid: int) -> int:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    install_dir = Path(manifest["install_dir"]).resolve()
    payload_dir = Path(manifest["payload_dir"]).resolve()
    version = str(manifest.get("version", "desconocida"))
    if str(manifest.get("product") or "") != PRODUCT_ID:
        raise ValueError("El paquete de actualización no pertenece a SIGEH.")
    parent = install_dir.parent
    storage_root = update_storage_root()
    backup_dir = storage_root / "backup" / version
    rollback_dir = parent / f".{install_dir.name}-rollback-{int(time.time())}"
    log_path = storage_root / "actualizador.log"

    required = (
        payload_dir / "CALCULOS_QT.exe",
        payload_dir / "SIGEH.exe",
        payload_dir / "SIGEH_Updater.exe",
        payload_dir / "_internal",
    )
    if not all(path.exists() for path in required):
        write_log(log_path, "Paquete rechazado: faltan archivos requeridos.")
        return 2

    write_log(log_path, f"Esperando el cierre del lanzador para instalar {version}.")
    wait_for_process(wait_pid)
    # Da tiempo a que el lanzador onefile antiguo termine despues de iniciar
    # el puente de migracion. El helper ya se ejecuta fuera de install_dir.
    time.sleep(2.0)
    preserved_state = snapshot_preserved_local_state(install_dir)

    had_previous = install_dir.exists()
    old_moved = False
    try:
        if had_previous:
            # Rename first: a locked installation fails here before any copy.
            _move_install_aside(install_dir, rollback_dir, INSTALL_UNLOCK_WAIT_SECONDS)
            old_moved = True
            if backup_dir.exists():
                shutil.rmtree(backup_dir)
            backup_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(
                rollback_dir, backup_dir, ignore=_skip_operational_data(rollback_dir)
            )
        shutil.move(str(payload_dir), str(install_dir))
        if old_moved:
            merge_preserved(rollback_dir, install_dir)
            verify_preserved_local_state(preserved_state, install_dir)
            write_log(
                log_path,
                f"Estado local preservado y verificado: {len(preserved_state)} archivo(s).",
            )
        if not health_check_install(install_dir):
            raise RuntimeError("La nueva versión no superó el health check.")
        write_log(log_path, f"Version {version} instalada; respaldo: {backup_dir}.")
        # Keep the original, including operational files, until Windows accepts launch.
        start_launcher(install_dir)
        try:
            if rollback_dir.exists():
                shutil.rmtree(rollback_dir, ignore_errors=True)
            prune_update_backups(backup_dir.parent, backup_dir.name)
            _clear_failed_update(storage_root)
        except OSError as cleanup_error:
            write_log(log_path, f"Limpieza pendiente: {cleanup_error!r}")
        return 0
    except Exception as exc:
        write_log(log_path, f"Fallo instalando {version}: {exc!r}")
        relaunch = had_previous and _record_failed_update(storage_root, version, repr(exc))
        try:
            if old_moved:
                # Whatever sits in install_dir now is the new or partially copied
                # version (U3); set it aside so the original can return.
                if install_dir.exists():
                    failed_dir = parent / f".{install_dir.name}-failed-{int(time.time())}"
                    os.replace(install_dir, failed_dir)
                if rollback_dir.exists():
                    os.replace(rollback_dir, install_dir)
                    write_log(log_path, "Se restauro la version anterior.")
            elif had_previous:
                write_log(
                    log_path,
                    "La instalacion estaba en uso y no se modifico; se mantiene la version anterior.",
                )
            if relaunch:
                start_launcher(install_dir)
                write_log(log_path, "Se reinicio la version anterior.")
            elif had_previous:
                write_log(
                    log_path,
                    "La misma actualizacion ya habia fallado hace poco; no se reinicia "
                    "automaticamente para evitar un ciclo. Abra SIGEH de nuevo.",
                )
        except Exception as rollback_error:
            write_log(log_path, f"Tambien fallo la restauracion: {rollback_error!r}")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--wait-pid", required=True, type=int)
    args = parser.parse_args()
    return apply_update(args.manifest, args.wait_pid)


if __name__ == "__main__":
    raise SystemExit(main())
