import base64
import ctypes
import hashlib
import hmac
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Mapping
from urllib.parse import parse_qs, urlparse


CANONICAL_DATABASE_KEY = "DATABASE_URL"
INVALID_DATABASE_KEYS = ("DATABASE_URS", "DATABASE_URI", "SUPABASE_DB_URL")
SEALED_DATABASE_FILE = "database_url.protected"
# Station-wide copy, outside the install folder and outside OneDrive. Before,
# every copy belonged to one Windows user or one folder, so another user on the
# same PC, or a fresh copy of SIGEH, ended in CONFIGURATION_MISSING and needed
# the repair tool.
STATION_CONFIG_DIRECTORY = "SIGEH"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_CRYPTPROTECT_LOCAL_MACHINE = 0x4
BUNDLED_DATABASE_FILE = "database_url.bundle"
_DPAPI_ENTROPY = b"HospitalFacturacion:DatabaseUrl:v1"
# Set with DATABASE_URL to seal that URL with DPAPI on this station (provisioning).
SEAL_REQUEST_KEY = "SIGEH_SEAL_DATABASE_URL"
# Legacy portable bundle (<= 1.3.18). Its key is in the public source, so the
# bundle only hid the URL; anyone with the file could read it. It is no longer
# produced. An existing bundle is sealed with DPAPI but kept: it is the only
# copy that works for every Windows user, and deleting it left stations
# without a connection.
_BUNDLE_KEY_MATERIAL = b"HospitalFacturacion:PortableDatabaseConfig:v1"
_BUNDLE_PREFIX = b"HOSPITAL_DB_BUNDLE_V1:"
_VERSIONED_INSTALL_DIRECTORY = re.compile(
    r"^SIGEH-\d+\.\d+\.\d+(?:-windows-x64)?(?:-internal)?$",
    re.IGNORECASE,
)


def application_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def read_protected_env(path: Path) -> dict[str, str]:
    """Lee pares simples sin interpretar caracteres especiales de la URL."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def _dpapi(value: bytes, *, protect: bool, machine: bool = False) -> bytes:
    """Protege o recupera bytes con DPAPI.

    ``machine`` seals for this computer: any Windows user on it can read the
    value, but it cannot be decrypted on another computer. Unprotecting works
    for both scopes.
    """
    if os.name != "nt":
        raise RuntimeError("La configuración protegida requiere Windows.")

    class _DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", ctypes.c_uint32),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    source = ctypes.create_string_buffer(value)
    entropy = ctypes.create_string_buffer(_DPAPI_ENTROPY)
    source_blob = _DataBlob(
        len(value), ctypes.cast(source, ctypes.POINTER(ctypes.c_byte))
    )
    entropy_blob = _DataBlob(
        len(_DPAPI_ENTROPY), ctypes.cast(entropy, ctypes.POINTER(ctypes.c_byte))
    )
    target_blob = _DataBlob()
    flags = _CRYPTPROTECT_UI_FORBIDDEN
    if protect:
        if machine:
            flags |= _CRYPTPROTECT_LOCAL_MACHINE
        success = crypt32.CryptProtectData(
            ctypes.byref(source_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            flags,
            ctypes.byref(target_blob),
        )
    else:
        success = crypt32.CryptUnprotectData(
            ctypes.byref(source_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            flags,
            ctypes.byref(target_blob),
        )
    if not success:
        raise RuntimeError("No se pudo acceder a la configuración protegida.")
    try:
        return ctypes.string_at(target_blob.pbData, target_blob.cbData)
    finally:
        kernel32.LocalFree(target_blob.pbData)


def write_sealed_database_url(
    path: Path, database_url: str, *, machine: bool = True
) -> None:
    """Guarda DATABASE_URL cifrada con DPAPI; nunca la registra ni la imprime.

    Sealed for the computer by default, so every Windows user of the station
    can read it.
    """
    value = str(database_url or "").strip()
    if not value:
        raise ValueError("DATABASE_URL está vacía.")
    sealed = _dpapi(value.encode("utf-8"), protect=True, machine=machine)
    payload = base64.b64encode(sealed).decode("ascii")
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="ascii", dir=path.parent, prefix=".database-", delete=False
    ) as stream:
        temporary_path = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        except OSError:
            stream.close()
            temporary_path.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def read_sealed_database_url(path: Path) -> str:
    """Devuelve DATABASE_URL cifrada localmente, o vacío si no existe."""
    if not path.is_file():
        return ""
    try:
        payload = base64.b64decode(
            path.read_text(encoding="ascii").strip(), validate=True
        )
        return _dpapi(payload, protect=False).decode("utf-8").strip()
    except Exception:
        return ""


def _bundle_stream(key: bytes, nonce: bytes, length: int) -> bytes:
    """Genera un flujo determinista para el contenedor portable autenticado."""
    chunks: list[bytes] = []
    counter = 0
    while sum(map(len, chunks)) < length:
        chunks.append(hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest())
        counter += 1
    return b"".join(chunks)[:length]


def _bundle_key() -> bytes:
    return hashlib.sha256(_BUNDLE_KEY_MATERIAL).digest()


def write_bundled_database_url(path: Path, database_url: str) -> None:
    """Legacy format writer, kept only to build migration fixtures."""
    value = str(database_url or "").strip()
    if not value:
        raise ValueError("DATABASE_URL está vacía.")
    key = _bundle_key()
    nonce = os.urandom(16)
    plain = value.encode("utf-8")
    stream = _bundle_stream(key, nonce, len(plain))
    encrypted = bytes(left ^ right for left, right in zip(plain, stream))
    tag = hmac.new(key, nonce + encrypted, hashlib.sha256).digest()
    payload = _BUNDLE_PREFIX + base64.urlsafe_b64encode(nonce + tag + encrypted)
    path.write_bytes(payload)


def read_bundled_database_url(path: Path) -> str:
    """Lee una configuración portable autenticada, o devuelve vacío."""
    if not path.is_file():
        return ""
    try:
        raw = path.read_bytes().strip()
        if not raw.startswith(_BUNDLE_PREFIX):
            return ""
        payload = base64.urlsafe_b64decode(raw[len(_BUNDLE_PREFIX) :])
        if len(payload) <= 48:
            return ""
        nonce, tag, encrypted = payload[:16], payload[16:48], payload[48:]
        key = _bundle_key()
        expected = hmac.new(key, nonce + encrypted, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            return ""
        stream = _bundle_stream(key, nonce, len(encrypted))
        return (
            bytes(left ^ right for left, right in zip(encrypted, stream))
            .decode("utf-8")
            .strip()
        )
    except Exception:
        return ""


def _bundled_config_paths(root: Path) -> tuple[Path, ...]:
    bundle_root = getattr(sys, "_MEIPASS", None)
    paths = [
        root / BUNDLED_DATABASE_FILE,
        root / "_internal" / BUNDLED_DATABASE_FILE,
    ]
    if bundle_root:
        resource_path = Path(bundle_root) / BUNDLED_DATABASE_FILE
        if resource_path not in paths:
            paths.append(resource_path)
    return tuple(paths)


def station_database_path(environment: Mapping[str, str]) -> Path | None:
    """%PROGRAMDATA%/SIGEH/database_url.protected, shared by every station user."""
    program_data = str(environment.get("PROGRAMDATA") or "").strip()
    if not program_data:
        return None
    return Path(program_data) / STATION_CONFIG_DIRECTORY / SEALED_DATABASE_FILE


def remember_station_database_url(
    environment: Mapping[str, str], database_url: str
) -> bool:
    """Keep the station-wide sealed copy current; False if it cannot be written."""
    target = station_database_path(environment)
    value = str(database_url or "").strip()
    if target is None or not value:
        return False
    if read_sealed_database_url(target) == value:
        return True
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        write_sealed_database_url(target, value, machine=True)
    except (OSError, RuntimeError, ValueError):
        return False
    return read_sealed_database_url(target) == value


def _resolve_database_url_with_source(
    root: Path,
    environment: Mapping[str, str],
) -> tuple[str, str]:
    inherited_value = str(environment.get(CANONICAL_DATABASE_KEY) or "").strip()
    if inherited_value:
        return inherited_value, "environment"

    # The bundle goes first, as in 1.3.18: the repair tool installs a bundle,
    # and a fresh one must win over an older sealed copy (e.g. after a
    # password rotation).  The sealed copies are kept in step with it.
    for path in _bundled_config_paths(root):
        bundled_value = read_bundled_database_url(path)
        if bundled_value:
            return bundled_value, "portable_bundle"

    for config_root in (root, root / "_internal"):
        sealed_value = read_sealed_database_url(config_root / SEALED_DATABASE_FILE)
        if sealed_value:
            return sealed_value, "dpapi_protected"

    station_path = station_database_path(environment)
    if station_path is not None:
        station_value = read_sealed_database_url(station_path)
        if station_value:
            return station_value, "station_protected"

    for config_root in (root, root / "_internal"):
        local_value = str(
            read_protected_env(config_root / ".env").get(CANONICAL_DATABASE_KEY) or ""
        ).strip()
        if local_value:
            return local_value, "local_env_file"
    return "", "missing"


def _redact_identifier(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        return ""
    if len(normalized) <= 8:
        return "…"
    suffix = normalized[-4:]
    if suffix.startswith("."):
        suffix = suffix[1:]
    return f"{normalized[:4]}…{suffix}"


def describe_database_configuration(
    base_dir: os.PathLike[str] | str | None = None,
    *,
    environment: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Describe el bootstrap central sin devolver usuario, contraseña ni URL."""
    root = Path(base_dir).resolve() if base_dir is not None else application_root()
    process_environment = os.environ if environment is None else environment
    value, source = _resolve_database_url_with_source(root, process_environment)
    description: dict[str, object] = {
        "config_source": source,
        "project_ref_redacted": "",
        "host_redacted": "",
        "port": None,
        "database": "",
        "ssl_mode": "",
        "credentials_present": False,
    }
    if not value:
        return description
    try:
        parsed = urlparse(value)
        username = parsed.username or ""
        project_ref = username.partition(".")[2]
        description.update(
            {
                "project_ref_redacted": _redact_identifier(project_ref),
                "host_redacted": _redact_identifier(parsed.hostname or ""),
                "port": parsed.port,
                "database": parsed.path.lstrip("/"),
                "ssl_mode": parse_qs(parsed.query).get("sslmode", [""])[0],
                "credentials_present": bool(parsed.username and parsed.password),
            }
        )
    except (TypeError, ValueError):
        description["credentials_present"] = bool(value)
    return description


def resolve_database_url(
    base_dir: os.PathLike[str] | str | None = None,
    *,
    environment: Mapping[str, str] | None = None,
    prefer_local_file: bool = True,
) -> str:
    """
    Resuelve la conexión central usando exclusivamente DATABASE_URL.

    En una distribución portable el archivo protegido junto al ejecutable es
    la fuente estable. Así, una variable heredada de otra instalación no puede
    reemplazar accidentalmente la configuración incluida.
    """
    root = Path(base_dir).resolve() if base_dir is not None else application_root()
    process_environment = os.environ if environment is None else environment
    # El entorno explícito permite la configuración central administrada.  La
    # copia incluida protege los despliegues portables y el archivo local queda
    # como contingencia; ninguno de los tres valores se registra o muestra.
    # ``prefer_local_file`` se conserva para compatibilidad de llamadas viejas,
    # pero no altera la prioridad documentada de la distribución.
    del prefer_local_file
    value, source = _resolve_database_url_with_source(root, process_environment)
    if source == "portable_bundle":
        migrate_bundled_database_url(root, value)
    elif source == "environment" and process_environment.get(SEAL_REQUEST_KEY) == "1":
        seal_station_database_url(root, value)
    return value


def seal_station_database_url(root: Path, database_url: str) -> bool:
    """Store the URL with DPAPI for this computer; False if sealing is unavailable."""
    target = Path(root) / SEALED_DATABASE_FILE
    try:
        write_sealed_database_url(target, database_url)
    except (OSError, RuntimeError, ValueError):
        return False
    return read_sealed_database_url(target) == str(database_url).strip()


def migrate_bundled_database_url(root: Path, database_url: str) -> bool:
    """Add a DPAPI-sealed copy next to a legacy bundle, which is kept.

    Deleting the bundle broke every other Windows user of the station and any
    copy synchronized to another computer: a DPAPI copy only opens where it
    was sealed.
    """
    target = Path(root) / SEALED_DATABASE_FILE
    if read_sealed_database_url(target) == str(database_url).strip():
        return True
    return seal_station_database_url(root, database_url)


def install_database_url_for_child(
    environment: dict[str, str],
    *,
    base_dir: os.PathLike[str] | str | None = None,
) -> str:
    value = resolve_database_url(
        base_dir,
        environment=environment,
        prefer_local_file=True,
    )
    if value:
        environment[CANONICAL_DATABASE_KEY] = value
    for invalid_key in INVALID_DATABASE_KEYS:
        environment.pop(invalid_key, None)
    return value


def _existing_install_candidates(
    root: Path, environment: Mapping[str, str]
) -> tuple[Path, ...]:
    """Return bounded, conventional SIGEH locations without scanning user files."""
    candidates: list[Path] = []
    seen: set[Path] = set()
    current = root.resolve()
    for base in _candidate_base_directories(root, environment):
        for name in ("SIGEH", "HOSPITAL"):
            _append_install_candidate(candidates, seen, current, base / name)
        for candidate in _versioned_install_candidates(base):
            _append_install_candidate(candidates, seen, current, candidate)
    return tuple(candidates)


def _candidate_base_directories(
    root: Path, environment: Mapping[str, str]
) -> tuple[Path, ...]:
    bases = [root.parent, root.parent.parent]
    user_profile = str(environment.get("USERPROFILE") or "").strip()
    if user_profile:
        profile = Path(user_profile)
        bases.append(profile / "Desktop")
    for key in ("OneDrive", "OneDriveCommercial"):
        one_drive = str(environment.get(key) or "").strip()
        if one_drive:
            bases.append(Path(one_drive) / "Desktop")
    return tuple(dict.fromkeys(bases))


def _append_install_candidate(
    candidates: list[Path], seen: set[Path], current: Path, candidate: Path
) -> None:
    resolved = candidate.resolve()
    if resolved == current or resolved in seen:
        return
    seen.add(resolved)
    candidates.append(resolved)


def _versioned_install_candidates(base: Path) -> tuple[Path, ...]:
    try:
        directories = tuple(base.iterdir())
    except OSError:
        return ()
    matching = sorted(
        (
            entry
            for entry in directories
            if entry.is_dir() and _VERSIONED_INSTALL_DIRECTORY.fullmatch(entry.name)
        ),
        key=lambda entry: entry.name.casefold(),
        reverse=True,
    )
    return tuple(
        candidate for entry in matching for candidate in (entry / "SIGEH", entry)
    )


def recover_database_url_from_existing_install(
    base_dir: os.PathLike[str] | str,
    *,
    environment: Mapping[str, str] | None = None,
) -> str:
    """Recover configuration from a known prior install after a direct download."""
    root = Path(base_dir).resolve()
    process_environment = os.environ if environment is None else environment
    for install_root in _existing_install_candidates(root, process_environment):
        for config_root in (install_root, install_root / "_internal"):
            value, _source = _resolve_database_url_with_source(config_root, {})
            if value:
                return value
    return ""


def configured_database_keys(
    base_dir: os.PathLike[str] | str | None = None,
) -> set[str]:
    root = Path(base_dir).resolve() if base_dir is not None else application_root()
    keys = set(read_protected_env(root / ".env"))
    if read_sealed_database_url(root / SEALED_DATABASE_FILE) or any(
        read_bundled_database_url(path) for path in _bundled_config_paths(root)
    ):
        keys.add(CANONICAL_DATABASE_KEY)
    return keys
